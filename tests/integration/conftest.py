"""One isolated all-profiles stack per session (or an existing one via AGENTOS_TEST_GATEWAY_URL)."""

import os
from collections.abc import Callable, Iterator

import pytest

from agentos_tests.compose import ALL_PROFILES, ComposeProject
from agentos_tests.gateway import Client


@pytest.fixture(scope="session")
def stack() -> Iterator[ComposeProject | None]:
    if os.environ.get("AGENTOS_TEST_GATEWAY_URL"):
        yield None
        return
    project = ComposeProject.isolated("integration")
    project.up(ALL_PROFILES)
    try:
        yield project
    finally:
        if not os.environ.get("AGENTOS_TEST_KEEP_STACK"):
            project.down()


@pytest.fixture
def own_stack(stack: ComposeProject | None) -> ComposeProject:
    """Tests that stop or inspect containers need the stack this session started."""
    if stack is None:
        pytest.skip(
            "stops or inspects containers; unset AGENTOS_TEST_GATEWAY_URL to use an isolated stack"
        )
    return stack


@pytest.fixture(scope="session")
def gateway_url(stack: ComposeProject | None) -> str:
    return os.environ.get("AGENTOS_TEST_GATEWAY_URL") or (stack.gateway_url if stack else "")


@pytest.fixture
def sign_in(gateway_url: str) -> Iterator[Callable[[str], Client]]:
    clients: list[Client] = []

    def make(email: str) -> Client:
        client = Client(gateway_url).sign_in(email)
        clients.append(client)
        return client

    yield make
    for client in clients:
        client.close()
