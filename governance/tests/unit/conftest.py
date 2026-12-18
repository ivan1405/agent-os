from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from agentos_governance.main import create_app
from tests.conftest import FakePlatform, FakeRequirements, build_test_container

UNREACHABLE_DATABASE = "postgresql+psycopg://nobody:nothing@127.0.0.1:9/none"


@pytest.fixture
async def client(
    platform: FakePlatform, requirements: FakeRequirements
) -> AsyncIterator[httpx.AsyncClient]:
    engine = create_async_engine(UNREACHABLE_DATABASE)
    container = build_test_container(engine, platform, requirements)
    transport = httpx.ASGITransport(app=create_app(container))
    async with httpx.AsyncClient(transport=transport, base_url="http://governance") as http:
        yield http
    await container.aclose()
    await engine.dispose()


@pytest.fixture
def app_openapi(platform: FakePlatform, requirements: FakeRequirements) -> dict[str, Any]:
    container = build_test_container(
        create_async_engine(UNREACHABLE_DATABASE), platform, requirements
    )
    return create_app(container).openapi()
