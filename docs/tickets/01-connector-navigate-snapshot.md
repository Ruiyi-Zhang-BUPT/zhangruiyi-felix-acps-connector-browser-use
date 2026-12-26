# 01: Loadable connector with a stateful navigate + snapshot path

**What to build:** a `pilotdeck.browser-use` connector that the shared runtime
loads from its manifest and that drives a real Playwright browser session:
`navigate` opens a URL and `snapshot` returns the page's ARIA snapshot.
Missing Playwright or a failed launch fails closed with `CAPABILITY_UNAVAILABLE`.

**Blocked by:** None (can start immediately)

**Status:** done (implemented, tested with fake Playwright)

- [x] `acps-connector.json` is valid `acps-r-connector/v0.2` and loads through `load_manifests` with matching `capabilities()`.
- [x] A dedicated worker thread owns the sync Playwright objects; a lock serialises invocations.
- [x] `navigate` validates http/https/file/about URLs and returns `{ok, url, title}`.
- [x] `snapshot` returns aria-yaml text, truncation flag and `max_chars` bound.
- [x] Missing Playwright, a missing chrome bin path, or a launch failure raise `ConnectorUnavailableError`.
- [x] Launch options come from `BROWSER_USE_HEADLESS`, `PILOTDECK_CHROME_BIN`, `BROWSER_USE_CHANNEL`.
