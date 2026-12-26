"""ACPs-native connector: PilotDeck browser automation with Playwright.

A direct ACPs-native rewrite of the PilotDeck ``browser-use`` plugin, which
used to launch the Playwright automation server over the old tool protocol.
This connector uses the **Playwright Python library** directly
(``playwright.sync_api``): one browser session per connector object, with a
small set of page-level capabilities.  There is no protocol server, SDK, port
or external process of its own; the shared runtime imports this module
in-process and calls ``CONNECTOR.invoke``.

Sessions and threads: the runtime serves requests from different threads, and
Playwright's synchronous objects are bound to the thread that created them.
The connector therefore owns one dedicated worker thread that keeps the
Playwright, browser and page objects; callers submit commands to it over a
queue and wait for the result.  Invocations are serialised by a lock.

Environment (read on each launch, never accepted as payload fields):

* ``BROWSER_USE_HEADLESS`` - ``1``/true (default) for headless, ``0``/false for
  a visible browser.
* ``PILOTDECK_CHROME_BIN`` - optional path to a Chrome/Chromium executable;
  when set it is passed as Playwright's ``executable_path``.
* ``BROWSER_USE_CHANNEL`` - optional Playwright channel (e.g. ``chrome``) used
  when ``PILOTDECK_CHROME_BIN`` is not set.

Missing Playwright, an unusable browser executable or a failed launch raise a
``CAPABILITY_UNAVAILABLE`` error.  Action failures (for example a selector
timeout on a live page) come back as ``{"ok": false, "error": ...}``.
"""

from __future__ import annotations

import base64
import copy
import json
import os
import queue
import threading
import urllib.parse
from typing import Any

CONNECTOR_ID = "pilotdeck.browser-use"
VERSION = "0.1.0"

NAVIGATE_CAPABILITY = "pilotdeck.browser-use.navigate"
SNAPSHOT_CAPABILITY = "pilotdeck.browser-use.snapshot"
CLICK_CAPABILITY = "pilotdeck.browser-use.click"
TYPE_CAPABILITY = "pilotdeck.browser-use.type"
SCREENSHOT_CAPABILITY = "pilotdeck.browser-use.screenshot"
CLOSE_CAPABILITY = "pilotdeck.browser-use.close"

_PURPOSES = ["tool-invocation", "web-automation"]
_ALLOWED_SCHEMES = frozenset({"http", "https", "file", "about"})

