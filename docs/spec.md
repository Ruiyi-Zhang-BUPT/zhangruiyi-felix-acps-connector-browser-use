# Spec: pilotdeck.browser-use - ACPs-native Playwright browser connector

Status: implemented (v0.1.0). Contract source: G1
`external-connector-contract.md`, `connector-projects.md`, user rulings
R-04/R-05.

## Problem Statement

PilotDeck's built-in browser-use plugin only exists as a Playwright automation
server wired through the old tool protocol. The programme requires every
MCP-only capability to be rewritten as an ACPs-native connector in its own
repository, loaded by the shared ACPs-R v0.2 runtime and governed by consent,
purpose, data class and audit. Browser automation must keep working
(stateful navigate / inspect / click / type / screenshot) without that old
protocol, and must fail honestly when Playwright or a browser is unavailable.

## Solution

A standalone Python connector `pilotdeck.browser-use` that uses the Playwright
Python library directly. It exposes six capabilities through the standard
`CONNECTOR.capabilities()` / `CONNECTOR.invoke()` seam. One browser session is
kept per connector object on a dedicated worker thread. Missing dependencies
raise `CAPABILITY_UNAVAILABLE`; action failures on a live page come back as
`{"ok": false, "error": ...}`.

## User Stories

1. As a PilotDeck operator, I want `pilotdeck.browser-use.navigate` to open an http/https/file/about URL in a real local browser, so that browser tasks work natively after the old plugin is removed.
2. As a PilotDeck operator, I want the browser page to persist between invocations of the same connector, so that navigate then snapshot then click then type operates on the same page.
3. As an operator, I want `pilotdeck.browser-use.snapshot` to return a readable ARIA snapshot (truncated by `max_chars` with a `truncated` flag), so that a model can inspect page structure without a screenshot.
4. As an operator, I want `pilotdeck.browser-use.click` to click the first element for a selector with a bounded timeout, so that common form workflows work.
5. As an operator, I want `pilotdeck.browser-use.type` to fill a field with text and optionally press Enter, so that search and login-style forms work without extra tools.
6. As an operator, I want `pilotdeck.browser-use.screenshot` to return PNG bytes as base64 (optionally full page) with the current URL/title, so that visual checks work.
7. As an operator, I want `pilotdeck.browser-use.close` to release the browser, and a new action to relaunch it afterwards, so that resources can be cleaned up safely.
8. As the ACPs runtime, I want `capabilities()` to equal the manifest exactly and every id to carry the `pilotdeck.browser-use.` prefix, so that the strict loader and registry accept the connector.
9. As a policy author, I want every capability to declare `allowed_purposes = [tool-invocation, web-automation]`, a data class ceiling and `allow_raw_sensitive = false`, so that purpose mismatch and data class policy can be exercised.
10. As an operator, I want `BROWSER_USE_HEADLESS` (default headless) and `PILOTDECK_CHROME_BIN` / `BROWSER_USE_CHANNEL` to control the browser, so that deployments can use an installed Chrome without extra downloads.
11. As the runtime, I want a missing Playwright package, a missing Chrome binary path or a failed launch to raise a `CAPABILITY_UNAVAILABLE` error, so that failures are fail-closed and never fabricated.
12. As an operator, I want a selector timeout on a live page to return `ok: false` while the session stays usable, so that a failed step does not kill the browser.
13. As a security reviewer, I want navigation limited to http/https/file/about and payloads validated strictly, so that `javascript:` URLs and malformed payloads are rejected before reaching the browser.
14. As a tester, I want the Playwright library boundary faked in tests to exercise the worker-thread protocol, environment handling and error paths on CI without a browser.
15. As an auditor, I want an explicit record of whether a real browser run happened on this host, so that fixtures are not reported as G4 completion.

## Implementation Decisions

