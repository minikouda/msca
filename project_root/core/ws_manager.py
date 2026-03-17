from fastapi import WebSocket
from typing import Dict, List

class ConnectionManager:
    def __init__(self):
        # session_id -> List[WebSocket] (to allow multiple clients for one session)
        self.active_connections: Dict[str, List[WebSocket]] = {}

    async def connect(self, session_id: str, websocket: WebSocket):
        await websocket.accept()
        if session_id not in self.active_connections:
            self.active_connections[session_id] = []
        self.active_connections[session_id].append(websocket)

    def disconnect(self, session_id: str, websocket: WebSocket):
        if session_id in self.active_connections:
            self.active_connections[session_id].remove(websocket)
            if not self.active_connections[session_id]:
                del self.active_connections[session_id]

    async def broadcast_to_session(self, session_id: str, message: dict):
        if session_id in self.active_connections:
            # Iterate a copy so we can safely remove dead connections mid-loop
            connections = self.active_connections[session_id][:]
            for connection in connections:
                try:
                    await connection.send_json(message)
                except Exception:
                    # Connection is dead — evict it immediately so future broadcasts skip it
                    self.disconnect(session_id, connection)

manager = ConnectionManager()
