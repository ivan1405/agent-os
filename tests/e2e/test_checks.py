"""The browser checks report real problems: exercised on static pages, no frontend needed."""

from playwright.sync_api import Page

from agentos_tests.ui import low_contrast_text, overflow, tab_through, unnamed_controls

GOOD = """<!doctype html><html><head><style>
body { margin: 0; font: 16px sans-serif; color: #1a1a1a; background: #fff; }
button:focus-visible, a:focus-visible, input:focus-visible { outline: 3px solid #1d4ed8; }
main { max-width: 100%; padding: 8px; box-sizing: border-box; }
</style></head><body><main>
<label for="email">Email</label><input id="email" type="email">
<button type="submit">Sign in</button><a href="#help">Help</a>
</main></body></html>"""

BAD = """<!doctype html><html><head><style>
body { margin: 0; color: #aaa; background: #fff; }
button:focus, input:focus { outline: none; }
.wide { width: 2000px; }
</style></head><body>
<input id="q" type="search"><button><svg width="10" height="10"></svg></button>
<div class="wide" id="table">Wide table</div>
</body></html>"""


def test_accessible_page_passes_every_check(page: Page) -> None:
    page.set_content(GOOD)
    assert unnamed_controls(page) == []
    assert overflow(page) == {"scroll": 0, "clipped": []}
    assert low_contrast_text(page) == []
    stops = tab_through(page, 3)
    assert [(stop or {}).get("outline") for stop in stops] == [True, True, True]


def test_inaccessible_page_reports_each_problem(page: Page) -> None:
    page.set_content(BAD)
    assert unnamed_controls(page) == [
        '<input id="q" type="search">',
        '<button><svg width="10" height="10"></svg></button>',
    ]
    width = page.viewport_size["width"] if page.viewport_size else 0
    assert overflow(page) == {"scroll": 2000 - width, "clipped": ["div#table"]}
    assert low_contrast_text(page) == ["Wide table (2.32:1)"]
    assert [(stop or {}).get("outline") for stop in tab_through(page, 2)] == [False, False]
