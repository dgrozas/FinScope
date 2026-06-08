"""
Test fixtures using pytest-asyncio + httpx async client.
Uses a separate SQLite in-memory DB for tests — no PostgreSQL required.
"""
import asyncio
import uuid
from datetime import date, timedelta

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import Base, get_db
from app.main import app
from app.models.organization import Organization
from app.models.user import User, UserRole
from app.models.cloud_account import CloudAccount, CloudProvider
from app.core.security import hash_password, create_access_token

# Use SQLite for tests (no PostgreSQL needed)
TEST_DB_URL = "sqlite+aiosqlite:///:memory:"


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture(scope="session")
async def test_engine():
    engine = create_async_engine(TEST_DB_URL, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(test_engine):
    SessionFactory = async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False)
    async with SessionFactory() as session:
        yield session
        await session.rollback()


@pytest_asyncio.fixture
async def test_org(db_session):
    org = Organization(name="Test Corp", slug=f"test-{uuid.uuid4().hex[:8]}")
    db_session.add(org)
    await db_session.flush()
    return org


@pytest_asyncio.fixture
async def test_admin(db_session, test_org):
    user = User(
        org_id=test_org.id,
        email=f"admin-{uuid.uuid4().hex[:6]}@test.com",
        full_name="Test Admin",
        hashed_password=hash_password("TestPass1!"),
        role=UserRole.ADMIN,
    )
    db_session.add(user)
    await db_session.flush()
    return user


@pytest_asyncio.fixture
async def test_account(db_session, test_org):
    account = CloudAccount(
        org_id=test_org.id,
        name="Test AWS",
        provider=CloudProvider.AWS,
    )
    db_session.add(account)
    await db_session.flush()
    return account


@pytest_asyncio.fixture
async def auth_headers(test_admin):
    token = create_access_token(str(test_admin.id))
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture
async def client(db_session):
    """Async test client with DB session override."""
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client

    app.dependency_overrides.clear()
