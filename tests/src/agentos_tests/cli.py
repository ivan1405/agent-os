"""One console entry point per suite: `uv run agentos-tests-<suite> [pytest args]`."""

import sys

import pytest

from agentos_tests.repo import TESTS_ROOT


def _run(suite: str) -> None:
    args = [
        str(TESTS_ROOT / suite),
        "-c",
        str(TESTS_ROOT / "pyproject.toml"),
        "--rootdir",
        str(TESTS_ROOT),
        *sys.argv[1:],
    ]
    raise SystemExit(pytest.main(args))


def contracts() -> None:
    _run("contracts")


def integration() -> None:
    _run("integration")


def resilience() -> None:
    _run("resilience")


def deployment() -> None:
    _run("deployment")


def e2e() -> None:
    _run("e2e")
