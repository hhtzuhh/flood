"""
Simulation Routes

API endpoints for controlling flood data simulation.
Simulations generate real-time flood updates for testing and demonstration.
"""

import logging
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from server.config import get_settings
from server.services.data_simulator import (
    DataFeedSimulator,
    SimulationConfig,
    SimulationScenario,
    get_simulator,
)
from server.websocket import get_connection_manager

logger = logging.getLogger("flood.api.simulation")
router = APIRouter()


# =============================================================================
# Request/Response Models
# =============================================================================

class StartSimulationRequest(BaseModel):
    """Request to start a new simulation."""

    bbox: Optional[list[float]] = Field(
        default=None,
        description="Bounding box [min_lon, min_lat, max_lon, max_lat]. Defaults to NYC.",
    )
    scenario: SimulationScenario = Field(
        default=SimulationScenario.RISING_WATER,
        description="Simulation scenario type",
    )
    tick_interval_seconds: int = Field(
        default=10,
        ge=1,
        le=60,
        description="Interval between updates (1-60 seconds)",
    )
    max_ticks: int = Field(
        default=24,
        ge=5,
        le=100,
        description="Maximum simulation ticks (5-100)",
    )


class SimulationResponse(BaseModel):
    """Response for simulation operations."""

    simulation_id: str
    detection_id: Optional[str] = None
    status: str
    message: str


class SimulationStatusResponse(BaseModel):
    """Detailed simulation status."""

    simulation_id: str
    detection_id: str
    scenario: str
    status: str
    current_tick: int
    total_ticks: int
    current_coverage_pct: float
    cumulative_area_sqkm: float
    buildings_affected: int
    elapsed_seconds: int
    bbox: list[float]


# =============================================================================
# Endpoints
# =============================================================================

@router.post("/start", response_model=SimulationResponse)
async def start_simulation(request: StartSimulationRequest) -> SimulationResponse:
    """
    Start a new flood simulation.

    This creates a detection record and begins generating flood delta updates
    at the specified interval. Updates are broadcast via WebSocket to all
    connected clients subscribed to the region.

    Scenarios:
    - **rising_water**: Gradual flood expansion (default)
    - **flash_flood**: Rapid expansion then recession
    - **receding**: Flood waters retreating
    - **tidal**: Cyclical expansion/contraction

    Args:
        request: Simulation configuration

    Returns:
        Simulation ID and status
    """
    settings = get_settings()
    simulator = get_simulator()
    ws_manager = get_connection_manager()

    # Use default NYC bbox if not provided
    bbox = request.bbox or settings.nyc_bbox

    # Create configuration
    config = SimulationConfig(
        scenario=request.scenario,
        tick_interval_seconds=request.tick_interval_seconds,
        max_ticks=request.max_ticks,
    )

    # Callback to broadcast updates via WebSocket
    async def on_tick(delta: dict[str, Any]) -> None:
        """Broadcast delta update to WebSocket clients."""
        await ws_manager.broadcast_flood_delta(
            detection_id=delta["detection_id"],
            delta_type=delta["delta_type"],
            tick_number=delta["tick_number"],
            bbox=bbox,
            delta_geojson=delta["delta_geojson"],
            area_change_sqkm=delta["area_change_sqkm"],
            cumulative_area_sqkm=delta["cumulative_area_sqkm"],
            new_buildings_affected=delta["new_buildings_affected"],
            simulation_time_elapsed_sec=int(delta["simulated_hours"] * 3600),
        )
        logger.debug(f"Broadcast tick {delta['tick_number']} to WebSocket clients")

    # Start simulation
    try:
        simulation_id = await simulator.start(
            bbox=bbox,
            scenario=request.scenario,
            config=config,
            on_tick=on_tick,
        )

        status = simulator.get_status(simulation_id)

        return SimulationResponse(
            simulation_id=simulation_id,
            detection_id=status["detection_id"] if status else None,
            status="running",
            message=f"Simulation started with scenario '{request.scenario.value}'. "
                    f"Updates every {request.tick_interval_seconds}s for {request.max_ticks} ticks.",
        )
    except Exception as e:
        logger.error(f"Failed to start simulation: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/stop/{simulation_id}", response_model=SimulationResponse)
async def stop_simulation(simulation_id: str) -> SimulationResponse:
    """
    Stop a running simulation.

    Args:
        simulation_id: Simulation to stop

    Returns:
        Final status
    """
    simulator = get_simulator()
    status = simulator.get_status(simulation_id)

    if not status:
        raise HTTPException(status_code=404, detail=f"Simulation {simulation_id} not found")

    success = await simulator.stop(simulation_id)

    if success:
        return SimulationResponse(
            simulation_id=simulation_id,
            detection_id=status["detection_id"],
            status="stopped",
            message=f"Simulation stopped at tick {status['current_tick']}",
        )
    else:
        raise HTTPException(status_code=400, detail="Failed to stop simulation")


@router.get("/status/{simulation_id}", response_model=SimulationStatusResponse)
async def get_simulation_status(simulation_id: str) -> SimulationStatusResponse:
    """
    Get current simulation status.

    Args:
        simulation_id: Simulation to check

    Returns:
        Detailed simulation status
    """
    simulator = get_simulator()
    status = simulator.get_status(simulation_id)

    if not status:
        raise HTTPException(status_code=404, detail=f"Simulation {simulation_id} not found")

    return SimulationStatusResponse(**status)


@router.get("/active")
async def list_active_simulations() -> dict[str, Any]:
    """
    List all active simulations.

    Returns:
        List of active simulation IDs and count
    """
    simulator = get_simulator()
    active = simulator.active_simulations

    return {
        "active_count": len(active),
        "simulations": [
            simulator.get_status(sid)
            for sid in active
        ],
    }


@router.get("/scenarios")
async def list_scenarios() -> dict[str, Any]:
    """
    List available simulation scenarios with descriptions.

    Returns:
        List of scenarios and their descriptions
    """
    return {
        "scenarios": [
            {
                "name": "rising_water",
                "description": "Gradual flood expansion simulating storm surge or heavy rain",
                "default_duration_ticks": 24,
            },
            {
                "name": "flash_flood",
                "description": "Rapid expansion then gradual recession",
                "default_duration_ticks": 24,
            },
            {
                "name": "receding",
                "description": "Flood waters slowly retreating",
                "default_duration_ticks": 20,
            },
            {
                "name": "tidal",
                "description": "Cyclical expansion/contraction simulating tidal patterns",
                "default_duration_ticks": 48,
            },
        ]
    }
