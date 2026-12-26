# Acceptance and G4 evidence status - pilotdeck.browser-use

Date: 2026-12-26. This file separates fixture/contract tests from the real
Playwright + browser run.

## Pin

- connector_id: `pilotdeck.browser-use`, version `0.1.0`
- manifest: `acps-connector.json`
- capabilities: `pilotdeck.browser-use.navigate`, `.snapshot`, `.click`,
  `.type`, `.screenshot`, `.close`
- manifest sha256: `6222d732de21710c7041335f0e2958f8c60ffed72ca9e5bd1a8f2bbfc842dec2`
- git commit: recorded in the hand-off message and `git log -1`.

## Verified locally - fixture / contract tests

```sh
PYTHONPATH=src:<zhangruiyi-felix-acps-program>/acps-refactored/src \
  <acps-refactored>/.venv/bin/python -m pytest -o addopts= -q
```

Result: `37 passed` (36 connector tests + 1 shared-loader contract test).
Evidence: `docs/evidence/red.txt`, `docs/evidence/green.txt`.

The connector tests install a fake `playwright.sync_api` module at the library
boundary and cover: loader acceptance; manifest equality; full round trip
(navigate -> snapshot -> click -> type -> screenshot -> close); session
persistence; relaunch after close; close without session; snapshot truncation;
tool failure keeps the session alive; default headless launch; `BROWSER_USE_HEADLESS`
/ `PILOTDECK_CHROME_BIN` / `BROWSER_USE_CHANNEL`; missing Playwright, failed
launch, missing Chrome bin -> `CAPABILITY_UNAVAILABLE`; 21 invalid payload cases;
unknown capability.

## Real Playwright + browser run: PASSED (local fixture page)

The shared runtime venv (`acps-refactored/.venv`) does **not** have Playwright
installed. For this verification an isolated Python 3.12 venv was created at
`/tmp/acps-browser-verify-venv2` with `playwright==1.66.1` (and `greenlet`), and
the host's `/Applications/Google Chrome.app` (159.0.8154.113) was used via
`PILOTDECK_CHROME_BIN`; `BROWSER_USE_HEADLESS=1`.

```sh
cd zhangruiyi-felix-acps-connector-browser-use
/tmp/acps-browser-verify-venv2/bin/python scripts/verify_real_browser.py
```

Result (`docs/acceptance/real-browser-run.txt`, exit 0, `"ok": true`):

| step | result |
|---|---|
| navigate local HTTP fixture | ok, title "ACPS Browser Fixture" |
| snapshot | ok, `format: aria-yaml`, contains the button (109 chars) |
| type `#name` = "Ada" | ok |
| click `#go` | ok |
| snapshot after click | ok, contains `clicked:Ada` |
| screenshot | ok, PNG signature, 16206 bytes |
| close | ok, `session_was_open: true` |

This is a **real** Playwright driver + real headless Chrome run through
`CONNECTOR.invoke`, using a loopback HTTP fixture page. It did not access an
external website. G4 status: **real local browser call verified**; external
website automation not exercised.

## Dependency status on this host (2026-12-26)

- `acps-refactored/.venv/bin/python -c "import playwright"` -> ModuleNotFoundError:
  the runtime venv has no Playwright, so invocations there raise
  `CAPABILITY_UNAVAILABLE` until the `browser` extra is installed.
- Scratch venv `/tmp/acps-browser-verify-venv2`: `playwright 1.66.1` installed
  (the default index download stalled; a PyPI mirror was used for verification
  only, not a repo dependency).
- `/Applications/Google Chrome.app` exists; the Playwright Chromium cache has
  no Chromium build, so `PILOTDECK_CHROME_BIN` (or `BROWSER_USE_CHANNEL=chrome`)
  is the practical path here.
- PilotDeck's own `node_modules` contains a Node Playwright 1.60.0 build from
  the former plugin; the connector does not use it.

To reproduce on another machine: install the extra
(`pip install -e ".[browser]"`), provide Chrome via `PILOTDECK_CHROME_BIN` or
run `playwright install chromium`, then run the script above.
