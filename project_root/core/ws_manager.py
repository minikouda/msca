from fastapi import WebSocket
from typing import Dict, List
import logging
import json

logger = logging.getLogger(__name__)

class ConnectionManager:
    def __init__(self):
        # Maps session_id to a list of active WebSockets
        self.active_connections: Dict[str, List[WebSocket]] = {}

    async def connect(self, session_id: str, websocket: WebSocket):
        """Accepts a new WebSocket connection and adds it to the session mapping."""
        await websocket.accept()
        if session_id not in self.active_connections:
            self.active_connections[session_id] = []
        self.active_connections[session_id].append(websocket)
        logger.info(f"WebSocket connected for session {session_id}. Total connections: {len(self.active_connections[session_id])}")

    def disconnect(self, session_id: str, websocket: WebSocket):
        """Removes a WebSocket connection from the session mapping."""
        if session_id in self.active_connections:
            try:
                self.active_connections[session_id].remove(websocket)
                if not self.active_connections[session_id]:
                    del self.active_connections[session_id]
                logger.info(f"WebSocket disconnected for session {session_id}.")
            except ValueError:
                pass

    async def broadcast_to_session(self, session_id: str, message: dict):
        """
        Sends a JSON payload to all WebSockets connected to a specific session.
        This enables real-time streaming of agent thoughts/screenshots to the correct client.
        """
        if session_id in self.active_connections:
            # Create a copy of the list to iterate safely
            for connection in list(self.active_connections[session_id]):
                try:
                    await connection.send_json(message)
                except Exception as e:
                    logger.warning(f"Failed to send message to WebSocket for session {session_id}: {e}")
                    self.disconnect(session_id, connection)

ws_manager = ConnectionManager()
