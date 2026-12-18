from datetime import UTC, datetime

from agentos_marketplace.api.serializers import handoff_out
from agentos_marketplace.application.service import LaunchHandoff
from tests.unit.test_visibility import agent, listing

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def test_native_agents_hand_off_to_the_runtime() -> None:
    projection = agent(kind="native", protocol=None, endpoint_url=None)
    offered = listing(projection)
    body = handoff_out(LaunchHandoff(offered, projection, 2, "sha256:" + "b" * 64, "native", NOW))
    assert body["target"] == {
        "mode": "hosted",
        "module": "runtime",
        "endpoint_url": None,
        "protocol": None,
    }
    assert (body["version"], body["agent_id"], body["listing_id"]) == (
        2,
        projection.agent_id,
        offered.id,
    )


def test_external_agents_hand_off_to_their_declared_endpoint() -> None:
    projection = agent()
    body = handoff_out(
        LaunchHandoff(listing(projection), projection, 2, "sha256:" + "b" * 64, "external", NOW)
    )
    assert body["target"] == {
        "mode": "external",
        "module": None,
        "endpoint_url": "https://agents.example.com/a2a",
        "protocol": "a2a",
    }


def test_a_version_endpoint_overrides_the_agent_default() -> None:
    projection = agent()
    endpoint = {"url": "https://agents.example.com/a2a/v2", "protocol": "mcp"}
    handoff = LaunchHandoff(
        listing(projection), projection, 2, "sha256:" + "b" * 64, "external", NOW, endpoint
    )
    assert handoff_out(handoff)["target"] == {
        "mode": "external",
        "module": None,
        "endpoint_url": "https://agents.example.com/a2a/v2",
        "protocol": "mcp",
    }
