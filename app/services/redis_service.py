import json
import logging
import os
from typing import Any, Dict, List

try:
    import redis
except ImportError:  # pragma: no cover - optional dependency in dev/test
    redis = None

REDIS_AVAILABLE = redis is not None
redis_client = None
logger = logging.getLogger(__name__)

if REDIS_AVAILABLE:
    redis_url = os.getenv("REDIS_URL")
    redis_host = os.getenv("REDIS_HOST")
    redis_port = os.getenv("REDIS_PORT")
    if redis_url:
        redis_client = redis.Redis.from_url(
            redis_url,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
    elif redis_host or redis_port:
        redis_client = redis.Redis(
            host=redis_host or "localhost",
            port=int(redis_port or "6379"),
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )

OFFLINE_MESSAGE_PREFIX = "offline_messages"
_IN_MEMORY_OFFLINE: Dict[str, List[Dict[str, Any]]] = {}


def _key(user_id: int, conversation_id: int) -> str:
    return f"{OFFLINE_MESSAGE_PREFIX}:{user_id}:{conversation_id}"


def push_offline_message(
    user_id: int,
    conversation_id: int,
    payload: Dict[str, Any],
) -> bool:
    if user_id is None or conversation_id is None:
        return False

    key = _key(user_id, conversation_id)

    if redis_client is not None:
        try:
            redis_client.rpush(key, json.dumps(payload))
            return True
        except redis.RedisError:
            logger.warning(
                "Could not queue offline message in Redis; using in-process storage"
            )

    _IN_MEMORY_OFFLINE.setdefault(key, []).append(payload)
    return True


def pop_offline_messages(
    user_id: int,
    conversation_id: int,
) -> List[Dict[str, Any]]:
    if user_id is None or conversation_id is None:
        return []

    key = _key(user_id, conversation_id)
    in_memory_messages = _IN_MEMORY_OFFLINE.pop(key, [])

    if redis_client is not None:
        try:
            with redis_client.pipeline(transaction=True) as pipeline:
                pipeline.lrange(key, 0, -1)
                pipeline.delete(key)
                raw_items, _ = pipeline.execute()
            return in_memory_messages + [
                json.loads(item) for item in raw_items
            ]
        except redis.RedisError:
            logger.warning(
                "Could not retrieve offline messages from Redis; using in-process storage"
            )

    return in_memory_messages


def requeue_offline_messages(
    user_id: int,
    conversation_id: int,
    messages: List[Dict[str, Any]],
) -> None:
    if user_id is None or conversation_id is None or not messages:
        return

    key = _key(user_id, conversation_id)
    if redis_client is not None:
        try:
            serialized_messages = [
                json.dumps(message) for message in reversed(messages)
            ]
            redis_client.lpush(key, *serialized_messages)
            return
        except redis.RedisError:
            logger.warning(
                "Could not restore undelivered Redis messages; using in-process storage"
            )

    existing_messages = _IN_MEMORY_OFFLINE.setdefault(key, [])
    _IN_MEMORY_OFFLINE[key] = messages + existing_messages
