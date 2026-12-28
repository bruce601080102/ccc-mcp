"""One isolated, bounded walkthrough, driven by newline-delimited JSON on stdin."""

import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit
from urllib.request import url2pathname

from ..core import experience_store
from ..core.workspace import allowed_path
from ..infra.config import cli_language
from ..infra.errors import BridgeError
from .screenshots import find_chrome, local_url

MAX_ACTIONS, MAX_SHOTS = 50, 20
ROUND_SECONDS = 600
CHECKS = Path(__file__).with_name("walk_checks.js").read_text(encoding="utf-8")
# Intercept this origin in memory. No file:// navigation or listening file server.
FILES = "http://127.0.0.1:49151/"
KEYS = frozenset({"Enter", "Space", "Escape", "Tab", "Shift+Tab", "Backspace",
                  "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"})
ERRORS = {
    "timeout": (
        "體驗檢查沒有做完。這一輪超過時間上限，已停止操作，先前的步驟和截圖已保留。",
        "The walkthrough did not finish before the time limit. It stopped with earlier steps and screenshots preserved."),
    "key": (
        "只支援 Enter、Space、Escape、Tab、Shift+Tab、方向鍵和 Backspace。",
        "Use Enter, Space, Escape, Tab, Shift+Tab, an arrow key or Backspace."),
    "point": (
        "請用視窗內的整數座標，左上角是 (0, 0)。先用 shot 查看畫面。",
        "Use whole numbers inside the window, starting at (0, 0). Check a screenshot first."),
    "missing": (
        "找不到這個名稱。用 read 查看畫面上的完整名稱。",
        "Name not found. Use read to check the full name on the page."),
    "ambiguous": (
        "找到多個相符項目，請參考候選清單，改用更精確的名稱。",
        "Several controls match. Check the candidates and use a more specific name."),
    "blocked": (
        "找到了，但目前無法操作。請確認是否停用，或有其他視窗擋住。",
        "Found the control, but it may be disabled or covered by another window."),
    "install": (
        "請先執行 pip install \"memowagon[walk]\"，裝好瀏覽器操作工具。",
        "Install the browser helper with pip install 'memowagon[walk]' first."),
    "chrome": (
        "請確認已安裝 Chrome 或 Edge，再試一次。",
        "Install Chrome or Edge and try again."),
    "target": (
        "請開啟這台電腦上的網頁，或專案內的 HTML 檔案。",
        "Open a local web address or an HTML file inside this project."),
    "action": (
        "請使用 open、click、click_at、press、fill、select、scroll、width、theme、read 或 shot，並填入需要的資料。",
        "Use open, click, click_at, press, fill, select, scroll, width, theme, read or shot with the required values."),
    "control": (
        "請確認畫面上的名稱相符、按鈕或欄位可以使用，再試一次。",
        "Check the visible label and whether the control is enabled, then try again."),
    "load": (
        "請確認本機網頁已啟動，並檢查網址後再試一次。",
        "Check that the page is running on this computer and try opening it again."),
    "read": (
        "畫面已打開，但這次沒讀到內容，請用 read 再讀一次。",
        "The page opened, but its contents could not be read. Use read to try again."),
    "save": (
        "截圖沒有存好，請檢查這台電腦的可用空間。",
        "Could not save the screenshot. Check the available disk space."),
    "budget": (
        "這一輪已達上限，請標記沒走完的步驟。",
        "This walkthrough has reached its limit. Report the steps you could not finish."),
}


def hint(code):
    return ERRORS[code][int(cli_language() == "en")]


def address(root, value):
    if not isinstance(value, str) or not value or value.startswith(("//", "\\\\")):
        raise ValueError
    if value.lower().startswith(("http:", "https:")):
        if "\\" in value:
            raise ValueError
        return local_url(value)
    if value.lower().startswith("file:"):
        parsed = urlsplit(value)
        if parsed.netloc:
            raise ValueError
        value = url2pathname(parsed.path)
    path = Path(value)
    if path.is_absolute():
        path = path.relative_to(root)
    target = allowed_path(root, str(path))
    if target.suffix.lower() not in {".htm", ".html"} or not target.is_file():
        raise ValueError
    return target


