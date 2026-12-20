from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import UUID

import pytest

from agentos_registry.application.cursors import Cursors
from agentos_registry.application.errors import NotFound
from agentos_registry.application.service import RegistryService
from agentos_registry.domain.model import (
    Actor,
    Agent,
    AgentKind,
    Lifecycle,
    Provenance,
    ProvenanceSource,
    Visibility,
)
from agentos_registry.domain.similarity import find_duplicate_clusters, find_similar

TENANT = UUID(int=100)
OWNER = UUID(int=200)
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _agent(
    number: int,
    name: str,
    *,
    description: str = "",
    tags: list[str] | None = None,
    capabilities: list[str] | None = None,
    lifecycle: Lifecycle = Lifecycle.ACTIVE,
) -> Agent:
    return Agent(
        id=UUID(int=number),
        tenant_id=TENANT,
        kind=AgentKind.NATIVE,
        name=name,
        description=description,
        owner_id=OWNER,
        team=None,
        tags=tags or [],
        capabilities=capabilities or [],
        provider=None,
        protocol=None,
        endpoint_url=None,
        visibility=Visibility.PRIVATE,
        lifecycle=lifecycle,
        provenance=Provenance(ProvenanceSource.MANUAL, OWNER),
        revision=1,
        latest_version=None,
        created_at=NOW,
        updated_at=NOW + timedelta(days=number),
    )


def test_scores_normalized_fields_and_explains_the_match() -> None:
    candidate = _agent(
        1,
        "Invoice Triage",
        description="Route the supplier invoices",
        capabilities=["Invoice Review"],
        tags=["accounts-payable"],
    )
    unrelated = _agent(
        2,
        "Weather Alerts",
        description="Predict rainfall",
        capabilities=["forecast"],
        tags=["weather"],
    )
    matches = find_similar(
        "INVOICE-TRIAGE!",
        "Route supplier invoices.",
        ["invoice review"],
        ["accounts-payable"],
        [unrelated, candidate],
    )
    assert [(match.agent.id, match.score, match.reasons) for match in matches] == [
        (
            candidate.id,
            1.0,
            [
                "Similar name",
                "Overlapping description",
                "Shared capabilities: invoice, review",
                "Shared tags: accounts, payable",
            ],
        )
    ]


def test_name_only_uses_trigrams_without_penalty_for_missing_query_fields() -> None:
    typo = _agent(1, "Reconcilliation", description="Compare supplier balances")
    exact = _agent(2, "Reconciliation", description="Compare ledger balances")
    retired = _agent(3, "Reconciliation", lifecycle=Lifecycle.RETIRED)
    matches = find_similar("Reconciliation", "", [], [], [typo, exact, retired])
    assert [match.agent.id for match in matches] == [exact.id, typo.id]
    assert matches[0].score == 1.0
    assert 0.65 < matches[1].score < 1.0
    assert matches[1].reasons == ["Similar name"]
    assert find_similar("Reconciliation", "", [], [], [retired, exact], exclude_id=exact.id) == []


def test_empty_or_stop_word_only_query_has_no_matches() -> None:
    candidate = _agent(1, "the", description="and with")
    assert find_similar("  ", "and the", [], [], [candidate]) == []
    assert find_similar("invoice", "", [], [], []) == []


def test_clusters_connect_indirect_matches_and_have_deterministic_order() -> None:
    first = _agent(1, "Alpha Beta")
    bridge = _agent(2, "Beta Gamma")
    third = _agent(3, "Gamma Delta")
    exact_pair = [_agent(4, "Receipt Triage"), _agent(5, "Receipt-Triage")]
    retired = _agent(6, "Receipt Triage", lifecycle=Lifecycle.RETIRED)
    unrelated = _agent(7, "Weather")
    assert find_similar(first.name, "", [], [], [third], threshold=0.32) == []
    agents = [third, first, unrelated, *exact_pair, retired, bridge]
    clusters = find_duplicate_clusters(agents, threshold=0.32)
    assert clusters == find_duplicate_clusters(reversed(agents), threshold=0.32)
    assert [cluster.id for cluster in clusters] == [exact_pair[0].id, first.id]
    assert [[agent.id for agent in cluster.agents] for cluster in clusters] == [
        [exact_pair[1].id, exact_pair[0].id],
        [third.id, bridge.id, first.id],
    ]
    assert clusters[0].score == 1.0
    assert clusters[1].score == 0.39
    assert clusters[1].reasons == ["Similar name"]
    assert find_duplicate_clusters(agents, threshold=0.32, limit=1) == clusters[:1]
    assert find_duplicate_clusters([first, retired]) == []


@pytest.mark.parametrize("existing", [True, False])
async def test_similar_detail_rejects_hidden_or_missing_source_before_scoring(
    existing: bool,
) -> None:
    agent = _agent(1, "Invoice Triage")
    repo = AsyncMock()
    repo.get_agent.return_value = agent if existing else None
    repo.permissions.return_value = {}
    repo.grants.return_value = []

    @asynccontextmanager
    async def uow():
        yield repo

    actor = Actor(TENANT, UUID(int=300), "viewer")
    service = RegistryService(uow, Cursors(b"similarity-test-key"))
    with pytest.raises(NotFound):
        await service.list_similar_agents(actor, agent.id)
    repo.get_agent.assert_awaited_once_with(TENANT, agent.id, lock=False)
    repo.list_similarity_candidates.assert_not_awaited()
