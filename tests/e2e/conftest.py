"""Playwright fixtures: one Chromium per session, a page per viewport (desktop and narrow mobile)."""

import os
from collections.abc import Iterator

import pytest
from playwright.sync_api import Browser, Error, Page, sync_playwright

from agentos_tests.ui import VIEWPORTS


@pytest.fixture(scope="session")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        try:
            launched = playwright.chromium.launch()
        except Error as exc:
            pytest.skip(
                f"Chromium for Playwright is not installed (`uv run playwright install chromium`): {exc.message.splitlines()[0]}"
            )
        yield launched
        launched.close()


@pytest.fixture(params=sorted(VIEWPORTS), ids=sorted(VIEWPORTS))
def page(browser: Browser, request: pytest.FixtureRequest) -> Iterator[Page]:
    context = browser.new_context(viewport=VIEWPORTS[request.param])  # type: ignore[arg-type]
    yield context.new_page()
    context.close()


@pytest.fixture(scope="session")
def ui_url() -> str:
    url = os.environ.get("AGENTOS_TEST_UI_URL")
    if not url:
        pytest.skip(
            "set AGENTOS_TEST_UI_URL to the gateway origin of a running stack (single browser origin)"
        )
    return url.rstrip("/")
