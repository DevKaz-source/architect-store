from __future__ import annotations

import os

import pytest_asyncio
from cryptography.fernet import Fernet
from sqlalchemy.engine import make_url

# The fixture drops its schema; never inherit the application database.
database_url = os.environ.get("TEST_DATABASE_URL", "sqlite+aiosqlite:///:memory:")
database = make_url(database_url)
if database.drivername != "sqlite+aiosqlite" or database.database != ":memory:":
    if (
        database.drivername != "postgresql+asyncpg"
        or database.host not in {"127.0.0.1", "localhost", "::1"}
        or not (database.database or "").endswith("_tests")
    ):
        raise RuntimeError("TEST_DATABASE_URL must point to a disposable local *_tests database")

os.environ["DATABASE_URL"] = database_url
os.environ["DATA_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
os.environ["APP_ENV"] = "test"

from app import models  # noqa: E402, F401
from app.db import Base, engine  # noqa: E402


@pytest_asyncio.fixture
async def clean_database():
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    try:
        yield
    finally:
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.drop_all)
        finally:
            await engine.dispose()