CAPABILITIES: list[dict[str, Any]] = [
    {
        "id": NAVIGATE_CAPABILITY,
        "title": "浏览器导航",
        "description": (
            "用 Playwright 驱动本地浏览器打开 URL（http/https/file/about），返回最终 URL 与页面标题。"
            "浏览器会话在同一个 connector 对象内跨调用保持。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 8192,
                    "description": "要导航到的 URL；仅允许 http、https、file、about 协议",
                },
                "timeout_ms": {
                    "type": "integer",
                    "minimum": 100,
                    "maximum": 120000,
                    "default": 30000,
                    "description": "导航超时（毫秒）",
                },
            },
            "required": ["url"],
            "additionalProperties": False,
        },
        "allowed_purposes": list(_PURPOSES),
        "max_data_class": "internal",
        "allow_raw_sensitive": False,
        "retention_days": 30,
    },
    {
        "id": SNAPSHOT_CAPABILITY,
        "title": "页面无障碍快照",
        "description": (
            "读取当前页面的 ARIA 快照（aria_snapshot；旧版 Playwright 回退到无障碍树 JSON），"
            "返回文本、格式与是否截断。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "max_chars": {
                    "type": "integer",
                    "minimum": 100,
                    "maximum": 500000,
                    "default": 40000,
                    "description": "快照文本的最大字符数",
                }
            },
            "additionalProperties": False,
        },
        "allowed_purposes": list(_PURPOSES),
        "max_data_class": "sensitive_personal",
        "allow_raw_sensitive": False,
        "retention_days": 30,
    },
    {
        "id": CLICK_CAPABILITY,
        "title": "点击页面元素",
        "description": (
            "在当前页面按 CSS 选择器点击第一个匹配元素（Playwright locator.first.click），"
            "返回点击后的 URL 与标题。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "selector": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 1000,
                    "description": "Playwright/CSS 选择器",
                },
                "timeout_ms": {
                    "type": "integer",
                    "minimum": 100,
                    "maximum": 120000,
                    "default": 10000,
                    "description": "等待元素与点击的超时（毫秒）",
                },
            },
            "required": ["selector"],
            "additionalProperties": False,
        },
        "allowed_purposes": list(_PURPOSES),
        "max_data_class": "internal",
        "allow_raw_sensitive": False,
        "retention_days": 30,
    },
    {
        "id": TYPE_CAPABILITY,
        "title": "向页面输入文本",
        "description": (
            "在当前页面按 CSS 选择器定位第一个匹配元素，用 Playwright fill 写入文本（会替换原有值）；"
            "submit=true 时再按 Enter。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "selector": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 1000,
                    "description": "Playwright/CSS 选择器",
                },
                "text": {
                    "type": "string",
                    "maxLength": 10000,
                    "description": "要写入的文本",
                },
                "submit": {
                    "type": "boolean",
                    "default": False,
                    "description": "写入后是否按 Enter",
                },
                "timeout_ms": {
                    "type": "integer",
                    "minimum": 100,
                    "maximum": 120000,
                    "default": 10000,
                    "description": "等待元素与输入的超时（毫秒）",
                },
            },
            "required": ["selector", "text"],
            "additionalProperties": False,
        },
        "allowed_purposes": list(_PURPOSES),
        "max_data_class": "sensitive_personal",
        "allow_raw_sensitive": False,
        "retention_days": 30,
    },
    {
        "id": SCREENSHOT_CAPABILITY,
        "title": "页面截图",
        "description": "对当前页面截取 PNG（可整页），返回 base64 图像、字节数与当前 URL/标题。",
        "input_schema": {
            "type": "object",
            "properties": {
                "full_page": {
                    "type": "boolean",
                    "default": False,
                    "description": "是否截取整页（默认只截视口）",
                }
            },
            "additionalProperties": False,
        },
        "allowed_purposes": list(_PURPOSES),
        "max_data_class": "sensitive_personal",
        "allow_raw_sensitive": False,
        "retention_days": 7,
    },
    {
        "id": CLOSE_CAPABILITY,
        "title": "关闭浏览器会话",
        "description": (
            "关闭当前 Playwright 浏览器会话并释放资源；没有会话时也返回 ok。"
            "下一次导航/操作会重新启动浏览器。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "allowed_purposes": list(_PURPOSES),
        "max_data_class": "internal",
        "allow_raw_sensitive": False,
        "retention_days": 30,
    },
]

_CAPABILITY_IDS = frozenset(item["id"] for item in CAPABILITIES)


class ConnectorError(RuntimeError):
    """A browser operation could not complete; the runtime records it and fails closed."""


class ConnectorInputError(ConnectorError, ValueError):
    """The payload or capability id violates the declared contract."""


class ConnectorUnavailableError(ConnectorError):
    """Playwright, a browser executable, or the browser session is unavailable."""

    code = "CAPABILITY_UNAVAILABLE"

    def __init__(self, message: str) -> None:
        super().__init__(f"CAPABILITY_UNAVAILABLE: {message}")


class _Unavailable(RuntimeError):
    """Internal: the browser environment/session is unavailable (worker thread)."""


def _first_line(exc: BaseException) -> str:
    lines = str(exc).strip().splitlines()
    return lines[0][:500] if lines else type(exc).__name__


def _headless() -> bool:
    value = os.environ.get("BROWSER_USE_HEADLESS", "1").strip().lower()
    return value not in {"0", "false", "no", "off"}


