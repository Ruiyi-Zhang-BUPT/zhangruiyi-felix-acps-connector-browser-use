"""Behavioral tests for the ACPs-native PilotDeck browser-use connector.

They exercise the public connector interface with a fake ``playwright.sync_api``
module installed at the library boundary.  No real browser is launched here.
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import pytest

import acps_connector_browser_use as connector_module
from acps_connector_browser_use import (
    CONNECTOR,
    Connector,
    ConnectorError,
    ConnectorInputError,
    ConnectorUnavailableError,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((REPO_ROOT / "acps-connector.json").read_text(encoding="utf-8"))
NAVIGATE = "pilotdeck.browser-use.navigate"
SNAPSHOT = "pilotdeck.browser-use.snapshot"
CLICK = "pilotdeck.browser-use.click"
TYPE = "pilotdeck.browser-use.type"
SCREENSHOT = "pilotdeck.browser-use.screenshot"
CLOSE = "pilotdeck.browser-use.close"
ALL_IDS = [NAVIGATE, SNAPSHOT, CLICK, TYPE, SCREENSHOT, CLOSE]


def test_manifest_and_connector_capabilities_are_identical():
    declared = CONNECTOR.capabilities()
    assert declared == MANIFEST["capabilities"]
    assert [item["id"] for item in declared] == ALL_IDS
    for item in declared:
        assert item["id"].startswith("pilotdeck.browser-use.")
        assert len(item["allowed_purposes"]) >= 2
        assert item["input_schema"]["type"] == "object"
        assert item["allow_raw_sensitive"] is False
    assert MANIFEST["connector_id"] == "pilotdeck.browser-use"
    assert MANIFEST["entrypoint"] == "acps_connector_browser_use:CONNECTOR"
    assert set(MANIFEST) == {
        "schema",
        "api_version",
        "connector_id",
        "version",
        "entrypoint",
        "provider_aic",
        "capabilities",
    }


def test_capabilities_returns_a_defensive_copy():
    first = CONNECTOR.capabilities()
    first[0]["id"] = "mutated"
    assert CONNECTOR.capabilities()[0]["id"] == NAVIGATE


def test_navigate_snapshot_click_type_screenshot_round_trip(fake_playwright):
    connector = Connector()
    page = None

    result = connector.invoke(NAVIGATE, {"url": "https://example.invalid/page"})
    assert result["ok"] is True
    assert result["url"] == "https://example.invalid/page"
    assert result["title"] == "Fake page: https://example.invalid/page"
    assert len(fake_playwright.pages) == 1
    page = fake_playwright.pages[0]

    snapshot = connector.invoke(SNAPSHOT, {})
    assert snapshot["ok"] is True
    assert snapshot["format"] == "aria-yaml"
    assert 'button "Submit"' in snapshot["snapshot"]
    assert snapshot["truncated"] is False

    click = connector.invoke(CLICK, {"selector": "#go"})
    assert click["ok"] is True
    assert page.clicks == ["#go"]

    typed = connector.invoke(TYPE, {"selector": "#name", "text": "hello", "submit": True})
    assert typed["ok"] is True
    assert page.fills == [("#name", "hello")]
    assert page.presses == [("#name", "Enter")]

    shot = connector.invoke(SCREENSHOT, {"full_page": True})
    assert shot["ok"] is True
    assert shot["mime_type"] == "image/png"
    assert shot["full_page"] is True
    assert base64.b64decode(shot["image_base64"]).startswith(b"\x89PNG")
    assert page.screenshots == [{"full_page": True, "type": "png"}]

    closed = connector.invoke(CLOSE, {})
    assert closed["ok"] is True
    assert closed["closed"] is True
    assert fake_playwright.stops == 1
    assert page.is_closed() is True


def test_session_persists_between_invocations_and_relaunches_after_close(fake_playwright):
    connector = Connector()
    connector.invoke(NAVIGATE, {"url": "https://example.invalid/one"})
    connector.invoke(NAVIGATE, {"url": "https://example.invalid/two"})
    assert len(fake_playwright.launch_kwargs) == 1
    assert len(fake_playwright.pages) == 1
    assert fake_playwright.pages[0].url == "https://example.invalid/two"

    connector.invoke(CLOSE, {})
    result = connector.invoke(NAVIGATE, {"url": "https://example.invalid/three"})
    assert result["ok"] is True
    assert len(fake_playwright.launch_kwargs) == 2
    assert len(fake_playwright.pages) == 2


def test_close_without_a_session_is_a_no_op(fake_playwright):
    connector = Connector()
    result = connector.invoke(CLOSE, {})
    assert result == {"ok": True, "closed": True, "session_was_open": False}
    assert fake_playwright.launch_kwargs == []


def test_snapshot_truncates_at_max_chars(fake_playwright):
    connector = Connector()
    connector.invoke(NAVIGATE, {"url": "https://example.invalid/"})
    result = connector.invoke(SNAPSHOT, {"max_chars": 100})
    assert result["truncated"] is True
    assert len(result["snapshot"]) == 100


def test_tool_failure_is_ok_false_and_keeps_the_session_alive(fake_playwright):
    connector = Connector()
    connector.invoke(NAVIGATE, {"url": "https://example.invalid/"})
    failed = connector.invoke(CLICK, {"selector": "#missing"})
    assert failed["ok"] is False
    assert "Timeout" in failed["error"]
    still_alive = connector.invoke(SNAPSHOT, {})
    assert still_alive["ok"] is True
    assert len(fake_playwright.launch_kwargs) == 1


def test_default_launch_is_headless_chromium(fake_playwright):
    connector = Connector()
    connector.invoke(NAVIGATE, {"url": "https://example.invalid/"})
    assert fake_playwright.launch_kwargs == [{"headless": True}]


def test_headless_and_chrome_bin_are_read_from_the_environment(
    fake_playwright, monkeypatch, tmp_path
):
    chrome = tmp_path / "chrome"
    chrome.write_bytes(b"#!/bin/sh\n")
    monkeypatch.setenv("BROWSER_USE_HEADLESS", "0")
    monkeypatch.setenv("PILOTDECK_CHROME_BIN", str(chrome))
    connector = Connector()
    connector.invoke(NAVIGATE, {"url": "https://example.invalid/"})
    assert fake_playwright.launch_kwargs == [
        {"headless": False, "executable_path": str(chrome)}
    ]


def test_channel_env_is_used_when_no_chrome_bin_is_set(fake_playwright, monkeypatch):
    monkeypatch.setenv("BROWSER_USE_CHANNEL", "chrome")
    connector = Connector()
    connector.invoke(NAVIGATE, {"url": "https://example.invalid/"})
    assert fake_playwright.launch_kwargs == [{"headless": True, "channel": "chrome"}]


def test_missing_playwright_library_is_capability_unavailable(monkeypatch):
    monkeypatch.setitem(sys.modules, "playwright", None)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", None)
    connector = Connector()
    with pytest.raises(ConnectorUnavailableError) as excinfo:
        connector.invoke(NAVIGATE, {"url": "https://example.invalid/"})
    assert excinfo.value.code == "CAPABILITY_UNAVAILABLE"
    assert str(excinfo.value).startswith("CAPABILITY_UNAVAILABLE:")
    assert "Playwright" in str(excinfo.value)


def test_browser_launch_failure_is_capability_unavailable(fake_playwright):
    fake_playwright.fail_launch = True
    connector = Connector()
    with pytest.raises(ConnectorUnavailableError) as excinfo:
        connector.invoke(NAVIGATE, {"url": "https://example.invalid/"})
    assert "could not be launched" in str(excinfo.value)


def test_missing_chrome_bin_file_is_capability_unavailable(fake_playwright, monkeypatch):
    monkeypatch.setenv("PILOTDECK_CHROME_BIN", "/nonexistent/chrome-binary")
    connector = Connector()
    with pytest.raises(ConnectorUnavailableError) as excinfo:
        connector.invoke(NAVIGATE, {"url": "https://example.invalid/"})
    assert "PILOTDECK_CHROME_BIN" in str(excinfo.value)


@pytest.mark.parametrize(
    ("capability_id", "payload"),
    [
        (NAVIGATE, {}),
        (NAVIGATE, {"url": ""}),
        (NAVIGATE, {"url": 3}),
        (NAVIGATE, {"url": "javascript:alert(1)"}),
        (NAVIGATE, {"url": "https://example.invalid/", "extra": 1}),
        (NAVIGATE, {"url": "https://example.invalid/", "timeout_ms": 50}),
        (SNAPSHOT, {"max_chars": 10}),
        (SNAPSHOT, {"max_chars": True}),
        (SNAPSHOT, {"extra": True}),
        (CLICK, {}),
        (CLICK, {"selector": ""}),
        (CLICK, {"selector": "x" * 1001}),
        (CLICK, {"selector": "#a", "timeout_ms": 999999}),
        (TYPE, {"selector": "#a"}),
        (TYPE, {"selector": "#a", "text": 5}),
        (TYPE, {"selector": "#a", "text": "x" * 10001}),
        (TYPE, {"selector": "#a", "text": "x", "submit": "yes"}),
        (TYPE, {"selector": "#a", "text": "x", "extra": 1}),
        (SCREENSHOT, {"full_page": "yes"}),
        (SCREENSHOT, {"extra": 1}),
        (CLOSE, {"extra": 1}),
    ],
)
def test_input_validation_rejects_bad_payloads(capability_id, payload):
    connector = Connector()
    with pytest.raises(ConnectorInputError):
        connector.invoke(capability_id, payload)


def test_non_object_payload_and_unknown_capability_are_rejected():
    connector = Connector()
    with pytest.raises(ConnectorInputError):
        connector.invoke(NAVIGATE, ["https://example.invalid/"])
    with pytest.raises(ConnectorInputError):
        connector.invoke("pilotdeck.browser-use.not-a-capability", {})


def test_module_exposes_the_connector_object_and_error_hierarchy():
    assert connector_module.CONNECTOR is CONNECTOR
    assert issubclass(ConnectorUnavailableError, ConnectorError)
    assert issubclass(ConnectorInputError, ConnectorError)
    assert issubclass(ConnectorInputError, ValueError)
