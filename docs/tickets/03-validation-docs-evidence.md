# 03: Strict payload validation, packaging and acceptance evidence

**What to build:** reject malformed payloads and unknown capability ids before
touching the browser; ship packaging, CI, CodeQL, docs and an honest G4
acceptance record (including an actual real-browser attempt if the environment
allows it).

**Blocked by:** 02 (click, type, screenshot and session lifecycle)

**Status:** done (implemented, tested)

- [x] 21 invalid payload cases raise `ConnectorInputError`; unknown capability and non-object payload are rejected.
- [x] `playwright` is an optional `browser` extra, imported lazily; `pip install -e ".[test]"` works without it.
- [x] CI matrix for Python 3.12/3.13, CodeQL, Dependabot, README, CHANGELOG, Apache-2.0 LICENSE.
- [x] `docs/acceptance/README.md` records fixture-only vs real-browser evidence explicitly.
- [x] TDD red/green logs are in `docs/evidence/`.
