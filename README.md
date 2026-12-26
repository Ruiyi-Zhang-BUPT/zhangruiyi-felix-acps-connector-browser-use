# zhangruiyi-felix-acps-connector-browser-use

ACPs-native connector for PilotDeck's built-in `browser-use` capability
(`connector_id: pilotdeck.browser-use`). It replaces the former Playwright
automation server wiring with a direct, in-process ACPs connector
(`acps-r-connector/v0.2`) that uses the **Playwright Python library**
(`playwright.sync_api`). No MCP/A2A server, SDK, endpoint or message is used.

## Capabilities

| capability id | input | result |
|---|---|---|
| `pilotdeck.browser-use.navigate` | `{"url": "https://...", "timeout_ms"?: 30000}` | `{"ok", "url", "title"}`; URL schemes: http, https, file, about |
| `pilotdeck.browser-use.snapshot` | `{"max_chars"?: 40000}` | `{"ok", "url", "title", "format": "aria-yaml", "snapshot", "truncated"}` |
| `pilotdeck.browser-use.click` | `{"selector": "#go", "timeout_ms"?: 10000}` | `{"ok", "url", "title"}` |
| `pilotdeck.browser-use.type` | `{"selector": "#q", "text": "...", "submit"?: false, "timeout_ms"?: 10000}` | `{"ok", "url", "title"}`; uses Playwright `fill` then optional Enter |
| `pilotdeck.browser-use.screenshot` | `{"full_page"?: false}` | `{"ok", "url", "title", "mime_type": "image/png", "image_base64", "bytes"}` |
| `pilotdeck.browser-use.close` | `{}` | `{"ok": true, "closed": true, "session_was_open": bool}` |

Every capability declares `allowed_purposes: ["tool-invocation", "web-automation"]`
and `allow_raw_sensitive: false`; data classes and retention are in
`acps-connector.json`.

## Install and register

```sh
python -m pip install -e ".[browser]"   # adds the optional Playwright library
# or: python -m pip install -e ".[test]" (tests use a fake playwright module)
export ACPS_CONNECTOR_SPECS=/abs/path/to/zhangruiyi-felix-acps-connector-browser-use/acps-connector.json
```

The entrypoint is `acps_connector_browser_use:CONNECTOR`. The shared runtime
imports it and checks `capabilities()` against the manifest; without the
`playwright` package, invocations fail closed with `CAPABILITY_UNAVAILABLE`.

Playwright also needs a browser: either run `playwright install chromium` or
point `PILOTDECK_CHROME_BIN` at an installed Chrome/Chromium executable, or set
`BROWSER_USE_CHANNEL=chrome`.

## Environment

Read at browser launch (never accepted as payload fields):

| variable | default | meaning |
|---|---|---|
| `BROWSER_USE_HEADLESS` | `1` | `1`/true = headless, `0`/false = visible browser |
| `PILOTDECK_CHROME_BIN` | unset | Chrome/Chromium executable passed as `executable_path` |
| `BROWSER_USE_CHANNEL` | unset | Playwright channel (e.g. `chrome`) when no bin is set |

## Session and threading model

* One browser/page per connector object, kept across invocations
  (navigate -> snapshot -> click -> type -> screenshot).
* The runtime serves requests on different threads and Playwright's synchronous
  objects are thread-affine. A dedicated worker thread owns Playwright, the
  browser and the page; callers submit commands through a queue and wait.
  A connector lock serialises invocations.
* After `close`, or after a browser/session failure, the next action launches a
  fresh browser.
* A failed action on a live page (for example a selector timeout) returns
  `{"ok": false, "error": "<Type>: <first line>"}` and leaves the session alive.
* Missing Playwright, a missing `PILOTDECK_CHROME_BIN` file, or a failed
  launch/timeout raises `ConnectorUnavailableError` (message prefixed
  `CAPABILITY_UNAVAILABLE:`) -> the runtime records an error audit and returns
  `CAPABILITY_UNAVAILABLE`.
* Payload violations raise `ConnectorInputError`.

## Tests

```sh
PYTHONPATH=src python -m pytest                 # 36 connector tests
PYTHONPATH=src:<acps-refactored>/src python -m pytest   # + shared loader contract test
```

The suite replaces only the `playwright.sync_api` module with a fake at the
library boundary (`tests/conftest.py`); it does not launch a browser.

Real-browser smoke check (needs the `browser` extra and a Chrome binary; it is
not part of pytest):

```sh
PILOTDECK_CHROME_BIN="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  python scripts/verify_real_browser.py
```

See `docs/evidence/` and `docs/acceptance/README.md` (which records the actual
real run made on 2026-12-26).

## Security notes

* Navigation is limited to `http`, `https`, `file`, `about`; `javascript:` and
  other schemes are rejected.
* The connector drives a real browser with the runtime user's privileges and
  profile-independent context; treat returned page content as untrusted data.
* No MCP/A2A configuration or dependency exists in this repository.

## Documentation

* `docs/research.md` - primary sources and findings
* `docs/spec.md` - specification (to-spec template)
* `docs/tickets/` - vertical-slice tickets
* `docs/acceptance/README.md` - G4 evidence status and commands

## License

Apache-2.0. See `LICENSE`.
