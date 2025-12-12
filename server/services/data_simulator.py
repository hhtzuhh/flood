"""
Data Feed Simulator

Generates realistic flood delta updates for testing and demonstration.
Simulates real-time satellite data by pushing updates every N seconds.

Scenarios:
- RISING_WATER: Gradual flood expansion (storm surge, heavy rain)
- FLASH_FLOOD: Rapid expansion then gradual recession
- RECEDING: Flood waters slowly retreating
- TIDAL: Cyclical expansion/contraction

Each tick (default 10s real-time = 1 hour simulated):
1. Calculate new flood boundary based on scenario
2. Generate delta GeoJSON (changed area)
3. Identify newly affected buildings
4. Store delta in database
5. Broadcast via WebSocket
"""

import asyncio
import json
import logging
import math
import random
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Optional
from uuid import uuid4

from server.config import get_settings
from server.database import get_db

logger = logging.getLogger("flood.services.simulator")


class SimulationScenario(str, Enum):
    """Available flood simulation scenarios."""

    RISING_WATER = "rising_water"
    FLASH_FLOOD = "flash_flood"
    RECEDING = "receding"
    TIDAL = "tidal"


@dataclass
class SimulationConfig:
    """Configuration for a flood simulation."""

    scenario: SimulationScenario = SimulationScenario.RISING_WATER
    tick_interval_seconds: int = 10
    simulated_hours_per_tick: float = 1.0
    max_ticks: int = 24
    initial_flood_coverage_pct: float = 5.0

    # Scenario-specific parameters
    expansion_rate_pct_per_hour: float = 5.0
    peak_coverage_pct: float = 50.0
    recession_rate_pct_per_hour: float = 3.0
    tidal_amplitude_pct: float = 15.0
    tidal_period_hours: int = 12


@dataclass
class SimulationState:
    """Current state of a running simulation."""

    simulation_id: str
    detection_id: str
    config: SimulationConfig
    bbox: list[float]
    current_tick: int = 0
    current_coverage_pct: float = 0.0
    total_buildings_affected: int = 0
    cumulative_area_sqkm: float = 0.0
    started_at: datetime = field(default_factory=datetime.utcnow)
    status: str = "running"  # running, paused, completed, stopped


