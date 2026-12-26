# 02: Click, type, screenshot and session lifecycle

**What to build:** the interacting capabilities on the same persistent page:
`click` on the first match of a selector, `type` via fill plus optional Enter,
`screenshot` returning PNG base64, and `close` releasing the browser (with
relaunch on the next action). A failed action keeps the session alive.

**Blocked by:** 01 (loadable connector with a stateful navigate + snapshot path)

**Status:** done (implemented, tested with fake Playwright)

- [x] `click` calls locator.first.click with the payload timeout and returns url/title.
- [x] `type` calls locator.first.fill and optionally press("Enter").
- [x] `screenshot` returns `image_base64`, `mime_type`, `bytes`, `full_page`.
- [x] A selector timeout on a live page returns `{"ok": false, "error": ...}` and a following snapshot still works.
- [x] `close` returns `session_was_open`, stops Playwright exactly once, and the next navigate relaunches (two launches total).
- [x] `close` without a session does not launch a browser.
