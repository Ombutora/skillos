"""Redis-backed rate limiting and live updates, as used when several API replicas run.

Uses fakeredis (an in-memory Redis) so no server is needed. Skipped if it isn't installed.
"""

import pytest

fakeredis = pytest.importorskip("fakeredis")

from fastapi.testclient import TestClient  # noqa: E402

from app.core import ratelimit  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.main import app  # noqa: E402
from app.sessions import hub  # noqa: E402
from conftest import login  # noqa: E402
from test_session_flow import API, Run, vision  # noqa: E402, F401


@pytest.fixture
def redis_server(monkeypatch):
    """Point the app at one shared fake Redis server, as all replicas would share one real one."""
    import redis.asyncio

    server = fakeredis.FakeServer()
    monkeypatch.setattr(get_settings(), "redis_url", "redis://fake:6379/0")
    monkeypatch.setattr(ratelimit, "_client", lambda: fakeredis.FakeRedis(server=server))
    monkeypatch.setattr(hub, "_client", lambda: fakeredis.FakeRedis(server=server))
    monkeypatch.setattr(redis.asyncio.Redis, "from_url",
                        classmethod(lambda cls, url, **kw: fakeredis.aioredis.FakeRedis(server=server)))
    yield server
    hub.reset()


def test_rate_limit_is_shared_through_redis(redis_server, demo):
    with TestClient(app) as c:
        for _ in range(20):
            c.post(f"{API}/auth/login", json={"email": "nobody@example.com", "password": "wrong-password"})
        # Another replica has its own memory but the same Redis, so it sees the same count.
        ratelimit._hits.clear()
        r = c.post(f"{API}/auth/login", json={"email": "nobody@example.com", "password": "wrong-password"})
        assert r.status_code == 429
    assert any(k.startswith(b"skillos:rl:login:") for k in fakeredis.FakeRedis(server=redis_server).keys())


def test_rate_limit_falls_back_to_memory_when_redis_is_down(monkeypatch, demo):
    import redis

    class Down:
        def pipeline(self):
            raise redis.ConnectionError("redis is down")

    monkeypatch.setattr(get_settings(), "redis_url", "redis://down:6379/0")
    monkeypatch.setattr(ratelimit, "_client", lambda: Down())
    with TestClient(app) as c:
        codes = [c.post(f"{API}/auth/login", json={"email": "nobody@example.com", "password": "x" * 10}).status_code
                 for _ in range(21)]
    assert codes[:20] == [401] * 20 and codes[20] == 429


def test_live_updates_go_through_redis(redis_server, demo, vision):  # noqa: F811
    with TestClient(app) as c:
        learner = login(c, "learner@demo.skillos.dev")
        run = Run(c, learner, "solar_installation_001")
        published = []
        sub = fakeredis.FakeRedis(server=redis_server).pubsub()
        sub.psubscribe(hub.CHANNEL_PREFIX + "*")
        with c.websocket_connect(f"{API}/sessions/{run.id}/ws") as ws:
            ws.send_json({"type": "auth", "token": learner["Authorization"].split()[1]})
            assert ws.receive_json() == {"type": "ready"}
            run.observe("identify_components")
            msg = ws.receive_json()
            assert msg["type"] == "validation" and msg["validation"]["verdict"] == "VERIFIED"
        while (m := sub.get_message(timeout=1)) is not None:
            if m["type"] == "pmessage":
                published.append(m["channel"])
        assert (hub.CHANNEL_PREFIX + run.id).encode() in published
