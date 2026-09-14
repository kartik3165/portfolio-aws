import os
import sys

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.core.security import create_access_token
from app.db.models import Base
from app.main import app

# Create in-memory SQLite engine for testing
test_engine = create_async_engine(
    "sqlite+aiosqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)

TestSessionFactory = async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False)


@pytest_asyncio.fixture(scope="function")
async def db_session():
    """Create a fresh database session for each test."""
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    
    async with TestSessionFactory() as session:
        yield session
    
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest.fixture
def client(db_session):
    """TestClient with database session override."""
    import app.db.database as db_module
    
    # Override the session factory
    original_factory = db_module._session_factory
    db_module._session_factory = TestSessionFactory
    
    with TestClient(app) as test_client:
        yield test_client
    
    # Restore
    db_module._session_factory = original_factory


@pytest.fixture
def auth_client(client):
    """TestClient with a valid access-token cookie set (simulates logged-in admin)"""
    token = create_access_token({"sub": "admin@example.com"})
    client.cookies.set("access_token", token)
    return client