# ---------------------------------------------------------------------------
# Payload validation (main thread, before touching the browser)
# ---------------------------------------------------------------------------


def _reject_unknown(payload: dict[str, Any], allowed: set[str]) -> None:
    unknown = sorted(set(payload) - allowed)
    if unknown:
        raise ConnectorInputError(f"unknown field(s): {', '.join(unknown)}")


def _timeout_ms(payload: dict[str, Any], default: int) -> int:
    value = payload.get("timeout_ms", default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConnectorInputError("timeout_ms must be an integer")
    if not 100 <= value <= 120_000:
        raise ConnectorInputError("timeout_ms must be between 100 and 120000")
    return value


def _bounded_int(payload: dict[str, Any], name: str, default: int, low: int, high: int) -> int:
    value = payload.get(name, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConnectorInputError(f"{name} must be an integer")
    if not low <= value <= high:
        raise ConnectorInputError(f"{name} must be between {low} and {high}")
    return value


def _selector(payload: dict[str, Any]) -> str:
    selector = payload.get("selector")
    if not isinstance(selector, str) or not selector.strip():
        raise ConnectorInputError("selector must be a non-empty string")
    if len(selector) > 1000:
        raise ConnectorInputError("selector exceeds 1000 characters")
    return selector


def _validate_payload(capability_id: str, payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ConnectorInputError("payload must be a JSON object")
    if capability_id == NAVIGATE_CAPABILITY:
        _reject_unknown(payload, {"url", "timeout_ms"})
        url = payload.get("url")
        if not isinstance(url, str) or not url.strip():
            raise ConnectorInputError("url must be a non-empty string")
        url = url.strip()
        if len(url) > 8192:
            raise ConnectorInputError("url exceeds 8192 characters")
        scheme = urllib.parse.urlsplit(url).scheme.lower()
        if scheme not in _ALLOWED_SCHEMES:
            raise ConnectorInputError("url scheme must be one of http, https, file, about")
        return {"url": url, "timeout_ms": _timeout_ms(payload, 30_000)}
    if capability_id == SNAPSHOT_CAPABILITY:
        _reject_unknown(payload, {"max_chars"})
        return {"max_chars": _bounded_int(payload, "max_chars", 40_000, 100, 500_000)}
    if capability_id == CLICK_CAPABILITY:
        _reject_unknown(payload, {"selector", "timeout_ms"})
        return {"selector": _selector(payload), "timeout_ms": _timeout_ms(payload, 10_000)}
    if capability_id == TYPE_CAPABILITY:
        _reject_unknown(payload, {"selector", "text", "submit", "timeout_ms"})
        selector = _selector(payload)
        text = payload.get("text")
        if not isinstance(text, str):
            raise ConnectorInputError("text must be a string")
        if len(text) > 10_000:
            raise ConnectorInputError("text exceeds 10000 characters")
        submit = payload.get("submit", False)
        if not isinstance(submit, bool):
            raise ConnectorInputError("submit must be a boolean")
        return {
            "selector": selector,
            "text": text,
            "submit": submit,
            "timeout_ms": _timeout_ms(payload, 10_000),
        }
    if capability_id == SCREENSHOT_CAPABILITY:
        _reject_unknown(payload, {"full_page"})
        full_page = payload.get("full_page", False)
        if not isinstance(full_page, bool):
            raise ConnectorInputError("full_page must be a boolean")
        return {"full_page": full_page}
    if capability_id == CLOSE_CAPABILITY:
        _reject_unknown(payload, set())
        return {}
    raise ConnectorInputError(f"unknown capability: {capability_id!r}")


# ---------------------------------------------------------------------------
# Playwright worker (dedicated thread)
# ---------------------------------------------------------------------------


def _session_alive(page: Any, browser: Any) -> bool:
    try:
        return bool(
            browser is not None
            and browser.is_connected()
            and page is not None
            and not page.is_closed()
        )
    except Exception:  # noqa: BLE001 - a driver error means the session is gone
        return False


def _launch_session() -> tuple[Any, Any, Any]:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # noqa: BLE001 - ImportError or a broken install
        raise _Unavailable(
            "Playwright for Python could not be imported "
            f"({type(exc).__name__}); install the optional 'browser' extra "
            "(pip install 'acps-connector-browser-use[browser]')"
        ) from exc

    try:
        playwright = sync_playwright().start()
    except Exception as exc:  # noqa: BLE001
        raise _Unavailable(
            f"Playwright could not start ({type(exc).__name__}: {_first_line(exc)})"
        ) from exc

    options: dict[str, Any] = {"headless": _headless()}
    chrome_bin = os.environ.get("PILOTDECK_CHROME_BIN", "").strip()
    if chrome_bin:
        if not os.path.isfile(chrome_bin):
            try:
                playwright.stop()
            except Exception:  # noqa: BLE001
                pass
            raise _Unavailable(f"PILOTDECK_CHROME_BIN does not point to a file: {chrome_bin}")
        options["executable_path"] = chrome_bin
    else:
        channel = os.environ.get("BROWSER_USE_CHANNEL", "").strip()
        if channel:
            options["channel"] = channel

    try:
        browser = playwright.chromium.launch(**options)
        page = browser.new_page()
    except Exception as exc:  # noqa: BLE001
        try:
            playwright.stop()
        except Exception:  # noqa: BLE001
            pass
        raise _Unavailable(
            f"chromium could not be launched ({type(exc).__name__}: {_first_line(exc)})"
        ) from exc
    return playwright, browser, page


def _safe_title(page: Any) -> str:
    try:
        return str(page.title())
    except Exception:  # noqa: BLE001 - title is informational only
        return ""


def _snapshot_text(page: Any) -> tuple[str, str]:
    locator = page.locator("body")
    aria_snapshot = getattr(locator, "aria_snapshot", None)
    if callable(aria_snapshot):
        return str(aria_snapshot()), "aria-yaml"
    tree = page.accessibility.snapshot()
    return json.dumps(tree, ensure_ascii=False), "accessibility-json"


def _perform(command: str, args: dict[str, Any], page: Any) -> dict[str, Any]:
    if command == "navigate":
        page.goto(args["url"], wait_until="load", timeout=args["timeout_ms"])
        return {"ok": True, "url": page.url, "title": _safe_title(page)}
    if command == "snapshot":
        text, fmt = _snapshot_text(page)
        limit = args["max_chars"]
        return {
            "ok": True,
            "url": page.url,
            "title": _safe_title(page),
            "format": fmt,
            "snapshot": text[:limit],
            "truncated": len(text) > limit,
        }
    if command == "click":
        page.locator(args["selector"]).first.click(timeout=args["timeout_ms"])
        return {"ok": True, "url": page.url, "title": _safe_title(page)}
    if command == "type":
        locator = page.locator(args["selector"]).first
        locator.fill(args["text"], timeout=args["timeout_ms"])
        if args["submit"]:
            locator.press("Enter", timeout=args["timeout_ms"])
        return {"ok": True, "url": page.url, "title": _safe_title(page)}
    if command == "screenshot":
        data = page.screenshot(full_page=args["full_page"], type="png")
        return {
            "ok": True,
            "url": page.url,
            "title": _safe_title(page),
            "mime_type": "image/png",
            "full_page": args["full_page"],
            "bytes": len(data),
            "image_base64": base64.b64encode(data).decode("ascii"),
        }
    raise _Unavailable(f"unknown browser command: {command!r}")


class _Worker(threading.Thread):
    """Owns the synchronous Playwright objects on one dedicated thread."""

    def __init__(self) -> None:
        super().__init__(name="acps-browser-use", daemon=True)
        self._requests: "queue.Queue[tuple[str, dict[str, Any], threading.Event, dict[str, Any]]]" = (
            queue.Queue()
        )
        self.start()

    def submit(self, command: str, args: dict[str, Any], wait_seconds: float) -> dict[str, Any]:
        event = threading.Event()
        box: dict[str, Any] = {}
        self._requests.put((command, args, event, box))
        if not event.wait(wait_seconds):
            raise ConnectorUnavailableError(
                f"browser command {command!r} timed out after {wait_seconds:.0f}s"
            )
        outcome = box.get("outcome")
        if outcome == "ok":
            return box["result"]
        if outcome == "tool-error":
            return {"ok": False, "error": box.get("message", "browser action failed")}
        raise ConnectorUnavailableError(box.get("message", "browser session is unavailable"))

    @staticmethod
    def _dispose(playwright: Any, browser: Any, page: Any) -> None:
        for obj, method in ((page, "close"), (browser, "close")):
            try:
                if obj is not None:
                    getattr(obj, method)()
            except Exception:  # noqa: BLE001 - best-effort cleanup
                pass
        try:
            if playwright is not None:
                playwright.stop()
        except Exception:  # noqa: BLE001
            pass

    def run(self) -> None:  # noqa: C901 - one small command loop
        playwright = browser = page = None
        while True:
            command, args, event, box = self._requests.get()
            try:
                if command == "close":
                    was_open = browser is not None
                    self._dispose(playwright, browser, page)
                    playwright = browser = page = None
                    box["outcome"] = "ok"
                    box["result"] = {
                        "ok": True,
                        "closed": True,
                        "session_was_open": was_open,
                    }
                    return
                if not _session_alive(page, browser):
                    self._dispose(playwright, browser, page)
                    playwright = browser = page = None
                    playwright, browser, page = _launch_session()
                try:
                    box["result"] = _perform(command, args, page)
                    box["outcome"] = "ok"
                except _Unavailable:
                    raise
                except Exception as exc:  # noqa: BLE001 - action failed on a live page
                    message = f"{type(exc).__name__}: {_first_line(exc)}"
                    if _session_alive(page, browser):
                        box["outcome"] = "tool-error"
                        box["message"] = message
                    else:
                        raise _Unavailable(
                            f"browser session ended during {command!r}: {message}"
                        ) from exc
            except _Unavailable as exc:
                box["outcome"] = "unavailable"
                box["message"] = str(exc)
                self._dispose(playwright, browser, page)
                return
            except Exception as exc:  # noqa: BLE001 - never leave a submit() waiting
                box["outcome"] = "unavailable"
                box["message"] = (
                    f"browser worker error ({type(exc).__name__}: {_first_line(exc)})"
                )
                self._dispose(playwright, browser, page)
                return
            finally:
                event.set()


class Connector:
    """The ACPs connector object referenced by the manifest entrypoint."""

    connector_id = CONNECTOR_ID
    version = VERSION

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._worker: _Worker | None = None

    def capabilities(self) -> list[dict[str, Any]]:
        """Return a defensive copy of the declared capabilities."""
        return copy.deepcopy(CAPABILITIES)

    def invoke(self, capability_id: str, payload: dict) -> dict[str, Any]:
        """Run one browser operation through the persistent Playwright session."""
        if capability_id not in _CAPABILITY_IDS:
            raise ConnectorInputError(f"unknown capability: {capability_id!r}")
        args = _validate_payload(capability_id, payload)
        with self._lock:
            if capability_id == CLOSE_CAPABILITY:
                worker = self._worker
                self._worker = None
                if worker is None:
                    return {"ok": True, "closed": True, "session_was_open": False}
                return worker.submit("close", {}, 30.0)
            if self._worker is None:
                self._worker = _Worker()
            worker = self._worker
            command = capability_id[len(CONNECTOR_ID) + 1 :]
            wait_seconds = 30.0 + args.get("timeout_ms", 30_000) / 1000.0
            try:
                return worker.submit(command, args, wait_seconds)
            except ConnectorUnavailableError:
                self._worker = None
                raise


CONNECTOR = Connector()