class _EncodingMeta(HTMLParser):
    declared = False

    def handle_starttag(self, tag, attrs):
        if tag == "meta":
            meta = dict(attrs)
            if meta.get("charset") or (
                (meta.get("http-equiv") or "").lower() == "content-type"
                and re.search(r"charset\s*=", meta.get("content") or "", re.I)
            ):
                self.declared = True


def _serve_file(route, path):
    # Chrome can otherwise guess Big5 for headerless UTF-8 in a zh-TW profile.
    mime = {".html": "text/html", ".htm": "text/html", ".css": "text/css",
            ".js": "text/javascript", ".mjs": "text/javascript"}.get(path.suffix.lower())
    if not mime:
        return route.fulfill(path=path)
    data = path.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return route.fulfill(body=data, content_type=mime)
    declared = text.startswith("\ufeff")
    if mime == "text/html":
        parser = _EncodingMeta()
        parser.feed(text[:4096])
        declared |= parser.declared
    elif mime == "text/css":
        declared |= text.lower().startswith('@charset "')
    return route.fulfill(body=data, content_type=mime if declared else mime + "; charset=utf-8")


def guard(route, root, origin=None):
    url = route.request.url
    try:
        local_url(url)
        if root is not None and url.startswith(FILES):
            path = allowed_path(root, unquote(urlsplit(url).path[1:]))
            if path.is_file() and (not route.request.is_navigation_request()
                                   or path.suffix.lower() in {".htm", ".html"}):
                return _serve_file(route, path)
        elif root is None and (not origin or urlsplit(url)[:2] == origin):
            return route.continue_()
    except (BridgeError, ValueError, OSError):
        pass
    route.abort()


