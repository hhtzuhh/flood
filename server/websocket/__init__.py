"""
WebSocket Package

Real-time communication handlers for flood updates:
- Connection management
- Subscription handling
- Broadcast mechanisms

Usage:
    from server.websocket import get_connection_manager, ws_router

    # Include router in FastAPI app
    app.include_router(ws_router)

    # Broadcast updates
    manager = get_connection_manager()
    await manager.broadcast_flood_update(detection_id, status, bbox)
"""

from server.websocket.manager import ConnectionManager, get_connection_manager
from server.websocket.handlers import router as ws_router

__all__ = ["ConnectionManager", "get_connection_manager", "ws_router"]
