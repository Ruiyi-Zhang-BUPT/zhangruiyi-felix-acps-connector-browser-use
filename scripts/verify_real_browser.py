"""Real-browser smoke verification for the ACPs-native browser-use connector.

This is NOT part of the pytest suite (which uses a fake Playwright module).
It requires:

* the optional dependency: ``pip install 'acps-connector-browser-use[browser]'``;
* a Chromium-based browser: set ``PILOTDECK_CHROME_BIN`` to its executable, or
  install Playwright's Chromium (``playwright install chromium``);
* a local HTML fixture (in a temp directory) served on 127.0.0.1.

Run from the repository root::

    python scripts/verify_real_browser.py

It exercises navigate -> snapshot -> type -> click -> snapshot -> screenshot ->
close through ``CONNECTOR.invoke`` and prints a JSON summary.  Exit code 0
means every step returned ok=true in a real browser.
"""

from __future__ import annotations

import base64
import functools
import json
import os
import sys
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from acps_connector_browser_use import Connector  # noqa: E402

FIXTURE_HTML = """<!doctype html>
<html>
<head><meta charset="utf-8"><title>ACPS Browser Fixture</title></head>
<body>
  <h1>ACPS Browser Connector Fixture</h1>
  <label for="name">Name</label>
  <input id="name" />
  <button id="go" onclick="document.getElementById('out').textContent =
      'clicked:' + document.getElementById('name').value">Go</button>
  <div id="out">idle</div>
</body>
</html>
"""


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002 - stdlib signature
        pass


def main() -> int:
    if not os.environ.get("PILOTDECK_CHROME_BIN"):
        for candidate in (
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ):
            if Path(candidate).is_file():
                os.environ["PILOTDECK_CHROME_BIN"] = candidate
                break
    os.environ.setdefault("BROWSER_USE_HEADLESS", "1")

    with tempfile.TemporaryDirectory(prefix="acps-browser-fixture-") as directory:
        root = Path(directory)
        (root / "index.html").write_text(FIXTURE_HTML, encoding="utf-8")
        handler = functools.partial(_QuietHandler, directory=str(root))
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_address[1]}/index.html"
        connector = Connector()
        summary: dict = {"url": url, "steps": {}}
        try:
            result = connector.invoke("pilotdeck.browser-use.navigate", {"url": url})
            summary["steps"]["navigate"] = {"ok": result.get("ok"), "title": result.get("title"), "url": result.get("url")}
            assert result.get("ok") is True
            assert result.get("title") == "ACPS Browser Fixture"

            snapshot = connector.invoke("pilotdeck.browser-use.snapshot", {})
            summary["steps"]["snapshot_initial"] = {
                "ok": snapshot.get("ok"),
                "format": snapshot.get("format"),
                "has_button": "button" in snapshot.get("snapshot", ""),
                "chars": len(snapshot.get("snapshot", "")),
            }
            assert snapshot.get("ok") is True
            assert "button" in snapshot.get("snapshot", "")

            typed = connector.invoke(
                "pilotdeck.browser-use.type", {"selector": "#name", "text": "Ada"}
            )
            summary["steps"]["type"] = {"ok": typed.get("ok")}
            assert typed.get("ok") is True

            clicked = connector.invoke("pilotdeck.browser-use.click", {"selector": "#go"})
            summary["steps"]["click"] = {"ok": clicked.get("ok")}
            assert clicked.get("ok") is True

            after = connector.invoke("pilotdeck.browser-use.snapshot", {})
            summary["steps"]["snapshot_after"] = {
                "ok": after.get("ok"),
                "shows_result": "clicked:Ada" in after.get("snapshot", ""),
            }
            assert after.get("ok") is True
            assert "clicked:Ada" in after.get("snapshot", "")

            shot = connector.invoke("pilotdeck.browser-use.screenshot", {"full_page": False})
            png = base64.b64decode(shot.get("image_base64", ""))
            summary["steps"]["screenshot"] = {
                "ok": shot.get("ok"),
                "mime_type": shot.get("mime_type"),
                "bytes": len(png),
                "png_signature": png.startswith(b"\x89PNG\r\n\x1a\n"),
            }
            assert shot.get("ok") is True
            assert png.startswith(b"\x89PNG\r\n\x1a\n")

            summary["steps"]["close"] = connector.invoke("pilotdeck.browser-use.close", {})
            summary["ok"] = True
        except Exception as exc:  # noqa: BLE001 - report and exit non-zero
            summary["ok"] = False
            summary["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            try:
                connector.invoke("pilotdeck.browser-use.close", {})
            except Exception:  # noqa: BLE001
                pass
            server.shutdown()
            server.server_close()
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if summary.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
