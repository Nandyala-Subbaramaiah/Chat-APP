import asyncio
import logging

from fastapi import WebSocket, WebSocketDisconnect

from app.services.redis_service import (
    pop_offline_messages,
    push_offline_message,
    requeue_offline_messages,
)

logger = logging.getLogger(__name__)


class ConnectionManager:
    def __init__(self):
        self.active_connections: dict[int, dict[int, list[WebSocket]]] = {}
        self._user_locks: dict[int, asyncio.Lock] = {}

    def _user_lock(self, user_id: int) -> asyncio.Lock:
        if user_id not in self._user_locks:
            self._user_locks[user_id] = asyncio.Lock()
        return self._user_locks[user_id]

    async def connect(
        self,
        conversation_id: int,
        websocket: WebSocket,
        user_id: int,
    ) -> bool:
        async with self._user_lock(user_id):
            await self.send_offline_messages(
                conversation_id,
                websocket,
                user_id,
            )

            conversation_connections = self.active_connections.setdefault(
                conversation_id, {}
            )
            user_connections = conversation_connections.setdefault(user_id, [])
            is_first_connection = not user_connections
            user_connections.append(websocket)
            return is_first_connection

    def disconnect(
        self,
        conversation_id: int,
        websocket: WebSocket,
        user_id: int,
    ) -> bool:
        conversation_connections = self.active_connections.get(conversation_id)
        if conversation_connections is None:
            return False

        user_connections = conversation_connections.get(user_id)
        if user_connections is None or websocket not in user_connections:
            return False

        user_connections.remove(websocket)
        is_last_connection = not user_connections
        if is_last_connection:
            del conversation_connections[user_id]
        if not conversation_connections:
            del self.active_connections[conversation_id]
        return is_last_connection

    def connected_user_ids(self, conversation_id: int) -> set[int]:
        return set(self.active_connections.get(conversation_id, {}))

    async def send_offline_messages(
        self,
        conversation_id: int,
        websocket: WebSocket,
        user_id: int,
    ) -> None:
        queued_messages = pop_offline_messages(user_id, conversation_id)
        for index, message in enumerate(queued_messages):
            try:
                await websocket.send_json(message)
            except (WebSocketDisconnect, RuntimeError, OSError):
                logger.exception(
                    "Could not deliver queued messages to user %s",
                    user_id,
                )
                requeue_offline_messages(
                    user_id,
                    conversation_id,
                    queued_messages[index:],
                )
                raise

    async def send_to_users(
        self,
        conversation_id: int,
        user_ids: set[int],
        message: dict,
    ) -> None:
        for user_id in sorted(user_ids):
            async with self._user_lock(user_id):
                connections = self.active_connections.get(
                    conversation_id, {}
                ).get(user_id, [])

                if not connections:
                    push_offline_message(user_id, conversation_id, message)
                    continue

                delivered = False
                for connection in list(connections):
                    try:
                        await connection.send_json(message)
                        delivered = True
                    except (WebSocketDisconnect, RuntimeError, OSError):
                        logger.exception(
                            "Could not send WebSocket message to user %s",
                            user_id,
                        )
                        self.disconnect(
                            conversation_id,
                            connection,
                            user_id,
                        )

                if not delivered:
                    push_offline_message(user_id, conversation_id, message)

    async def broadcast(
        self,
        conversation_id: int,
        message: dict,
        exclude_user_id: int | None = None,
    ) -> None:
        conversation_connections = self.active_connections.get(
            conversation_id, {}
        )
        for user_id, connections in list(conversation_connections.items()):
            if user_id == exclude_user_id:
                continue
            for connection in list(connections):
                try:
                    await connection.send_json(message)
                except (WebSocketDisconnect, RuntimeError, OSError):
                    logger.exception(
                        "Could not broadcast WebSocket event to user %s",
                        user_id,
                    )
                    self.disconnect(conversation_id, connection, user_id)