class Walk:
    def __init__(self, browser, bridge, project, *, run_id=None, root=None):
        self.browser, self.bridge, self.project = browser, bridge, project
        self.root = root or Path(bridge.project(project)["root"])
        self.isolated = root is not None
        self.run_id = run_id or secrets.token_hex(16)
        self.actions = self.shots = self.offset = 0
        self.last_action = None
        self.page = None
        self.width = 1280

    def open(self, value):
        from playwright.sync_api import Error, TimeoutError

        target = address(self.root, value)
        files = isinstance(target, Path)
        if self.page:
            self.page.context.close()
            self.page = None
        context = self.browser.new_context(
            viewport={"width": self.width, "height": 900}, locale="zh-TW",
            service_workers="block", accept_downloads=False)
        origin = urlsplit(target)[:2] if self.isolated and not files else None
        context.route("**/*", lambda route: guard(route, self.root if files else None, origin))
        page = context.new_page()
        if self.isolated:
            from .page_activity import PageActivity

            self.activity = PageActivity(page)
        page.on("popup", lambda tab: tab.close())
        page.on("dialog", lambda dialog: dialog.dismiss())
        page.set_default_timeout(3000)
        if files:
            target = FILES + quote(target.relative_to(self.root).as_posix())
        try:
            # A just-launched localhost server may not yet be listening. Retry only the
            # navigation, never a click or the whole session, and never a permanent 4xx.
            for attempt in range(2):
                try:
                    response = page.goto(target, wait_until="domcontentloaded", timeout=15000)
                    if files or attempt or not response or response.status not in (502, 503, 504):
                        break
                except Error as exc:
                    transient = isinstance(exc, TimeoutError) or re.search(
                        r"ERR_(CONNECTION_REFUSED|CONNECTION_RESET|CONNECTION_CLOSED|EMPTY_RESPONSE)", str(exc))
                    if files or attempt or not transient:
                        raise
                page.wait_for_timeout(500)
            local_url(page.url)
            if not response or not response.ok:
                raise ValueError
            self.page = page
        finally:
            if not self.page:
                context.close()

    def control(self, label, fill, scope=None):
        page = scope if scope is not None else self.page
        roles = ("textbox", "combobox", "spinbutton", "radiogroup") if fill else (
            "button", "link", "radio", "checkbox")
        controls = page.get_by_role(roles[0], name=label, exact=True)
        for role in roles[1:]:
            controls = controls.or_(page.get_by_role(role, name=label, exact=True))
        options = [controls, page.get_by_label(label, exact=True), page.get_by_placeholder(label, exact=True)]
        if not fill:
            options.append(page.get_by_text(label, exact=True))
        elif label.strip():
            # A wrapping label may include a separate hint after its control. Match the
            # visible caption exactly, not an arbitrary substring of the instructions.
            caption = self.page.get_by_text(label, exact=True).filter(visible=True)
            wrapped = page.locator("label").filter(has=caption).locator("input,select,textarea")
            options.append(wrapped.and_(page.get_by_label(re.compile("^" + re.escape(label.strip())))))
        for locator in options:
            visible = locator.filter(visible=True)
            count = visible.count()
            if count > 1:
                candidates = visible.evaluate_all("""items => items.slice(0, 4).map(el => ({
                    name: (el.ariaLabel || el.innerText || el.placeholder || '').trim().slice(0, 80),
                    kind: el.localName, y: Math.round(el.getBoundingClientRect().top),
                    nearby: (el.closest('section,article,li,form')?.querySelector('h1,h2,h3,legend')
                             ?.innerText || '').slice(0, 60)
                }))""")
                return {"error": "ambiguous", "matches": count, "candidates": candidates}
            if count:
                return visible
        return {"error": "missing"}

    @staticmethod
    def click(control, *, select=False):
        from playwright.sync_api import TimeoutError

        # Use real pointer events. Never force a click through an overlay or set checked by script.
        field = control.evaluate_handle("""el => {
          const input = el.closest("label")?.control || el;
          return input.matches('input[type=radio],input[type=checkbox]') ? input : null;
        }""").as_element()
        if not field:
            if select:
                return False
            control.click()
            return True
        if field.is_disabled():
            return False
        if select and field.is_checked():
            return True
        labels = field.evaluate_handle("e => Array.from(e.labels)").get_properties()
        targets = [v.as_element() for v in labels.values()]
        tiny = field.evaluate("e => e.offsetWidth <= 1 || e.offsetHeight <= 1 || getComputedStyle(e).opacity === '0'")
        for target in ([*targets, field] if tiny else [field, *targets]):
            if target and target.is_visible():
                try:
                    # A hidden field's label is the primary target. Give it the
                    # normal action timeout for the browser's first stable paint.
                    target.click(timeout=None if tiny and target is not field else 900)
                    return not select or field.is_checked()
                except TimeoutError:
                    continue
        return False

    def perform(self, action):
        match action:
            case ["open", str(value)]:
                self.open(value)
            case ["width", int(width)] if 320 <= width <= 3000:
                self.width = width
                if self.page:
                    self.page.set_viewport_size({"width": width, "height": 900})
                else:
                    return {"width": width}
            case _ if self.page is None:
                return {"error": "target"}
            case ["press", key]:
                if not isinstance(key, str) or key not in KEYS:
                    return {"error": "key"}
                self.page.keyboard.press(key)
            case ["click_at", x, y]:
                viewport = self.page.viewport_size
                if (type(x) is not int or type(y) is not int
                        or not 0 <= x < viewport["width"] or not 0 <= y < viewport["height"]):
                    return {"error": "point", "viewport": viewport}
                self.page.mouse.click(x, y)
            case ["click", str(label)] | [("fill" | "select"), str(label), str()]:
                control = self.control(label, action[0] != "click")
                if isinstance(control, dict):
                    return control
                if action[0] == "click":
                    if not self.click(control):
                        return {"error": "blocked"}
                elif action[0] == "fill":
                    control.fill(action[2])
                elif control.get_attribute("role") == "radiogroup":
                    option = self.control(action[2], False, scope=control)
                    if isinstance(option, dict):
                        return option
                    if not self.click(option, select=True):
                        return {"error": "blocked"}
                else:
                    control.select_option(label=action[2])
            case ["theme", ("light" | "dark") as mode]:
                self.page.emulate_media(color_scheme=mode)
            case ["scroll", int(delta)]:
                self.page.mouse.move(self.width // 2, 450)
                self.page.mouse.wheel(0, delta)
            case ["read"]:
                pass
            case ["shot"]:
                receipt = experience_store.save(self.bridge.home, self.project, self.run_id,
                                                self.offset + self.shots, self.page.screenshot())
                return {**receipt, "checks": self.page.evaluate(CHECKS, getattr(self, "compare_styles", False))}
            case _:
                return {"error": "action"}
        return None

    def read_screen(self, action):
        from playwright.sync_api import TimeoutError

        # Allow a short paint interval. A later read can observe asynchronous work.
        if action != ["read"]:
            self.page.wait_for_timeout(350)
        # The first accessible-name pass can time out resolving labels even after
        # DOMContentLoaded. Re-read the same page once, never replay the action.
        for attempt in range(2):
            local_url(self.page.url)
            try:
                return {"screen": self.page.locator("body").aria_snapshot()[:16000]}
            except TimeoutError:
                if attempt:
                    raise

    def step(self, line, browser_error):
        if self.actions >= MAX_ACTIONS:
            return {"error": "budget"}
        self.actions += 1
        self.last_action = None
        try:
            action = json.loads(line)
        except ValueError:
            return {"error": "action"}
        if isinstance(action, list) and action and isinstance(action[0], str):
            self.last_action = action[0][:16]
        if action == ["shot"]:
            self.shots += 1
            if self.shots > MAX_SHOTS:
                return {"error": "budget"}
        try:
            result = self.perform(action)
        except (browser_error, BridgeError, ValueError, OSError):
            kind = action[0] if isinstance(action, list) and action else None
            if kind in ("click", "fill", "select"):
                return {"error": "blocked"}
            return {"error": "save" if kind == "shot" else "load" if kind == "open" else "control"}
        if result is not None:
            return result
        try:
            return self.read_screen(action)
        except (browser_error, BridgeError, ValueError, OSError):
            return {"error": "read"}


def launch_browser(engine, chrome, env=None):
    # Also deny nonlocal numeric IPs and redirects at the browser network layer.
    return engine.chromium.launch(
        executable_path=chrome, env=env, headless=True,
        chromium_sandbox=not bool(os.environ.get("CI")),
        args=["--proxy-server=http://127.0.0.1:0",
              "--proxy-bypass-list=<-loopback>;localhost;127.0.0.1;[::1]",
              "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"])


def run(bridge, project, source, output, *, env=None, run_id=None):
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        raise BridgeError(hint("install")) from None
    chrome = find_chrome()
    if not chrome:
        raise BridgeError(hint("chrome"))
    try:
        with sync_playwright() as engine:
            browser = launch_browser(engine, chrome, env)
            tour = Walk(browser, bridge, project, run_id=run_id)
            try:
                for line in source:
                    result = tour.step(line, Error)
                    if "error" in result:
                        result["hint"] = hint(result["error"])
                    result.update(step=tour.actions, action=tour.last_action,
                                  left=MAX_ACTIONS - tour.actions, shots_left=max(0, MAX_SHOTS - tour.shots))
                    print(json.dumps(result, ensure_ascii=False), file=output, flush=True)
                    if tour.actions >= MAX_ACTIONS:
                        break
            finally:
                browser.close()
                experience_store.finish(bridge.home, project, tour.run_id)
    except Error:
        raise BridgeError(hint("chrome")) from None


def _wait_for_round(process, seconds, cancelled=None):
    # A monotonic clock alone may stop during sleep on macOS. Recheck both clocks
    # even while the browser hangs or the operator has stopped sending lines.
    from ..adapters.agents.base import terminate_tree

    wall, monotonic = time.time(), time.monotonic()
    try:
        while True:
            left = seconds - max(time.time() - wall, time.monotonic() - monotonic)
            if left <= 0 or (cancelled and cancelled()):
                return None
            try:
                return process.wait(timeout=min(0.25 if cancelled else 1, left))
            except subprocess.TimeoutExpired:
                continue
    finally:
        if process.poll() is None:
            terminate_tree(process)


def run_cli(home, project, *, seconds=ROUND_SECONDS):
    # The worker inherits the JSONL streams. Each step is flushed immediately and
    # screenshots are saved atomically outside the disposable browser profile.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        env = {**os.environ, "TEMP": tmp, "TMP": tmp, "TMPDIR": tmp}
        run_id = secrets.token_hex(16)
        process = subprocess.Popen(
            [sys.executable, "-P", "-m", "ccc_mcp.interfaces.walk", str(home), project, run_id], env=env)
        try:
            code = _wait_for_round(process, seconds)
        finally:
            experience_store.finish(home, project, run_id)
        if code is None:
            print(json.dumps({"error": "timeout", "hint": hint("timeout"), "seconds": seconds},
                             ensure_ascii=False), flush=True)
            return 124
        return code


if __name__ == "__main__":
    from ..service import CCCMCP

    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        run(CCCMCP(Path(sys.argv[1])), sys.argv[2], sys.stdin, sys.stdout, run_id=sys.argv[3])
    except (BridgeError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from None
