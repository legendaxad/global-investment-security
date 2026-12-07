from collections.abc import AsyncIterator

import pytest

from app.api_client import BackendClient

BACKEND = "http://backend:8000"
API = f"{BACKEND}/api/v1/internal/telegram"
SECRET = "bot-secret-for-tests-0123456789abcdef"
TOKEN = "987654321:AAH-fake_TOKEN_for_tests_xyz0123456789"


@pytest.fixture
async def api() -> AsyncIterator[BackendClient]:
    client = BackendClient(BACKEND, SECRET, timeout=2)
    yield client
    await client.aclose()
