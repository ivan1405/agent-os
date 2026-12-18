"""Shared skip markers. Skips are decided at collection so no stack boots for skipped tests."""

import shutil

import pytest

from agentos_tests import skips


def _reason(item: pytest.Item) -> str | None:
    needs_stack = item.get_closest_marker("requires_stack") is not None
    for marker in item.iter_markers("requires_modules"):
        reason = skips.missing_modules(tuple(marker.args))
        if reason is None and needs_stack:
            reason = skips.missing_includes(tuple(marker.args))
        if reason:
            return reason
    for marker in item.iter_markers("requires_contracts"):
        reason = skips.missing_contracts(tuple(marker.args))
        if reason:
            return reason
    if item.get_closest_marker("requires_frontend") is not None:
        reason = skips.missing_frontend()
        if reason:
            return reason
    if needs_stack and shutil.which("docker") is None:
        return "needs Docker with Compose 2.30+ to start the stack"
    return None


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    for item in items:
        reason = _reason(item)
        if reason:
            item.add_marker(pytest.mark.skip(reason=reason))
