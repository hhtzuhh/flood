"""
WebSocket Connection Manager

Manages all active WebSocket connections with support for:
- Connection tracking and cleanup
- Region-based subscriptions (bbox filtering)
- Broadcast to all or filtered connections
- Heartbeat/keepalive handling

Thread-safe implementation for use with async FastAPI.
"""

import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional
from uuid import uuid4

from fastapi import WebSocket, WebSocketDisconnect

from server.config import get_settings
from server.models.websocket_events import (
    WSEventType,
    WSMessage,
    create_connection_ack,
    create_error,
)

logger = logging.getLogger("flood.websocket.manager")


@dataclass
class ClientConnection:
    """
    Represents a connected WebSocket client.

    Tracks connection metadata and subscriptions.
    """

    websocket: WebSocket
    session_id: str
    connected_at: datetime = field(default_factory=datetime.utcnow)
    last_ping: datetime = field(default_factory=datetime.utcnow)

    # Subscriptions
    subscribed_bboxes: list[list[float]] = field(default_factory=list)
    subscribed_detections: set[str] = field(default_factory=set)

    # Client metadata
    client_info: dict[str, Any] = field(default_factory=dict)

    def is_subscribed_to_bbox(self, bbox: list[float]) -> bool:
        """
        Check if client is subscribed to a bounding box.

        Returns True if client has no bbox subscriptions (subscribed to all)
        or if the given bbox overlaps with any subscribed bbox.
        """
        if not self.subscribed_bboxes:
            return True  # No filter = subscribed to all

        for sub_bbox in self.subscribed_bboxes:
            if self._bboxes_overlap(sub_bbox, bbox):
                return True
        return False

    def is_subscribed_to_detection(self, detection_id: str) -> bool:
        """Check if client is subscribed to a specific detection."""
        if not self.subscribed_detections:
            return True  # No filter = subscribed to all
        return detection_id in self.subscribed_detections

    @staticmethod
    def _bboxes_overlap(bbox1: list[float], bbox2: list[float]) -> bool:
        """Check if two bounding boxes overlap."""
        # bbox format: [min_lon, min_lat, max_lon, max_lat]
        return not (
            bbox1[2] < bbox2[0] or  # bbox1 is left of bbox2
            bbox1[0] > bbox2[2] or  # bbox1 is right of bbox2
            bbox1[3] < bbox2[1] or  # bbox1 is below bbox2
            bbox1[1] > bbox2[3]     # bbox1 is above bbox2
        )


