import json

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from app.auth import decode_access_token
from app.database.chat_db import AsyncSessionLocal
from app.models.conversation_member import ConversationMember
from app.services.connectionmanager import ConnectionManager


router = APIRouter()
manager = ConnectionManager()


@router.websocket("/ws/{conversation_id}")
async def websocket_endpoint(
    websocket: WebSocket,
    conversation_id: int,
):
    await websocket.accept()

    try:
        auth_message = await websocket.receive_json()
    except WebSocketDisconnect:
        return
    except json.JSONDecodeError:
        await websocket.close(code=1008)
        return

    if not isinstance(auth_message, dict) or auth_message.get("type") != "AUTH":
        await websocket.close(code=1008)
        return

    token = auth_message.get("token")
    if not isinstance(token, str):
        await websocket.close(code=1008)
        return

    try:
        user_id = decode_access_token(token)
    except HTTPException:
        await websocket.close(code=1008)
        return

    async with AsyncSessionLocal() as db:
        membership_result = await db.execute(
            select(ConversationMember.id).where(
                ConversationMember.conversation_id == conversation_id,
                ConversationMember.user_id == user_id,
            )
        )
        is_member = membership_result.scalar_one_or_none() is not None
    if not is_member:
        await websocket.close(code=1008)
        return

    connected = False
    try:
        is_first_connection = await manager.connect(
            conversation_id,
            websocket,
            user_id,
        )
        connected = True

        for online_user_id in manager.connected_user_ids(conversation_id) - {
            user_id
        }:
            await websocket.send_json({
                "type": "USER_ONLINE",
                "conversation_id": conversation_id,
                "user_id": online_user_id,
            })

        if is_first_connection:
            await manager.broadcast(
                conversation_id,
                {
                    "type": "USER_ONLINE",
                    "conversation_id": conversation_id,
                    "user_id": user_id,
                },
                exclude_user_id=user_id,
            )

        while True:
            try:
                data = await websocket.receive_json()
            except json.JSONDecodeError:
                await websocket.send_json({
                    "type": "ERROR",
                    "message": "Invalid JSON payload",
                })
                continue

            if not isinstance(data, dict):
                continue

            if data.get("type") in {"TYPING_START", "TYPING_STOP"}:
                await manager.broadcast(
                    conversation_id,
                    {
                        "type": data["type"],
                        "conversation_id": conversation_id,
                        "user_id": user_id,
                    },
                    exclude_user_id=user_id,
                )
    except WebSocketDisconnect:
        pass
    finally:
        if connected and manager.disconnect(
            conversation_id,
            websocket,
            user_id,
        ):
            await manager.broadcast(
                conversation_id,
                {
                    "type": "USER_OFFLINE",
                    "conversation_id": conversation_id,
                    "user_id": user_id,
                },
                exclude_user_id=user_id,
            )
