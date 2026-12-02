import os
import sys

from cryptography.fernet import Fernet

# Hermetic settings, applied before the app is imported. Real env/.env values
# (AWS profile, R2 keys, admin password, SSM params) must never leak into tests,
# and no test may reach a real AWS/R2/Cloudflare endpoint.
os.environ.update({
    "DATABASE_URL": "sqlite+aiosqlite:///:memory:",
    "JWT_SECRET": "test-jwt-secret-with-enough-length-1234567890",
    "ADMIN_EMAIL": "admin@example.com",
    "ADMIN_PASSWORD": "ChangeMeStrongPassword123!",
    "BOOTSTRAP_SECRET": "bootstrap-secret",
    "TOTP_ENCRYPTION_KEY": Fernet.generate_key().decode(),
    "AUTH_COOKIE_SECURE": "false",
    "AUTH_COOKIE_SAMESITE": "lax",
    "SITE_URL": "https://example.com",
    "ALLOWED_ORIGINS": "http://localhost:5173",
    "AWS_ACCESS_KEY_ID": "testing",
    "AWS_SECRET_ACCESS_KEY": "testing",
    "AWS_SHARED_CREDENTIALS_FILE": "/nonexistent",
    "AWS_CONFIG_FILE": "/nonexistent",
    "DYNAMODB_ENDPOINT": "http://127.0.0.1:9",
    "R2_ACCOUNT_ID": "test-account",
    "R2_ACCESS_KEY_ID": "test-key",
    "R2_SECRET_ACCESS_KEY": "test-secret",
    "R2_BUCKET_NAME": "test-bucket",
    "R2_PUBLIC_BASE_URL": "https://img.example.com",
})
for _param in [k for k in os.environ if k.endswith("_PARAM")]:
    del os.environ[_param]

import pytest
import pytest_asyncio
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.core.security import create_access_token
from app.db.models import Base
from app.main import app
from app.middleware.rate_limit import RateLimitMiddleware

test_engine = create_async_engine(
    "sqlite+aiosqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestSessionFactory = async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False)


class FakeTable:
    """In-memory DynamoDB table covering the expressions this app uses."""

    def __init__(self):
        self.items = {}

    @staticmethod
    def _key(key):
        return tuple(sorted(key.items()))

    def get_item(self, Key):
        item = self.items.get(self._key(Key))
        return {"Item": dict(item)} if item else {}

    def put_item(self, Item):
        key = {k: Item[k] for k in ("PK", "SK") if k in Item}
        self.items[self._key(key)] = dict(Item)

    def delete_item(self, Key):
        self.items.pop(self._key(Key), None)

    def update_item(self, Key, UpdateExpression, ExpressionAttributeValues,
                    ConditionExpression=None, ReturnValues=None):
        vals = ExpressionAttributeValues
        item = self.items.get(self._key(Key), dict(Key))
        if ConditionExpression:
            # only form used: "attribute_not_exists(f) OR f < :v"
            field = ConditionExpression.split("(")[1].split(")")[0]
            ref = ConditionExpression.rsplit("<", 1)[1].strip()
            if field in item and not item[field] < vals[ref]:
                raise ClientError(
                    {"Error": {"Code": "ConditionalCheckFailedException"}}, "UpdateItem"
                )
        expr = UpdateExpression
        set_part = ""
        if "SET" in expr:
            expr, set_part = expr.split("SET", 1)
        if "ADD" in expr:
            field, ref = expr.replace("ADD", "").split()
            item[field] = item.get(field, 0) + vals[ref]
        for assignment in filter(None, (p.strip() for p in set_part.split(","))):
            field, ref = (s.strip() for s in assignment.split("="))
            item[field] = vals[ref]
        self.items[self._key(Key)] = item
        return {"Attributes": dict(item)} if ReturnValues == "ALL_NEW" else {}


class FakeDynamo:
    def __init__(self):
        self.tables = {}

    def Table(self, name):
        return self.tables.setdefault(name, FakeTable())


@pytest.fixture(autouse=True)
def fake_dynamo(monkeypatch):
    """Route every DynamoDB access (auth repo + rate limiter) to memory."""
    dynamo = FakeDynamo()
    monkeypatch.setattr("app.api.deps.get_dynamo", lambda: dynamo)
    for mw in app.user_middleware:
        if mw.cls is RateLimitMiddleware:
            monkeypatch.setattr(mw.kwargs["store"], "_table", dynamo.Table("RateLimitsTable"))
    return dynamo


@pytest_asyncio.fixture(scope="function")
async def db_session():
    """Fresh in-memory schema per test."""
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with TestSessionFactory() as session:
        yield session
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest.fixture
def client(db_session):
    """TestClient whose requests use the in-memory test database."""
    import app.db.database as db_module

    original_factory = db_module._session_factory
    db_module._session_factory = TestSessionFactory
    with TestClient(app) as test_client:
        yield test_client
    db_module._session_factory = original_factory
    app.dependency_overrides.clear()


@pytest.fixture
def auth_client(client):
    """TestClient with a valid access-token cookie (logged-in admin)."""
    client.cookies.set("access_token", create_access_token({"sub": "admin@example.com"}))
    return client


@pytest.fixture
def broken_repo(client):
    """Override a repo dependency with one whose every method raises."""

    def _install(dep):
        class Broken:
            def __getattr__(self, name):
                async def fail(*args, **kwargs):
                    raise RuntimeError("db down")
                return fail

        app.dependency_overrides[dep] = lambda: Broken()

    return _install
