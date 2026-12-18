"""Built-in tools. Runtime never executes uploaded code: only these functions can run.

`catalog.search` reads a seeded, synthetic, in-memory product catalog. It has no I/O, a
result cap and a time limit enforced by the executor.
"""

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from jsonschema import Draft202012Validator


class ToolArgumentsError(ValueError):
    """The model sent arguments that do not match the tool's input schema."""


@dataclass(frozen=True, slots=True)
class Product:
    id: str
    name: str
    category: str
    price_usd: str
    in_stock: bool


SEED_CATALOG = (
    Product("P-100", "Graphite Laptop Stand", "hardware", "39.00", True),
    Product("P-110", "Quartz USB-C Dock", "hardware", "129.00", True),
    Product("P-120", "Basalt Mechanical Keyboard", "hardware", "89.50", False),
    Product("P-130", "Cobalt 27-inch Monitor", "hardware", "299.00", True),
    Product("P-200", "Nimbus Cloud Backup", "software", "59.99", True),
    Product("P-210", "Atlas Project Planner", "software", "12.00", True),
    Product("P-220", "Lumen Photo Editor", "software", "79.00", True),
    Product("P-300", "Onboarding Workshop", "services", "450.00", True),
    Product("P-310", "Priority Support Plan", "services", "199.00", True),
    Product("P-320", "Data Migration Package", "services", "899.00", False),
)
CATEGORIES = ("hardware", "software", "services")
_WORD = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def _words(text: str) -> set[str]:
    return {word for word in _WORD.findall(text.lower()) if len(word) >= 3}


@dataclass(frozen=True, slots=True)
class BuiltinTool:
    id: str
    name: str
    description: str
    input_schema: dict[str, Any]
    timeout_ms: int
    max_results: int
    handler: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]

    @property
    def function_name(self) -> str:
        """Provider-safe name (`^[A-Za-z0-9_-]{1,64}$`)."""
        return self.id.replace(".", "_")

    async def run(self, arguments: dict[str, Any]) -> dict[str, Any]:
        errors = sorted(Draft202012Validator(self.input_schema).iter_errors(arguments), key=str)
        if errors:
            raise ToolArgumentsError("arguments do not match the tool input schema")
        return await self.handler(arguments)


CATALOG_SEARCH_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["query"],
    "properties": {
        "query": {"type": "string", "minLength": 1, "maxLength": 200},
        "category": {"type": "string", "enum": list(CATEGORIES)},
        "limit": {"type": "integer", "minimum": 1, "maximum": 5},
    },
}


async def _catalog_search(arguments: dict[str, Any]) -> dict[str, Any]:
    query = _words(arguments["query"])
    category = arguments.get("category")
    limit = arguments.get("limit", 5)
    scored: list[tuple[int, Product]] = []
    for product in SEED_CATALOG:
        if category and product.category != category:
            continue
        score = len(query & _words(f"{product.id} {product.name} {product.category}"))
        if score or (category and not query):
            scored.append((score, product))
    scored.sort(key=lambda item: (-item[0], item[1].id))
    items = [
        {
            "id": product.id,
            "name": product.name,
            "category": product.category,
            "price_usd": product.price_usd,
            "in_stock": product.in_stock,
        }
        for _, product in scored[:limit]
    ]
    return {"count": len(items), "items": items, "data": "synthetic_seed"}


CATALOG_SEARCH = BuiltinTool(
    id="catalog.search",
    name="Catalog search",
    description="Search the seeded synthetic product catalog by words in name, id or category.",
    input_schema=CATALOG_SEARCH_SCHEMA,
    timeout_ms=2_000,
    max_results=5,
    handler=_catalog_search,
)
BUILTIN_TOOLS: dict[str, BuiltinTool] = {CATALOG_SEARCH.id: CATALOG_SEARCH}
