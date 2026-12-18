"""Parametrization that turns an empty collection into one clearly explained skip."""

from collections.abc import Callable, Iterable
from typing import Any

import pytest
from _pytest.mark import ParameterSet


def each[T](items: Iterable[T], ident: Callable[[T], str], empty_reason: str) -> list[ParameterSet]:
    params = [pytest.param(item, id=ident(item)) for item in items]
    if params:
        return params
    marks: Any = pytest.mark.skip(reason=empty_reason)
    return [pytest.param(None, id="none-yet", marks=marks)]
