import asyncio
from uuid import uuid4

from fastapi.testclient import TestClient
from app.database.chat_db import AsyncSessionLocal
from app.auth import create_access_token
from app.main import app
from app.models.conversation import Conversation
from app.models.conversation_member import ConversationMember
from app.models.users import User


async def verify_chat():
    async with AsyncSessionLocal() as db:
        test_id = uuid4().hex
        sender = User(
            username=f'alice-verify-{test_id}',
            email=f'alice-{test_id}@example.com',
            password_hash='verify-only',
        )
        recipient = User(
            username=f'bob-verify-{test_id}',
            email=f'bob-{test_id}@example.com',
            password_hash='verify-only',
        )
        db.add_all([sender, recipient])
        await db.commit()
        await db.refresh(sender)
        await db.refresh(recipient)

        conversation = Conversation()
        other_conversation = Conversation()
        db.add(conversation)
        db.add(other_conversation)
        await db.commit()
        await db.refresh(conversation)
        await db.refresh(other_conversation)

        db.add_all([
            ConversationMember(
                conversation_id=conversation.id,
                user_id=sender.id,
            ),
            ConversationMember(
                conversation_id=conversation.id,
                user_id=recipient.id,
            ),
            ConversationMember(
                conversation_id=other_conversation.id,
                user_id=sender.id,
            ),
            ConversationMember(
                conversation_id=other_conversation.id,
                user_id=recipient.id,
            ),
        ])
        await db.commit()

        sender_token = create_access_token(sender.id)
        recipient_token = create_access_token(recipient.id)

        with TestClient(app) as client:
            start_response = client.post(
                f'/conversations/start/{recipient.id}',
                headers={'Authorization': f'Bearer {sender_token}'},
            )
            assert start_response.status_code == 200
            started_conversation_id = start_response.json()['conversation_id']
            started_conversation = client.get(
                f'/conversations/{started_conversation_id}'
            )
            assert started_conversation.status_code == 200
            assert {
                participant['user_id']
                for participant in started_conversation.json()['participants']
            } == {sender.id, recipient.id}

            with client.websocket_connect(f'/ws/{conversation.id}') as websocket:
                websocket.send_json({
                    'type': 'AUTH',
                    'token': recipient_token,
                })
                response = client.post(
                    '/messages/',
                    json={
                        'conversation_id': conversation.id,
                        'message': 'hello live chat verify'
                    },
                    headers={'Authorization': f'Bearer {sender_token}'},
                )
                payload = websocket.receive_json()
                assert response.status_code == 200
                assert payload['type'] == 'NEW_MESSAGE'
                assert payload['message']['message'] == 'hello live chat verify'
                assert payload['message']['conversation_id'] == conversation.id

            offline_response = client.post(
                '/messages/',
                json={
                    'conversation_id': conversation.id,
                    'message': 'hello after reconnect',
                },
                headers={'Authorization': f'Bearer {sender_token}'},
            )
            assert offline_response.status_code == 200

            other_offline_response = client.post(
                '/messages/',
                json={
                    'conversation_id': other_conversation.id,
                    'message': 'message for another conversation',
                },
                headers={'Authorization': f'Bearer {sender_token}'},
            )
            assert other_offline_response.status_code == 200

            with client.websocket_connect(f'/ws/{conversation.id}') as websocket:
                websocket.send_json({
                    'type': 'AUTH',
                    'token': recipient_token,
                })
                queued_message = websocket.receive_json()
                assert queued_message['message']['message'] == 'hello after reconnect'

            with client.websocket_connect(
                f'/ws/{other_conversation.id}'
            ) as websocket:
                websocket.send_json({
                    'type': 'AUTH',
                    'token': recipient_token,
                })
                queued_message = websocket.receive_json()
                assert queued_message['message']['message'] == (
                    'message for another conversation'
                )

asyncio.run(verify_chat())
print('WebSocket live, offline, and conversation isolation checks passed')