class ConnectionManager:
    """
    Manages WebSocket connections and message broadcasting.

    Features:
    - Thread-safe connection tracking
    - Subscription-based filtering
    - Automatic cleanup on disconnect
    - Heartbeat monitoring

    Example:
        manager = ConnectionManager()

        @app.websocket("/ws")
        async def websocket_endpoint(websocket: WebSocket):
            session_id = await manager.connect(websocket)
            try:
                while True:
                    data = await websocket.receive_text()
                    await manager.handle_message(session_id, data)
            except WebSocketDisconnect:
                await manager.disconnect(session_id)
    """

    def __init__(self):
        """Initialize the connection manager."""
        self._connections: dict[str, ClientConnection] = {}
        self._lock = asyncio.Lock()
        self._settings = get_settings()
        logger.info("ConnectionManager initialized")

    @property
    def connection_count(self) -> int:
        """Get current number of active connections."""
        return len(self._connections)

    async def connect(
        self,
        websocket: WebSocket,
        client_info: Optional[dict[str, Any]] = None,
    ) -> str:
        """
        Accept a new WebSocket connection.

        Args:
            websocket: FastAPI WebSocket instance
            client_info: Optional client metadata (user agent, etc.)

        Returns:
            Session ID for the new connection

        Raises:
            Exception: If max connections exceeded
        """
        # Check connection limit
        if self.connection_count >= self._settings.ws_max_connections:
            logger.warning("Max WebSocket connections reached, rejecting new connection")
            await websocket.close(code=1013, reason="Max connections exceeded")
            raise Exception("Max connections exceeded")

        # Accept the connection
        await websocket.accept()

        # Generate session ID
        session_id = str(uuid4())

        # Create connection record
        connection = ClientConnection(
            websocket=websocket,
            session_id=session_id,
            client_info=client_info or {},
        )

        # Store connection
        async with self._lock:
            self._connections[session_id] = connection

        logger.info(f"Client connected: {session_id} (total: {self.connection_count})")

        # Send connection acknowledgment
        ack_message = create_connection_ack(session_id)
        await self._send_to_client(session_id, ack_message)

        return session_id

    async def disconnect(self, session_id: str) -> None:
        """
        Remove a WebSocket connection.

        Args:
            session_id: Session ID to disconnect
        """
        async with self._lock:
            if session_id in self._connections:
                del self._connections[session_id]
                logger.info(f"Client disconnected: {session_id} (total: {self.connection_count})")

    async def handle_message(self, session_id: str, raw_message: str) -> None:
        """
        Process an incoming WebSocket message.

        Args:
            session_id: Source client session ID
            raw_message: Raw JSON message string
        """
        try:
            message = WSMessage.from_json(raw_message)
            logger.debug(f"[{session_id}] Received: {message.event_type}")

            # Route to appropriate handler
            if message.event_type == WSEventType.SUBSCRIBE:
                await self._handle_subscribe(session_id, message.payload)
            elif message.event_type == WSEventType.UNSUBSCRIBE:
                await self._handle_unsubscribe(session_id, message.payload)
            elif message.event_type == WSEventType.REQUEST_STATUS:
                await self._handle_request_status(session_id, message.payload)
            elif message.event_type == WSEventType.PING:
                await self._handle_ping(session_id)
            else:
                logger.warning(f"[{session_id}] Unknown event type: {message.event_type}")
                error = create_error(
                    "UNKNOWN_EVENT",
                    f"Unknown event type: {message.event_type}",
                )
                await self._send_to_client(session_id, error)

        except json.JSONDecodeError as e:
            logger.error(f"[{session_id}] Invalid JSON: {e}")
            error = create_error("INVALID_JSON", "Message is not valid JSON")
            await self._send_to_client(session_id, error)
        except Exception as e:
            logger.error(f"[{session_id}] Error handling message: {e}", exc_info=True)
            error = create_error("INTERNAL_ERROR", str(e))
            await self._send_to_client(session_id, error)

    async def broadcast(
        self,
        message: WSMessage,
        bbox: Optional[list[float]] = None,
        detection_id: Optional[str] = None,
    ) -> int:
        """
        Broadcast a message to subscribed clients.

        Args:
            message: Message to broadcast
            bbox: Optional bbox filter (only send to clients subscribed to this area)
            detection_id: Optional detection ID filter

        Returns:
            Number of clients the message was sent to
        """
        sent_count = 0

        async with self._lock:
            for session_id, connection in list(self._connections.items()):
                # Apply filters
                if bbox and not connection.is_subscribed_to_bbox(bbox):
                    continue
                if detection_id and not connection.is_subscribed_to_detection(detection_id):
                    continue

                # Send message
                try:
                    await connection.websocket.send_text(message.to_json())
                    sent_count += 1
                except Exception as e:
                    logger.error(f"[{session_id}] Failed to send message: {e}")
                    # Mark for cleanup
                    await self.disconnect(session_id)

        logger.debug(f"Broadcast {message.event_type} to {sent_count} clients")
        return sent_count

    async def broadcast_flood_update(
        self,
        detection_id: str,
        status: str,
        bbox: list[float],
        **kwargs,
    ) -> int:
        """
        Broadcast a flood update to subscribed clients.

        Convenience method for common flood update broadcasts.
        """
        from server.models.websocket_events import create_flood_update

        message = create_flood_update(
            detection_id=detection_id,
            status=status,
            bbox=bbox,
            **kwargs,
        )
        return await self.broadcast(message, bbox=bbox, detection_id=detection_id)

    async def broadcast_flood_delta(
        self,
        detection_id: str,
        delta_type: str,
        tick_number: int,
        bbox: Optional[list[float]] = None,
        **kwargs,
    ) -> int:
        """
        Broadcast a flood delta (simulation tick) to subscribed clients.
        """
        from server.models.websocket_events import create_flood_delta

        message = create_flood_delta(
            detection_id=detection_id,
            delta_type=delta_type,
            tick_number=tick_number,
            **kwargs,
        )
        return await self.broadcast(message, bbox=bbox, detection_id=detection_id)

    # =========================================================================
    # Private Methods
    # =========================================================================

    async def _send_to_client(self, session_id: str, message: WSMessage) -> bool:
        """Send a message to a specific client."""
        async with self._lock:
            connection = self._connections.get(session_id)
            if not connection:
                return False

            try:
                await connection.websocket.send_text(message.to_json())
                return True
            except Exception as e:
                logger.error(f"[{session_id}] Failed to send: {e}")
                return False

    async def _handle_subscribe(self, session_id: str, payload: dict[str, Any]) -> None:
        """Handle subscribe event."""
        async with self._lock:
            connection = self._connections.get(session_id)
            if not connection:
                return

            bbox = payload.get("bbox")
            detection_id = payload.get("detection_id")

            if bbox:
                if bbox not in connection.subscribed_bboxes:
                    connection.subscribed_bboxes.append(bbox)
                    logger.info(f"[{session_id}] Subscribed to bbox: {bbox}")

            if detection_id:
                connection.subscribed_detections.add(detection_id)
                logger.info(f"[{session_id}] Subscribed to detection: {detection_id}")

    async def _handle_unsubscribe(self, session_id: str, payload: dict[str, Any]) -> None:
        """Handle unsubscribe event."""
        async with self._lock:
            connection = self._connections.get(session_id)
            if not connection:
                return

            if payload.get("all"):
                connection.subscribed_bboxes.clear()
                connection.subscribed_detections.clear()
                logger.info(f"[{session_id}] Unsubscribed from all")
                return

            bbox = payload.get("bbox")
            detection_id = payload.get("detection_id")

            if bbox and bbox in connection.subscribed_bboxes:
                connection.subscribed_bboxes.remove(bbox)
                logger.info(f"[{session_id}] Unsubscribed from bbox: {bbox}")

            if detection_id and detection_id in connection.subscribed_detections:
                connection.subscribed_detections.discard(detection_id)
                logger.info(f"[{session_id}] Unsubscribed from detection: {detection_id}")

    async def _handle_request_status(self, session_id: str, payload: dict[str, Any]) -> None:
        """Handle request_status event - send current flood status."""
        from server.database import get_db

        detection_id = payload.get("detection_id")

        with get_db() as conn:
            if detection_id:
                # Get specific detection
                result = conn.execute(
                    """
                    SELECT id, status, bbox_min_lon, bbox_min_lat, bbox_max_lon, bbox_max_lat,
                           flood_area_sqkm, flood_coverage_pct
                    FROM flood_detections WHERE id = ?
                    """,
                    [detection_id],
                ).fetchone()
            else:
                # Get latest detection
                result = conn.execute(
                    """
                    SELECT id, status, bbox_min_lon, bbox_min_lat, bbox_max_lon, bbox_max_lat,
                           flood_area_sqkm, flood_coverage_pct
                    FROM flood_detections
                    WHERE status = 'completed'
                    ORDER BY detection_timestamp DESC
                    LIMIT 1
                    """,
                ).fetchone()

        if result:
            from server.models.websocket_events import create_flood_update

            message = create_flood_update(
                detection_id=result[0],
                status=result[1],
                bbox=[result[2], result[3], result[4], result[5]],
                flood_area_sqkm=result[6],
                flood_coverage_pct=result[7],
            )
            await self._send_to_client(session_id, message)
        else:
            error = create_error("NOT_FOUND", "No flood detection found")
            await self._send_to_client(session_id, error)

    async def _handle_ping(self, session_id: str) -> None:
        """Handle ping event - respond with pong."""
        async with self._lock:
            connection = self._connections.get(session_id)
            if connection:
                connection.last_ping = datetime.utcnow()

        pong = WSMessage(event_type=WSEventType.PONG, payload={"session_id": session_id})
        await self._send_to_client(session_id, pong)


# Singleton instance
_manager: Optional[ConnectionManager] = None


def get_connection_manager() -> ConnectionManager:
    """
    Get the WebSocket connection manager singleton.

    Returns:
        ConnectionManager instance
    """
    global _manager
    if _manager is None:
        _manager = ConnectionManager()
    return _manager
