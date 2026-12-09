"""Shared pytest fixtures for Business Suite backend tests."""

import os
from collections.abc import AsyncIterator

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("LOG_FORMAT", "console")

from app.core.config import get_settings  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest_asyncio.fixture
async def async_client() -> AsyncIterator[AsyncClient]:
    """Yield an AsyncClient bound to a fresh FastAPI application instance."""
    get_settings.cache_clear()
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
