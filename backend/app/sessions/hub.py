"""WebSocket fan-out for live session updates.

Each API process keeps the sockets connected to it. With SKILLOS_REDIS_URL set (as in
docker compose), updates are published to Redis and every process forwards them to its own
sockets, so a learner connected to one replica sees updates made through another. Without
Redis, updates are delivered in-process, which is fine for a single API server.
"""

import asyncio
import json
import logging
from collections import defaultdict

from fastapi import WebSocket

from app.core.config import get_settings

log = logging.getLogger(__name__)

CHANNEL_PREFIX = "skillos:session:"

_subs: dict[str, set[WebSocket]] = defaultdict(set)
_loop: asyncio.AbstractEventLoop | None = None
_redis = None
_redis_url: str | None = None


async def subscribe(session_id: str, ws: WebSocket) -> None:
    global _loop
    _loop = asyncio.get_running_loop()
    _subs[session_id].add(ws)


def unsubscribe(session_id: str, ws: WebSocket) -> None:
    _subs[session_id].discard(ws)


async def _send(session_id: str, message: dict) -> None:
    for ws in list(_subs.get(session_id, ())):
        try:
            await ws.send_json(message)
        except Exception:
            _subs[session_id].discard(ws)


def _publish_local(session_id: str, message: dict) -> None:
    if not _subs.get(session_id) or _loop is None:
        return
    asyncio.run_coroutine_threadsafe(_send(session_id, message), _loop)


def _client():
    global _redis, _redis_url
    url = get_settings().redis_url
    if not url:
        return None
    if _redis is None or _redis_url != url:
        from redis import Redis

        _redis, _redis_url = Redis.from_url(url, socket_timeout=1, socket_connect_timeout=1), url
    return _redis


def publish(session_id: str, message: dict) -> None:
    """Safe to call from sync route handlers (which run in a worker thread)."""
    r = _client()
    if r is not None:
        try:
            r.publish(CHANNEL_PREFIX + session_id, json.dumps(message, default=str))
            return  # this process's own listener delivers it to local sockets too
        except Exception as e:  # redis.RedisError, connection errors
            log.warning("hub: Redis publish failed, delivering to this server's sockets only: %s", e)
    _publish_local(session_id, message)


async def listen() -> None:
    """Forward updates from Redis to sockets connected to this process. Runs for the app's lifetime.

    Does nothing when Redis isn't configured. Reconnects with backoff if Redis drops."""
    url = get_settings().redis_url
    if not url:
        return
    from redis.asyncio import Redis

    global _loop
    _loop = asyncio.get_running_loop()
    delay = 1.0
    while True:
        client = Redis.from_url(url)
        try:
            async with client.pubsub() as ps:
                await ps.psubscribe(CHANNEL_PREFIX + "*")
                delay = 1.0
                async for msg in ps.listen():
                    if msg.get("type") != "pmessage":
                        continue
                    channel = msg["channel"].decode() if isinstance(msg["channel"], bytes) else msg["channel"]
                    session_id = channel.removeprefix(CHANNEL_PREFIX)
                    if _subs.get(session_id):
                        await _send(session_id, json.loads(msg["data"]))
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("hub: Redis listener lost its connection, retrying in %.0fs: %s", delay, e)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30.0)
        finally:
            await client.aclose()


def reset() -> None:
    global _redis, _redis_url
    _redis = _redis_url = None
