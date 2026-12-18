import pytest

from agentos_runtime.application.tools import BUILTIN_TOOLS, CATALOG_SEARCH, ToolArgumentsError


async def test_catalog_search_ranks_matches_from_the_seed() -> None:
    result = await CATALOG_SEARCH.run(
        {"query": '{"question": "Which synthetic products are in the hardware category?"}'}
    )
    assert result == {
        "count": 4,
        "items": [
            {"id": "P-100", "name": "Graphite Laptop Stand", "category": "hardware", "price_usd": "39.00", "in_stock": True},
            {"id": "P-110", "name": "Quartz USB-C Dock", "category": "hardware", "price_usd": "129.00", "in_stock": True},
            {"id": "P-120", "name": "Basalt Mechanical Keyboard", "category": "hardware", "price_usd": "89.50", "in_stock": False},
            {"id": "P-130", "name": "Cobalt 27-inch Monitor", "category": "hardware", "price_usd": "299.00", "in_stock": True},
        ],
        "data": "synthetic_seed",
    }  # fmt: skip


async def test_catalog_search_filters_and_caps_results() -> None:
    result = await CATALOG_SEARCH.run({"query": "plan support", "category": "services", "limit": 1})
    assert [item["id"] for item in result["items"]] == ["P-310"]
    nothing = await CATALOG_SEARCH.run({"query": "spaceship"})
    assert nothing["count"] == 0


@pytest.mark.parametrize(
    "arguments",
    [{}, {"query": ""}, {"query": "x", "limit": 50}, {"query": "x", "path": "/etc/passwd"}],
)
async def test_arguments_outside_the_schema_are_rejected(arguments: dict[str, object]) -> None:
    with pytest.raises(ToolArgumentsError):
        await CATALOG_SEARCH.run(arguments)


def test_only_built_in_tools_exist() -> None:
    assert list(BUILTIN_TOOLS) == ["catalog.search"]
    assert CATALOG_SEARCH.function_name == "catalog_search"
    assert (CATALOG_SEARCH.timeout_ms, CATALOG_SEARCH.max_results) == (2_000, 5)
