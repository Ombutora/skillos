"""Small fixed-window rate limiter.

With SKILLOS_REDIS_URL set (as in docker compose), counters live in Redis so the limit
holds across every API replica. Without it, counters are in memory per process, which is
fine for a single API server. If Redis can't be reached, the in-memory counter is used
for that request rather than failing the request.
"""

import logging
import time
from collections import defaultdict

from fastapi import HTTPException, Request

from app.core.config import get_settings

log = logging.getLogger(__name__)

_hits: dict[tuple[str, str, int], int] = defaultdict(int)
_redis = None
_redis_url: str | None = None


def _client():
    """A Redis client for the configured URL, or None when Redis isn't configured."""
    global _redis, _redis_url
    url = get_settings().redis_url
    if not url:
        return None
    if _redis is None or _redis_url != url:
        from redis import Redis

        _redis, _redis_url = Redis.from_url(url, socket_timeout=0.5, socket_connect_timeout=0.5), url
    return _redis


def _count_in_memory(key: tuple[str, str, int], window: int) -> int:
    _hits[key] += 1
    if len(_hits) > 10_000:
        for k in [k for k in _hits if k[2] < window]:
            _hits.pop(k, None)
    return _hits[key]


def _count(name: str, ip: str, window: int) -> int:
    r = _client()
    if r is not None:
        rkey = f"skillos:rl:{name}:{ip}:{window}"
        try:
            pipe = r.pipeline()
            pipe.incr(rkey)
            pipe.expire(rkey, 120)
            return int(pipe.execute()[0])
        except Exception as e:  # redis.RedisError, connection errors
            log.warning("rate limiter: Redis unavailable, counting in memory for now: %s", e)
    return _count_in_memory((name, ip, window), window)


def limiter(name: str, per_minute: int):
    def dep(request: Request) -> None:
        ip = request.client.host if request.client else "unknown"
        if _count(name, ip, int(time.time() // 60)) > per_minute:
            raise HTTPException(429, "too many requests, try again in a minute")

    return dep


def reset() -> None:
    _hits.clear()
    global _redis, _redis_url
    _redis = _redis_url = None
