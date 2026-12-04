from fastapi import WebSocket


class ConnectionManager:

    def __init__(self):

        self.active_connections = {}

    async def connect(
        self,
        email: str,
        websocket: WebSocket
    ):
        """Accept AND register (kept for backwards compatibility)."""
        await websocket.accept()

        self.register(email, websocket)

    def register(
        self,
        email: str,
        websocket: WebSocket
    ):
        """Register an already-accepted, already-AUTHENTICATED socket."""
        self.active_connections[email] = websocket

    def disconnect(
        self,
        email: str,
        websocket: WebSocket = None
    ):
        # Only remove the socket that is closing. Otherwise a second tab that
        # closes would drop the first tab's (still open) connection.
        current = self.active_connections.get(email)

        if current is not None and (websocket is None or current is websocket):

            del self.active_connections[email]

    async def send_personal_message(
        self,
        email: str,
        message: str
    ):

        websocket = self.active_connections.get(email)

        if websocket:

            await websocket.send_text(message)


manager = ConnectionManager()
