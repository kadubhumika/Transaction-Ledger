
from fastapi import WebSocket


class ConnectionManager:

    def __init__(self):
        # One user can have multiple active WebSocket connections.
        self.active_connections: dict[str, list[WebSocket]] = {}

    async def connect(self, email: str, websocket: WebSocket):
        """Accept and register a WebSocket."""
        await websocket.accept()
        self.register(email, websocket)

    def register(self, email: str, websocket: WebSocket):
        """Register an already-accepted, authenticated socket."""
        connections = self.active_connections.setdefault(email, [])

        if websocket not in connections:
            connections.append(websocket)

    def disconnect(self, email: str, websocket: WebSocket = None):
        """Remove only the specified connection."""
        connections = self.active_connections.get(email)

        if not connections:
            return

        if websocket is None:
            self.active_connections.pop(email, None)
            return

        if websocket in connections:
            connections.remove(websocket)

        if not connections:
            self.active_connections.pop(email, None)

    async def send_personal_message(self, email: str, message: str):
        """Deliver a message to every local connection for this user."""
        connections = self.active_connections.get(email, [])

        if not connections:
            return

        failed_connections = []

        for websocket in list(connections):
            try:
                await websocket.send_text(message)
            except Exception:
                failed_connections.append(websocket)

        for websocket in failed_connections:
            self.disconnect(email, websocket)


manager = ConnectionManager()
