"""
WebSocket Handlers

FastAPI WebSocket endpoint and message handlers.
Integrates with ConnectionManager for real-time flood updates.

Usage:
    Include the router in your FastAPI app:
        from server.websocket.handlers import router
        app.include_router(router)
"""

import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query

from server.websocket.manager import get_connection_manager

logger = logging.getLogger("flood.websocket.handlers")

router = APIRouter()


@router.websocket("/ws")
async def websocket_endpoint(
    websocket: WebSocket,
    client_id: str = Query(default=None, description="Optional client identifier"),
):
    """
    Main WebSocket endpoint for real-time flood updates.

    Connection Flow:
    1. Client connects to ws://host:port/ws
    2. Server sends CONNECTION_ACK with session_id
    3. Client can subscribe to regions or detections
    4. Server broadcasts updates to subscribed clients

    Client Messages:
    - {"event_type": "subscribe", "payload": {"bbox": [...], "detection_id": "..."}}
    - {"event_type": "unsubscribe", "payload": {"all": true}}
    - {"event_type": "request_status", "payload": {"detection_id": "..."}}
    - {"event_type": "ping", "payload": {}}

    Server Messages:
    - {"event_type": "connection_ack", "payload": {"session_id": "..."}}
    - {"event_type": "flood_update", "payload": {...}}
    - {"event_type": "flood_delta", "payload": {...}}
    - {"event_type": "building_impact", "payload": {...}}
    - {"event_type": "agent_decision", "payload": {...}}
    - {"event_type": "error", "payload": {"code": "...", "message": "..."}}
    """
    manager = get_connection_manager()

    # Build client info from connection metadata
    client_info: dict[str, Any] = {
        "client_id": client_id,
        "client_host": websocket.client.host if websocket.client else None,
    }

    try:
        # Accept connection and get session ID
        session_id = await manager.connect(websocket, client_info)
        logger.info(f"WebSocket connected: {session_id}")

        # Message loop
        while True:
            try:
                # Wait for message
                raw_message = await websocket.receive_text()

                # Handle message
                await manager.handle_message(session_id, raw_message)

            except WebSocketDisconnect:
                logger.info(f"WebSocket disconnected: {session_id}")
                break

    except Exception as e:
        logger.error(f"WebSocket error: {e}", exc_info=True)

    finally:
        # Cleanup
        await manager.disconnect(session_id)


@router.get("/ws/stats")
async def websocket_stats() -> dict[str, Any]:
    """
    Get WebSocket connection statistics.

    Returns:
        Current connection count and other stats
    """
    manager = get_connection_manager()
    return {
        "active_connections": manager.connection_count,
        "max_connections": manager._settings.ws_max_connections,
    }
