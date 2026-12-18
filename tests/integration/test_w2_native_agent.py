"""Workflow 2: create and publish a native agent, list it, find it in the marketplace, run an exact version."""

from collections.abc import Callable, Iterator

import pytest

from agentos_tests.gateway import (
    ALAN,
    CORE,
    GRACE,
    OPERATOR,
    Client,
    error,
    eventually,
    expect,
    issues,
    unique,
)
from agentos_tests.journeys import (
    licensed_modules,
    publish_native,
    publish_revision,
    run_to_completion,
)

pytestmark = [
    pytest.mark.requires_stack,
    pytest.mark.requires_modules(*CORE, "studio", "runtime", "model-gateway", "marketplace"),
    pytest.mark.requires_contracts("identity", "registry", "studio", "runtime", "marketplace"),
]
INSTRUCTIONS = "Answer with the expense category of the receipt."


@pytest.fixture(autouse=True)
def northwind_licenses(sign_in: Callable[[str], Client]) -> Iterator[None]:
    with licensed_modules(
        sign_in(OPERATOR), "northwind", "studio", "runtime", "model-gateway", "marketplace"
    ):
        yield


def test_published_versions_are_immutable_listed_and_run_exactly(
    sign_in: Callable[[str], Client],
) -> None:
    grace, alan = sign_in(GRACE), sign_in(ALAN)
    name = unique("Expense categorizer")
    v1 = publish_native(grace, name, INSTRUCTIONS)
    agent_id = v1["agent_id"]
    v2 = publish_revision(grace, v1["draft_id"], "Answer with the expense category in capitals.")
    assert (v1["version"], v2["version"], v2["agent_id"]) == (1, 2, agent_id)

    def list_it() -> dict[str, object] | None:
        response = grace.call(
            "marketplace", "publishListing", json={"agent_id": agent_id, "category": "finance"}
        )
        return None if response.status_code == 404 else expect(response, 201)

    listing = eventually(list_it)
    assert (
        listing["agent_id"],
        listing["status"],
        listing["category"],
        listing["pinned_version"],
    ) == (
        agent_id,
        "published",
        "finance",
        None,
    )

    def listed() -> list[dict[str, object]] | None:
        items: list[dict[str, object]] = expect(
            alan.call("marketplace", "searchListings", params={"q": name}), 200
        )["items"]
        return items or None

    listings = eventually(listed)
    assert [(item["agent_id"], item["version"]) for item in listings] == [(agent_id, 2)]
    assert INSTRUCTIONS not in str(listings), "listings must not expose private instructions"

    run = run_to_completion(alan, agent_id, 1, "Taxi receipt 12.50")
    assert (run["status"], run["agent_id"], run["agent_version"]) == ("succeeded", agent_id, 1)
    assert (run["execution"]["provider"], run["execution"]["simulated"]) == ("local", True)
    assert run["execution"]["digest"] == v1["digest"]

    expect(
        grace.call(
            "registry",
            "withdrawVersion",
            path={"agent_id": agent_id, "version": 1},
            json={"reason": "superseded"},
        ),
        200,
    )
    denied = alan.call(
        "runtime",
        "createRun",
        json={"agent_id": agent_id, "agent_version": 1, "input": {"text": "Taxi receipt 12.50"}},
    )
    assert (error(denied), issues(denied)) == ((403, "forbidden"), ["version_withdrawn"])