- Manifest: `connector_id = pilotdeck.browser-use`, `version = 0.1.0`, entrypoint `acps_connector_browser_use:CONNECTOR`, shared demo-valid agent AIC as `provider_aic`.
- Six capabilities: `pilotdeck.browser-use.navigate`, `.snapshot`, `.click`, `.type`, `.screenshot`, `.close`.
- Data classes: snapshot/type/screenshot are `sensitive_personal`; navigate/click/close are `internal`. `allow_raw_sensitive` false for all. Retention 30 days, screenshot 7 days.
- Errors: `ConnectorUnavailableError` (code `CAPABILITY_UNAVAILABLE`, prefix `CAPABILITY_UNAVAILABLE:`) for missing/broken browser environment; `ConnectorInputError` (`ValueError`) for payload violations; `ConnectorError` base. Action errors on a live page are tool results `{"ok": false, "error": "..."}`.
- Playwright is an optional dependency (`browser` extra, `playwright>=1.40`), imported lazily inside the worker thread so that import errors become `CAPABILITY_UNAVAILABLE` at invocation time, not runtime load failure.
- A dedicated worker thread owns `sync_playwright()`, the browser and the page. Commands are queued with an `Event`/result box; the worker returns `ok`, `tool-error` or `unavailable`. A `threading.Lock` in `Connector` serialises invocations. On `close` or any unavailable outcome the worker thread ends and the next action starts a fresh one.
- `navigate` uses `page.goto(url, wait_until="load", timeout=timeout_ms)`. `click` uses `page.locator(selector).first.click(timeout=...)`. `type` uses `fill(...)` then optional `press("Enter")`. `screenshot` uses `page.screenshot(full_page=..., type="png")`. `snapshot` prefers `locator("body").aria_snapshot()` and falls back to `page.accessibility.snapshot()`.
- Default timeouts: navigate 30000 ms, click/type 10000 ms; payload `timeout_ms` must be 100..120000. `max_chars` 100..500000 (default 40000). Text at most 10000 characters, selector at most 1000, URL at most 8192.
- URL scheme allow-list: http, https, file, about. Unknown payload fields and wrong types are rejected before any browser touch.
- Only standard library at import time; no MCP/A2A dependency, config or endpoint.

## Testing Decisions

- Public seam: `CONNECTOR.capabilities()` and `Connector().invoke(...)`, the manifest file, and the shared-loader contract test.
- Playwright boundary fake: a fake `playwright.sync_api.sync_playwright` module is installed in `sys.modules` (tests/conftest.py) with a fake page/locator/browser that records calls. This exercises the real worker-thread queue, env-driven launch options, session persistence, relaunch after close, tool-error handling and unavailable paths.
- Tests cover: manifest equality and prefix; defensive copy; full navigate -> snapshot -> click -> type -> screenshot -> close round trip; session persistence and relaunch; close without a session; snapshot truncation; tool error keeps the session; default headless launch; headless + chrome bin env; channel env; missing Playwright -> unavailable; failed launch -> unavailable; missing chrome bin file -> unavailable; 21 invalid payload cases; unknown capability and non-object payload.
- TDD evidence: `docs/evidence/red.txt` before the module, `docs/evidence/green.txt` after.
- The contract test imports `acps_refactored.native_runtime.connector_contract` and skips if the shared runtime is not on `PYTHONPATH`.
- Fixture tests are not real-browser evidence; the real attempt is recorded separately in `docs/acceptance/README.md`.

## Out of Scope

- The full Playwright automation surface (tabs, frames, dialogs, downloads, routes, file upload, JS evaluation).
- Persistent browser profiles, cookies or authentication storage.
- MCP/A2A compatibility.
- A sandbox for untrusted web content.

## Further Notes

- `type` means Playwright `fill` (replaces the field value), not per-keystroke typing; the manifest description says so.
- `snapshot` returns an ARIA snapshot, not the old tool's ref-annotated element list; click/type take CSS selectors.
- Real-browser acceptance status is in `docs/acceptance/README.md`.
