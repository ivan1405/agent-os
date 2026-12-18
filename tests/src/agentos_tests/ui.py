"""Browser checks for e2e journeys: accessible names, overflow, focus visibility and contrast."""

from typing import Any

from playwright.sync_api import Page

DESKTOP = {"width": 1280, "height": 800}
MOBILE = {"width": 390, "height": 844}
VIEWPORTS = {"desktop": DESKTOP, "mobile": MOBILE}

_UNNAMED = """() => {
  const controls = document.querySelectorAll(
    'a[href], button, input:not([type=hidden]), select, textarea, [role=button], [role=link], [role=tab]');
  const name = (el) => {
    const labelledBy = (el.getAttribute('aria-labelledby') || '').split(/\\s+/).filter(Boolean)
      .map((id) => document.getElementById(id)?.textContent || '').join(' ');
    const labels = el.labels ? Array.from(el.labels).map((l) => l.textContent).join(' ') : '';
    return [el.getAttribute('aria-label'), labelledBy, labels, el.getAttribute('title'),
            el.getAttribute('alt'), el.tagName === 'INPUT' ? '' : el.textContent]
      .map((v) => (v || '').trim()).find((v) => v.length > 0) || '';
  };
  return Array.from(controls).filter((el) => el.offsetParent !== null && !name(el))
    .map((el) => el.outerHTML.slice(0, 120));
}"""

_OVERFLOW = """() => {
  const viewport = document.documentElement.clientWidth;
  const clipped = Array.from(document.querySelectorAll('body *')).filter((el) => {
    const box = el.getBoundingClientRect();
    return box.width > 0 && (box.right > viewport + 1 || box.left < -1)
      && getComputedStyle(el).position !== 'fixed';
  }).map((el) => el.tagName.toLowerCase() + (el.id ? '#' + el.id : ''));
  return {scroll: document.documentElement.scrollWidth - viewport, clipped};
}"""

_FOCUS_STYLE = """() => {
  const el = document.activeElement;
  if (!el || el === document.body) return null;
  const style = getComputedStyle(el);
  return {name: (el.getAttribute('aria-label') || el.textContent || '').trim(),
          outline: style.outlineStyle !== 'none' && parseFloat(style.outlineWidth) > 0,
          shadow: style.boxShadow !== 'none'};
}"""

_LOW_CONTRAST = """(minimum) => {
  const parse = (c) => (c.match(/[\\d.]+/g) || []).map(Number);
  const luminance = ([r, g, b]) => {
    const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
  };
  const background = (el) => {
    for (let node = el; node; node = node.parentElement) {
      const c = parse(getComputedStyle(node).backgroundColor);
      if (c.length === 3 || (c.length === 4 && c[3] > 0)) return c.slice(0, 3);
    }
    return [255, 255, 255];
  };
  const failures = [];
  for (const el of document.querySelectorAll('body *')) {
    const text = Array.from(el.childNodes).filter((n) => n.nodeType === 3)
      .map((n) => n.textContent.trim()).join(' ').trim();
    if (!text || el.offsetParent === null) continue;
    const fg = parse(getComputedStyle(el).color).slice(0, 3);
    const [a, b] = [luminance(fg), luminance(background(el))].sort((x, y) => y - x);
    const ratio = (a + 0.05) / (b + 0.05);
    if (ratio < minimum) failures.push(text.slice(0, 40) + ' (' + ratio.toFixed(2) + ':1)');
  }
  return failures;
}"""


def unnamed_controls(page: Page) -> list[str]:
    """Visible interactive elements without an accessible name."""
    result: list[str] = page.evaluate(_UNNAMED)
    return result


def overflow(page: Page) -> dict[str, Any]:
    """Horizontal scroll in pixels and elements clipped outside the viewport."""
    result: dict[str, Any] = page.evaluate(_OVERFLOW)
    return result


def tab_through(page: Page, presses: int) -> list[dict[str, Any] | None]:
    """Focus order and whether each focused element shows a focus indicator."""
    stops: list[dict[str, Any] | None] = []
    for _ in range(presses):
        page.keyboard.press("Tab")
        stops.append(page.evaluate(_FOCUS_STYLE))
    return stops


def low_contrast_text(page: Page, minimum: float = 4.5) -> list[str]:
    """Text below the WCAG AA ratio against its nearest opaque background."""
    result: list[str] = page.evaluate(_LOW_CONTRAST, minimum)
    return result
