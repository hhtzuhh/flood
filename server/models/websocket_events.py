"""
WebSocket Event Models

Defines all WebSocket message types for real-time flood updates.

Event Types:
- Client -> Server: subscribe, unsubscribe, request_status
- Server -> Client: flood_update, flood_delta, building_impact, agent_decision
"""

import logging
from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field

logger = logging.getLogger("flood.models.websocket")


class WSEventType(str, Enum):
    """
    WebSocket event types.

    Events are categorized by direction:
    - Client -> Server: Actions requested by clients
    - Server -> Client: Updates broadcast to clients
    """

    # Client -> Server events
    SUBSCRIBE = "subscribe"
    UNSUBSCRIBE = "unsubscribe"
    REQUEST_STATUS = "request_status"
    PING = "ping"

    # Server -> Client events
    CONNECTION_ACK = "connection_ack"
    FLOOD_UPDATE = "flood_update"
    FLOOD_DELTA = "flood_delta"
    BUILDING_IMPACT = "building_impact"
    AGENT_DECISION = "agent_decision"
    SIMULATION_TICK = "simulation_tick"
    PONG = "pong"
    ERROR = "error"


class WSMessage(BaseModel):
    """
    Base WebSocket message structure.

    All messages follow this format for consistency.
    The payload contains event-specific data.
    """

    event_type: WSEventType
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    payload: dict[str, Any] = Field(default_factory=dict)

    class Config:
        use_enum_values = True

    def to_json(self) -> str:
        """Serialize message to JSON string."""
        return self.model_dump_json()

    @classmethod
    def from_json(cls, data: str) -> "WSMessage":
        """Parse message from JSON string."""
        return cls.model_validate_json(data)


# =============================================================================
# Client -> Server Event Payloads
# =============================================================================

class SubscribePayload(BaseModel):
    """Payload for subscribe event."""

    bbox: Optional[list[float]] = Field(
        default=None,
        description="Bounding box to subscribe to [min_lon, min_lat, max_lon, max_lat]",
    )
    detection_id: Optional[str] = Field(
        default=None,
        description="Specific detection ID to subscribe to",
    )


class UnsubscribePayload(BaseModel):
    """Payload for unsubscribe event."""

    bbox: Optional[list[float]] = None
    detection_id: Optional[str] = None
    all: bool = Field(default=False, description="Unsubscribe from all")


# =============================================================================
# Server -> Client Event Payloads
# =============================================================================

class ConnectionAckPayload(BaseModel):
    """Payload for connection acknowledgment."""

    session_id: str
    message: str = "Connected to flood detection server"
    server_time: datetime = Field(default_factory=datetime.utcnow)


class FloodUpdatePayload(BaseModel):
    """Payload for flood detection update."""

    detection_id: str
    status: str
    bbox: list[float]
    flood_area_sqkm: Optional[float] = None
    flood_coverage_pct: Optional[float] = None
    flood_mask_geojson: Optional[dict[str, Any]] = None
    affected_buildings_count: int = 0
    total_estimated_damage_usd: float = 0


class FloodDeltaPayload(BaseModel):
    """Payload for incremental flood change (simulation tick)."""

    detection_id: str
    delta_type: str  # expansion, contraction, new_area, cleared
    delta_geojson: Optional[dict[str, Any]] = None
    area_change_sqkm: float = 0
    cumulative_area_sqkm: float = 0
    new_buildings_affected: int = 0
    tick_number: int
    simulation_time_elapsed_sec: int


class BuildingImpactPayload(BaseModel):
    """Payload for building impact update."""

    detection_id: str
    newly_affected: list[dict[str, Any]] = Field(default_factory=list)
    total_affected: int = 0
    by_impact_level: dict[str, int] = Field(default_factory=dict)


class AgentDecisionPayload(BaseModel):
    """Payload for AI agent decision."""

    detection_id: str
    agent_type: str
    priority_level: str
    recommendation: str
    affected_zones: list[str] = Field(default_factory=list)
    evacuation_routes: list[dict[str, Any]] = Field(default_factory=list)
    confidence_score: float = 0.0


class SimulationTickPayload(BaseModel):
    """Payload for simulation progress update."""

    simulation_id: str
    scenario: str
    tick_number: int
    total_ticks: int
    elapsed_seconds: int
    status: str  # running, paused, completed


class ErrorPayload(BaseModel):
    """Payload for error message."""

    code: str
    message: str
    details: Optional[str] = None


# =============================================================================
# Helper Functions
# =============================================================================

def create_message(event_type: WSEventType, payload: dict[str, Any]) -> WSMessage:
    """
    Create a WebSocket message with the given type and payload.

    Args:
        event_type: Type of event
        payload: Event-specific data

    Returns:
        WSMessage ready to send
    """
    return WSMessage(event_type=event_type, payload=payload)


def create_error(code: str, message: str, details: Optional[str] = None) -> WSMessage:
    """
    Create an error message.

    Args:
        code: Error code (e.g., 'INVALID_BBOX', 'NOT_FOUND')
        message: Human-readable error message
        details: Additional error details

    Returns:
        WSMessage with error payload
    """
    return WSMessage(
        event_type=WSEventType.ERROR,
        payload=ErrorPayload(code=code, message=message, details=details).model_dump(),
    )


def create_connection_ack(session_id: str) -> WSMessage:
    """Create connection acknowledgment message."""
    return WSMessage(
        event_type=WSEventType.CONNECTION_ACK,
        payload=ConnectionAckPayload(session_id=session_id).model_dump(),
    )


def create_flood_update(
    detection_id: str,
    status: str,
    bbox: list[float],
    **kwargs,
) -> WSMessage:
    """Create flood update message."""
    return WSMessage(
        event_type=WSEventType.FLOOD_UPDATE,
        payload=FloodUpdatePayload(
            detection_id=detection_id,
            status=status,
            bbox=bbox,
            **kwargs,
        ).model_dump(),
    )


def create_flood_delta(
    detection_id: str,
    delta_type: str,
    tick_number: int,
    **kwargs,
) -> WSMessage:
    """Create flood delta (simulation tick) message."""
    return WSMessage(
        event_type=WSEventType.FLOOD_DELTA,
        payload=FloodDeltaPayload(
            detection_id=detection_id,
            delta_type=delta_type,
            tick_number=tick_number,
            **kwargs,
        ).model_dump(),
    )
