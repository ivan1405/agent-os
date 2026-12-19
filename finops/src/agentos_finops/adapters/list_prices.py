import json
from functools import cache
from importlib import resources

from agentos_finops.domain.list_prices import ListPrices


@cache
def bundled_list_prices() -> ListPrices:
    document = resources.files(__package__).joinpath("list_prices.json").read_text("utf-8")
    return ListPrices.from_document(json.loads(document))
