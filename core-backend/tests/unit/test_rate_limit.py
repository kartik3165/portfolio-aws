
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.middleware.rate_limit import RateLimitMiddleware, _client_ip, _rule_for


def make_scope(**overrides):
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/admin/login",
        "client": ("203.0.113.9", 1234),
    }
    scope.update(overrides)
    return scope


class StubStore:
    def __init__(self, enabled=True, count=0):
        self._enabled = enabled
        self.count = count
        self.calls = []

    @property
    def enabled(self):
        return self._enabled

    async def increment(self, ip, rule_id, window_seconds):
        self.calls.append((ip, rule_id, window_seconds))
        self.count += 1
        return self.count


def test_client_ip_from_aws_event_httpapi():
    scope = make_scope(
        **{
            "aws.event": {
                "requestContext": {
                    "http": {"method": "POST", "path": "/admin/login", "sourceIp": "198.51.100.7"}
                }
            }
        }
    )
    assert _client_ip(scope) == "198.51.100.7"


def test_client_ip_falls_back_to_scope_client():
    assert _client_ip(make_scope()) == "203.0.113.9"


def test_client_ip_unknown_when_missing():
    assert _client_ip(make_scope(client=None)) == "unknown"


def test_rule_for_most_specific_prefix_wins():
    _prefix, limit, window = _rule_for("/admin/login/totp")
    assert (limit, window) == (10, 60)
    _prefix, limit, window = _rule_for("/admin/login")
    assert (limit, window) == (10, 60)
    assert _rule_for("/admin/login/totp")[0] == "/admin/login/totp"


def test_rule_for_comment_and_no_rule_returns_none():
    assert _rule_for("/public/comment/abc") == ("/public/comment/", 30, 600)
    assert _rule_for("/public/blogs") is None


@pytest.mark.asyncio
async def test_middleware_passes_through_under_limit():
    store = StubStore()
    app = FastAPI()

    @app.post("/admin/login")
    async def login():
        return {"ok": True}

    app.add_middleware(RateLimitMiddleware, store=store)
    client = TestClient(app)
    resp = client.post("/admin/login")
    assert resp.status_code == 200
    assert store.calls and store.calls[0][1] == "/admin/login"


@pytest.mark.asyncio
async def test_middleware_429_after_limit():
    store = StubStore(count=10)
    app = FastAPI()

    @app.post("/admin/login")
    async def login():
        return {"ok": True}

    app.add_middleware(RateLimitMiddleware, store=store)
    client = TestClient(app)
    resp = client.post("/admin/login")
    assert resp.status_code == 429
    assert "Retry-After" in resp.headers


@pytest.mark.asyncio
async def test_middleware_get_on_comment_list_does_not_write():
    store = StubStore()
    app = FastAPI()

    @app.get("/public/comment/abc")
    async def comments():
        return {"ok": True}

    app.add_middleware(RateLimitMiddleware, store=store)
    client = TestClient(app)
    assert client.get("/public/comment/abc").status_code == 200
    assert store.calls == []


@pytest.mark.asyncio
async def test_middleware_post_comment_writes():
    store = StubStore()
    app = FastAPI()

    @app.post("/public/comment/abc")
    async def create_comment():
        return {"ok": True}

    app.add_middleware(RateLimitMiddleware, store=store)
    client = TestClient(app)
    assert client.post("/public/comment/abc").status_code == 200
    assert store.calls and store.calls[0][1] == "/public/comment/"


@pytest.mark.asyncio
async def test_middleware_non_rule_post_does_not_write():
    store = StubStore()
    app = FastAPI()

    @app.post("/public/blogs")
    async def blogs():
        return {"ok": True}

    app.add_middleware(RateLimitMiddleware, store=store)
    client = TestClient(app)
    assert client.post("/public/blogs").status_code == 200
    assert store.calls == []


@pytest.mark.asyncio
async def test_middleware_disabled_store_passthrough():
    store = StubStore(enabled=False)
    app = FastAPI()

    @app.get("/public/blogs")
    async def blogs():
        return {"ok": True}

    app.add_middleware(RateLimitMiddleware, store=store)
    client = TestClient(app)
    assert client.get("/public/blogs").status_code == 200
    assert store.calls == []


@pytest.mark.asyncio
async def test_middleware_options_preflight_not_limited():
    store = StubStore()
    app = FastAPI()

    @app.options("/admin/login")
    async def preflight():
        return {"ok": True}

    app.add_middleware(RateLimitMiddleware, store=store)
    client = TestClient(app)
    assert client.options("/admin/login").status_code == 200
    assert store.calls == []


@pytest.mark.asyncio
async def test_middleware_fails_open_on_store_error():
    store = StubStore()

    async def boom(*args, **kwargs):
        raise RuntimeError("db down")

    store.increment = boom
    app = FastAPI()

    @app.post("/admin/login")
    async def login():
        return {"ok": True}

    app.add_middleware(RateLimitMiddleware, store=store)
    client = TestClient(app)
    assert client.post("/admin/login").status_code == 200