"""Fake ``playwright.sync_api`` used by the connector tests.

The fake stands exactly at the third-party library boundary: the connector's
real worker thread imports ``playwright.sync_api.sync_playwright`` lazily, and
the tests replace that module with an in-memory double.  It is not a browser
and never counts as a real-browser acceptance run (see docs/acceptance).
"""

from __future__ import annotations

import sys
import types
from types import SimpleNamespace

import pytest

PNG_BYTES = b"\x89PNG\r\n\x1a\nfake-browser-png"
SNAPSHOT_TEXT = (
    '- heading "Fake page" [level=1]\n'
    '- textbox "Name"\n'
    '- button "Submit"\n'
) * 10


class _FakeState(SimpleNamespace):
    def __init__(self) -> None:
        super().__init__(
            launch_kwargs=[],
            pages=[],
            browsers=[],
            stops=0,
            fail_launch=False,
        )


class _FakeLocator:
    def __init__(self, page, selector: str) -> None:
        self._page = page
        self._selector = selector

    @property
    def first(self):
        return self

    def aria_snapshot(self) -> str:
        return SNAPSHOT_TEXT

    def click(self, timeout=None) -> None:
        if self._selector == "#missing":
            raise RuntimeError("Timeout 10000ms exceeded waiting for locator('#missing')")
        self._page.clicks.append(self._selector)

    def fill(self, text: str, timeout=None) -> None:
        if self._selector == "#missing":
            raise RuntimeError("Timeout 10000ms exceeded waiting for locator('#missing')")
        self._page.fills.append((self._selector, text))

    def press(self, key: str, timeout=None) -> None:
        self._page.presses.append((self._selector, key))


class _FakePage:
    def __init__(self, state: _FakeState) -> None:
        self._state = state
        self.url = "about:blank"
        self._title = "about:blank"
        self.clicks: list[str] = []
        self.fills: list[tuple[str, str]] = []
        self.presses: list[tuple[str, str]] = []
        self.screenshots: list[dict] = []
        self._closed = False

    def goto(self, url: str, wait_until=None, timeout=None, **kwargs):
        self.url = url
        self._title = f"Fake page: {url}"
        return None

    def title(self) -> str:
        return self._title

    def locator(self, selector: str) -> _FakeLocator:
        return _FakeLocator(self, selector)

    def screenshot(self, full_page: bool = False, type: str = "png", **kwargs) -> bytes:
        self.screenshots.append({"full_page": full_page, "type": type})
        return PNG_BYTES

    def is_closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        self._closed = True


class _FakeBrowser:
    def __init__(self, state: _FakeState) -> None:
        self._state = state
        self.connected = True

    def new_page(self) -> _FakePage:
        page = _FakePage(self._state)
        self._state.pages.append(page)
        return page

    def is_connected(self) -> bool:
        return self.connected

    def close(self) -> None:
        self.connected = False


class _FakeChromium:
    def __init__(self, state: _FakeState) -> None:
        self._state = state

    def launch(self, **kwargs):
        self._state.launch_kwargs.append(dict(kwargs))
        if self._state.fail_launch:
            raise RuntimeError("Executable doesn't exist at /fake/chromium")
        browser = _FakeBrowser(self._state)
        self._state.browsers.append(browser)
        return browser


class _FakePlaywright:
    def __init__(self, state: _FakeState) -> None:
        self._state = state
        self.chromium = _FakeChromium(state)

    def stop(self) -> None:
        self._state.stops += 1


class _FakeManager:
    def __init__(self, state: _FakeState) -> None:
        self._state = state

    def start(self) -> _FakePlaywright:
        return _FakePlaywright(self._state)


@pytest.fixture
def fake_playwright(monkeypatch: pytest.MonkeyPatch) -> _FakeState:
    state = _FakeState()
    module = types.ModuleType("playwright.sync_api")
    module.sync_playwright = lambda: _FakeManager(state)  # type: ignore[attr-defined]
    package = types.ModuleType("playwright")
    package.sync_api = module  # type: ignore[attr-defined]
    package.__path__ = []  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "playwright", package)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", module)
    for name in (
        "BROWSER_USE_HEADLESS",
        "PILOTDECK_CHROME_BIN",
        "BROWSER_USE_CHANNEL",
    ):
        monkeypatch.delenv(name, raising=False)
    return state
