# Research: PilotDeck browser-use to an ACPs-native Playwright connector

Date: 2026-12-26.

## Primary sources consulted

1. **G1 connector contract** (local, authoritative):
   `zhangruiyi-felix-acps-program/docs/refactor-scope/submissions/G1/external-connector-contract.md`,
   `.../G1/acps-native-architecture.md` §10, and `.../connector-projects.md`.
   Fixed connector id `pilotdeck.browser-use`, capability id prefix, strict
   manifest (extra fields fail the loader), fail-closed error handling.
2. **G1 R-04 addendum** and `connector-projects.md`: browser-use is one of the
   four PilotDeck MCP-only capabilities that must be rewritten natively.
3. **PilotDeck original plugin**:
   `repos/PilotDeck/src/extension/plugins/builtin/browser-use/plugin.json`
   describes the plugin as "Browser automation powered by @playwright/mcp
   (Microsoft)" and configures a per-session command with
   `--browser chromium --allow-unrestricted-file-access`. The plugin also has
   an installer script (`scripts/install-browser.mjs`) and a skill
   (`skills/browser-use-install/SKILL.md`). This is the old tool-protocol wiring
   that the ACPs rewrite replaces; the replacement does not reuse that server.
4. **Playwright Python documentation**:
   <https://playwright.dev/python/docs/intro> (installation and sync API),
   <https://playwright.dev/python/docs/library> (library usage),
   <https://playwright.dev/python/docs/api/class-page> (`Page.goto`,
   `Page.locator`, `Page.screenshot`, `Page.title`, `Page.url`),
   <https://playwright.dev/python/docs/api/class-locator> (`first`, `click`,
   `fill`, `press`, `aria_snapshot`).
5. **Local environment probe** (2026-12-26):
   * `acps-refactored/.venv/bin/python -c "import playwright"` fails
     (`ModuleNotFoundError`): the shared runtime venv has no Playwright.
   * `repos/PilotDeck/node_modules/.pnpm/playwright@1.60.0/...` exists (Node
     build, pulled in by the former plugin); `@playwright/mcp` is present too.
   * `/Applications/Google Chrome.app` exists; the Playwright browser cache
     `~/Library/Caches/ms-playwright` has no Chromium build (only `b` and
     `mcp-chrome-*` folders).
   * A scratch Python 3.12 venv was created to try a real Playwright run; see
     `docs/acceptance/README.md` for the outcome.

## Findings

* The original semantics are a stateful browser session: navigate, inspect the
  page, click/type, screenshot. ACPs needs the same five operations plus a
  close operation to release the browser; capability ids must be
  `pilotdeck.browser-use.<name>` (the connector id already contains a hyphen,
  which is valid in the manifest and in JSON Schema titles).
* The natural native seam is `playwright.sync_api`: `sync_playwright().start()`,
  `chromium.launch(...)`, `browser.new_page()`. The connector uses no
  Playwright server, no CLI wrapper and no old tool protocol.
* Runtime requests arrive on `ThreadingHTTPServer` worker threads. Synchronous
  Playwright objects are thread-affine, so a persistent session cannot simply
  live on `CONNECTOR` and be called from arbitrary request threads. The design
  puts Playwright + browser + page on one dedicated worker thread and uses a
  queue + `threading.Event` per command. A lock in `Connector.invoke` keeps the
  command order deterministic.
* The screenshot and page snapshot can be large; screenshot returns base64 PNG
  (consistent with the Blender connector), snapshot is truncated by
  `max_chars` and reports `truncated`.
* `PILOTDECK_CHROME_BIN` lets a deployment use an installed Chrome without
  downloading Playwright's own Chromium. `BROWSER_USE_HEADLESS` controls
  visibility. Both are read at launch, not from payloads.
* Without the Python Playwright package, the connector must not fabricate a
  browser: it raises `CAPABILITY_UNAVAILABLE`.
