"""Workflow 3: import synthetic Claude Code and Codex sessions; inspect sessions, usage and cost."""

import uuid
from collections.abc import Callable
from decimal import Decimal

import pytest

from agentos_tests.gateway import ADA, CORE, MAYA, OPERATOR, Client, eventually, expect
from agentos_tests.journeys import (
    coding_sessions_batch,
    import_sessions,
    licensed,
    model_cost,
    price_model,
)

pytestmark = [
    pytest.mark.requires_stack,
    pytest.mark.requires_modules(*CORE, "ingestion", "observability", "finops"),
    pytest.mark.requires_contracts("identity", "licensing", "ingestion", "finops"),
]


def test_sessions_are_normalized_once_with_exact_token_categories(
    sign_in: Callable[[str], Client],
) -> None:
    operator, ada, maya = sign_in(OPERATOR), sign_in(ADA), sign_in(MAYA)
    run = uuid.uuid4().hex[:8]
    with licensed(operator, "northwind", "ingestion"), licensed(operator, "contoso", "ingestion"):
        imported = import_sessions(ada, run)
        source_id = imported["source"]["id"]
        assert (imported["result"]["usage_recorded"], imported["result"]["rejected"]) == (2, [])

        again = expect(
            ada.call("ingestion", "submitBatch", json=coding_sessions_batch(source_id, run)), 200
        )
        assert (again["usage_recorded"], again["counts"]["accepted"]) == (0, 0)

        sessions = expect(
            ada.call("ingestion", "listSessions", params={"source_id": source_id}), 200
        )["items"]
        assert sorted(
            (s["kind"], s["session_id"], s["usage_record_count"], s["tool_names"]) for s in sessions
        ) == [
            ("claude_code", f"cc-{run}", 1, []),
            ("codex", f"cx-{run}", 1, ["shell"]),
        ]
        assert [
            s["project_label"] for s in sessions if s["project_label"] == "synthetic-invoices"
        ] == []

        usage = expect(ada.call("ingestion", "exportUsage"), 200)["items"]
        tokens = {u["source"]["session_id"]: u["tokens"] for u in usage}
        assert (tokens[f"cc-{run}"], tokens[f"cx-{run}"]) == (
            {
                "input_uncached": 1000,
                "cache_read": 0,
                "cache_write": 0,
                "output": 250,
                "reasoning": None,
            },
            {
                "input_uncached": 400,
                "cache_read": None,
                "cache_write": None,
                "output": 100,
                "reasoning": None,
            },
        ), "reported zeros stay zero and unreported categories stay unknown"
        other_tenant = expect(
            maya.call("ingestion", "listSessions", params={"source_id": source_id}), 200
        )
        assert other_tenant["items"] == []


def test_cost_breakdown_prices_usage_at_synthetic_rates(sign_in: Callable[[str], Client]) -> None:
    operator, ada, run = sign_in(OPERATOR), sign_in(ADA), uuid.uuid4().hex[:8]
    with licensed(operator, "northwind", "ingestion"), licensed(operator, "northwind", "finops"):
        price_model(ada, run)
        import_sessions(ada, run)
        assert eventually(lambda: model_cost(ada, run)) == Decimal("0.004")