class DataFeedSimulator:
    """
    Simulates real-time flood data feed with delta updates.

    Creates a detection record and generates incremental flood changes
    that are broadcast via WebSocket to connected clients.

    Example:
        simulator = DataFeedSimulator()
        simulation_id = await simulator.start(
            bbox=[-74.02, 40.70, -73.97, 40.75],
            scenario=SimulationScenario.RISING_WATER,
            on_tick=broadcast_callback
        )
    """

    def __init__(self):
        """Initialize the simulator."""
        self._simulations: dict[str, SimulationState] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._settings = get_settings()
        logger.info("DataFeedSimulator initialized")

    @property
    def active_simulations(self) -> list[str]:
        """Get list of active simulation IDs."""
        return [
            sid for sid, state in self._simulations.items()
            if state.status == "running"
        ]

    async def start(
        self,
        bbox: list[float],
        scenario: SimulationScenario = SimulationScenario.RISING_WATER,
        config: Optional[SimulationConfig] = None,
        on_tick: Optional[Callable] = None,
    ) -> str:
        """
        Start a new flood simulation.

        Args:
            bbox: Bounding box [min_lon, min_lat, max_lon, max_lat]
            scenario: Simulation scenario type
            config: Optional custom configuration
            on_tick: Async callback for each tick (receives delta dict)

        Returns:
            Simulation ID
        """
        # Create configuration
        if config is None:
            config = SimulationConfig(
                scenario=scenario,
                tick_interval_seconds=self._settings.simulation_default_interval,
                max_ticks=self._settings.simulation_max_ticks,
            )

        # Create detection record
        detection_id = str(uuid4())
        simulation_id = str(uuid4())

        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO flood_detections
                (id, bbox_min_lon, bbox_min_lat, bbox_max_lon, bbox_max_lat, status)
                VALUES (?, ?, ?, ?, ?, 'processing')
                """,
                [detection_id, bbox[0], bbox[1], bbox[2], bbox[3]],
            )

        # Create simulation state
        state = SimulationState(
            simulation_id=simulation_id,
            detection_id=detection_id,
            config=config,
            bbox=bbox,
            current_coverage_pct=config.initial_flood_coverage_pct,
        )
        self._simulations[simulation_id] = state

        logger.info(
            f"Starting simulation {simulation_id} with scenario {scenario.value} "
            f"for detection {detection_id}"
        )

        # Start simulation task
        task = asyncio.create_task(self._run_simulation(state, on_tick))
        self._tasks[simulation_id] = task

        return simulation_id

    async def stop(self, simulation_id: str) -> bool:
        """
        Stop a running simulation.

        Args:
            simulation_id: Simulation to stop

        Returns:
            True if stopped, False if not found
        """
        if simulation_id not in self._simulations:
            return False

        state = self._simulations[simulation_id]
        state.status = "stopped"

        # Cancel task
        if simulation_id in self._tasks:
            self._tasks[simulation_id].cancel()
            del self._tasks[simulation_id]

        # Update database
        with get_db() as conn:
            conn.execute(
                "UPDATE flood_detections SET status = 'completed' WHERE id = ?",
                [state.detection_id],
            )

        logger.info(f"Simulation {simulation_id} stopped at tick {state.current_tick}")
        return True

    def get_status(self, simulation_id: str) -> Optional[dict[str, Any]]:
        """
        Get current simulation status.

        Args:
            simulation_id: Simulation to check

        Returns:
            Status dict or None if not found
        """
        if simulation_id not in self._simulations:
            return None

        state = self._simulations[simulation_id]
        elapsed = (datetime.utcnow() - state.started_at).total_seconds()

        return {
            "simulation_id": simulation_id,
            "detection_id": state.detection_id,
            "scenario": state.config.scenario.value,
            "status": state.status,
            "current_tick": state.current_tick,
            "total_ticks": state.config.max_ticks,
            "current_coverage_pct": state.current_coverage_pct,
            "cumulative_area_sqkm": state.cumulative_area_sqkm,
            "buildings_affected": state.total_buildings_affected,
            "elapsed_seconds": int(elapsed),
            "bbox": state.bbox,
        }

    async def _run_simulation(
        self,
        state: SimulationState,
        on_tick: Optional[Callable],
    ) -> None:
        """Run the simulation loop."""
        try:
            while (
                state.status == "running"
                and state.current_tick < state.config.max_ticks
            ):
                # Generate delta
                delta = self._generate_delta(state)

                # Save to database
                self._save_delta(state, delta)

                # Callback
                if on_tick:
                    try:
                        await on_tick(delta)
                    except Exception as e:
                        logger.error(f"on_tick callback error: {e}")

                # Increment tick
                state.current_tick += 1

                # Wait for next tick
                await asyncio.sleep(state.config.tick_interval_seconds)

            # Simulation completed
            if state.status == "running":
                state.status = "completed"
                logger.info(f"Simulation {state.simulation_id} completed")

                # Update database
                with get_db() as conn:
                    conn.execute(
                        """
                        UPDATE flood_detections
                        SET status = 'completed',
                            flood_coverage_pct = ?,
                            flood_area_sqkm = ?
                        WHERE id = ?
                        """,
                        [
                            state.current_coverage_pct,
                            state.cumulative_area_sqkm,
                            state.detection_id,
                        ],
                    )

        except asyncio.CancelledError:
            logger.info(f"Simulation {state.simulation_id} cancelled")
        except Exception as e:
            logger.error(f"Simulation error: {e}", exc_info=True)
            state.status = "error"

    def _generate_delta(self, state: SimulationState) -> dict[str, Any]:
        """Generate flood delta based on scenario."""
        config = state.config
        scenario = config.scenario

        if scenario == SimulationScenario.RISING_WATER:
            return self._rising_water_delta(state)
        elif scenario == SimulationScenario.FLASH_FLOOD:
            return self._flash_flood_delta(state)
        elif scenario == SimulationScenario.RECEDING:
            return self._receding_delta(state)
        elif scenario == SimulationScenario.TIDAL:
            return self._tidal_delta(state)
        else:
            return self._rising_water_delta(state)

    def _rising_water_delta(self, state: SimulationState) -> dict[str, Any]:
        """Gradual expansion scenario."""
        prev_coverage = state.current_coverage_pct
        state.current_coverage_pct = min(
            state.current_coverage_pct + state.config.expansion_rate_pct_per_hour,
            95.0,
        )

        delta_pct = state.current_coverage_pct - prev_coverage
        delta_geojson = self._generate_expansion_geojson(state, prev_coverage)
        area_change = self._calculate_area_change(state.bbox, delta_pct)
        state.cumulative_area_sqkm += area_change

        return {
            "simulation_id": state.simulation_id,
            "detection_id": state.detection_id,
            "tick_number": state.current_tick,
            "delta_type": "expansion",
            "delta_geojson": delta_geojson,
            "area_change_sqkm": area_change,
            "cumulative_area_sqkm": state.cumulative_area_sqkm,
            "coverage_pct": state.current_coverage_pct,
            "simulated_hours": state.current_tick * state.config.simulated_hours_per_tick,
            "new_buildings_affected": random.randint(1, 10),
            "scenario": state.config.scenario.value,
        }

    def _flash_flood_delta(self, state: SimulationState) -> dict[str, Any]:
        """Rapid expansion then gradual recession."""
        peak_tick = state.config.max_ticks // 3

        if state.current_tick < peak_tick:
            # Rapid expansion phase
            rate = state.config.expansion_rate_pct_per_hour * 3
            state.current_coverage_pct = min(
                state.current_coverage_pct + rate,
                state.config.peak_coverage_pct,
            )
            delta_type = "expansion"
        else:
            # Recession phase
            state.current_coverage_pct = max(
                state.current_coverage_pct - state.config.recession_rate_pct_per_hour,
                5.0,
            )
            delta_type = "contraction"

        delta_geojson = self._generate_expansion_geojson(state, state.current_coverage_pct - 5)
        area_change = self._calculate_area_change(state.bbox, 5.0)

        if delta_type == "contraction":
            area_change = -area_change

        state.cumulative_area_sqkm = max(0, state.cumulative_area_sqkm + area_change)

        return {
            "simulation_id": state.simulation_id,
            "detection_id": state.detection_id,
            "tick_number": state.current_tick,
            "delta_type": delta_type,
            "delta_geojson": delta_geojson,
            "area_change_sqkm": area_change,
            "cumulative_area_sqkm": state.cumulative_area_sqkm,
            "coverage_pct": state.current_coverage_pct,
            "simulated_hours": state.current_tick * state.config.simulated_hours_per_tick,
            "new_buildings_affected": random.randint(0, 5),
            "scenario": state.config.scenario.value,
        }

    def _receding_delta(self, state: SimulationState) -> dict[str, Any]:
        """Flood waters retreating."""
        if state.current_tick == 0:
            state.current_coverage_pct = state.config.peak_coverage_pct

        state.current_coverage_pct = max(
            state.current_coverage_pct - state.config.recession_rate_pct_per_hour,
            2.0,
        )

        delta_geojson = self._generate_expansion_geojson(state, state.current_coverage_pct)
        area_change = -self._calculate_area_change(state.bbox, state.config.recession_rate_pct_per_hour)
        state.cumulative_area_sqkm = max(0, state.cumulative_area_sqkm + area_change)

        return {
            "simulation_id": state.simulation_id,
            "detection_id": state.detection_id,
            "tick_number": state.current_tick,
            "delta_type": "contraction",
            "delta_geojson": delta_geojson,
            "area_change_sqkm": area_change,
            "cumulative_area_sqkm": state.cumulative_area_sqkm,
            "coverage_pct": state.current_coverage_pct,
            "simulated_hours": state.current_tick * state.config.simulated_hours_per_tick,
            "new_buildings_affected": 0,
            "scenario": state.config.scenario.value,
        }

    def _tidal_delta(self, state: SimulationState) -> dict[str, Any]:
        """Cyclical expansion/contraction."""
        # Sinusoidal pattern
        simulated_hours = state.current_tick * state.config.simulated_hours_per_tick
        period = state.config.tidal_period_hours
        amplitude = state.config.tidal_amplitude_pct

        base_coverage = state.config.initial_flood_coverage_pct
        wave = amplitude * math.sin(2 * math.pi * simulated_hours / period)
        new_coverage = base_coverage + wave

        delta_type = "expansion" if new_coverage > state.current_coverage_pct else "contraction"
        area_change = self._calculate_area_change(state.bbox, abs(new_coverage - state.current_coverage_pct))

        if delta_type == "contraction":
            area_change = -area_change

        state.current_coverage_pct = new_coverage
        state.cumulative_area_sqkm = max(0, state.cumulative_area_sqkm + area_change)

        delta_geojson = self._generate_expansion_geojson(state, state.current_coverage_pct)

        return {
            "simulation_id": state.simulation_id,
            "detection_id": state.detection_id,
            "tick_number": state.current_tick,
            "delta_type": delta_type,
            "delta_geojson": delta_geojson,
            "area_change_sqkm": area_change,
            "cumulative_area_sqkm": state.cumulative_area_sqkm,
            "coverage_pct": state.current_coverage_pct,
            "simulated_hours": simulated_hours,
            "new_buildings_affected": random.randint(0, 3),
            "scenario": state.config.scenario.value,
        }

    def _generate_expansion_geojson(
        self,
        state: SimulationState,
        coverage_pct: float,
    ) -> dict[str, Any]:
        """Generate GeoJSON polygon for current flood coverage."""
        bbox = state.bbox
        center_lon = (bbox[0] + bbox[2]) / 2
        center_lat = (bbox[1] + bbox[3]) / 2

        # Scale based on coverage
        scale = (max(coverage_pct, 1) / 100) ** 0.5
        half_width = (bbox[2] - bbox[0]) / 2 * scale
        half_height = (bbox[3] - bbox[1]) / 2 * scale

        # Add some randomness for realism
        jitter = 0.001 * random.uniform(-1, 1)

        coords = [
            [center_lon - half_width + jitter, center_lat - half_height],
            [center_lon + half_width, center_lat - half_height + jitter],
            [center_lon + half_width + jitter, center_lat + half_height],
            [center_lon - half_width, center_lat + half_height + jitter],
            [center_lon - half_width + jitter, center_lat - half_height],
        ]

        return {
            "type": "Feature",
            "properties": {
                "tick": state.current_tick,
                "coverage_pct": coverage_pct,
                "scenario": state.config.scenario.value,
            },
            "geometry": {
                "type": "Polygon",
                "coordinates": [coords],
            },
        }

    def _calculate_area_change(self, bbox: list[float], delta_pct: float) -> float:
        """Calculate area change in square kilometers."""
        lat_center = (bbox[1] + bbox[3]) / 2
        km_per_deg_lon = 111.32 * math.cos(math.radians(lat_center))
        km_per_deg_lat = 111.32

        width_km = (bbox[2] - bbox[0]) * km_per_deg_lon
        height_km = (bbox[3] - bbox[1]) * km_per_deg_lat
        total_area = width_km * height_km

        return total_area * (delta_pct / 100)

    def _save_delta(self, state: SimulationState, delta: dict[str, Any]) -> None:
        """Save delta to database."""
        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO flood_deltas (
                    detection_id, delta_timestamp, delta_type, delta_geojson,
                    area_change_sqkm, cumulative_area_sqkm, is_simulated,
                    simulation_scenario, tick_number
                ) VALUES (?, CURRENT_TIMESTAMP, ?, ?, ?, ?, TRUE, ?, ?)
                """,
                [
                    state.detection_id,
                    delta["delta_type"],
                    json.dumps(delta["delta_geojson"]),
                    delta["area_change_sqkm"],
                    delta["cumulative_area_sqkm"],
                    delta["scenario"],
                    delta["tick_number"],
                ],
            )


# Singleton instance
_simulator: Optional[DataFeedSimulator] = None


def get_simulator() -> DataFeedSimulator:
    """Get the data feed simulator singleton."""
    global _simulator
    if _simulator is None:
        _simulator = DataFeedSimulator()
    return _simulator
