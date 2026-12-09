"""Pictures of a page, taken by ccc-mcp itself with the computer's own Chrome or Edge, so that no AI role needs a
browser tool of its own. Only addresses on this computer can be shown: the browser is told it cannot find any other
host. A picture is saved into the project, the same way a file the AI writes is, and never anywhere else."""

import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse

from ..infra.errors import BridgeError

CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser",
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
)
LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]"}
LANGUAGES = {"zh-TW": "zh-TW", "en": "en-US"}
# What a person or ChatGPT may ask for by name: the console's own pages. "{p}" is the project.
PAGES = {
    "overview": "/p/{p}", "memory": "/p/{p}/memory", "tasks": "/p/{p}/tasks", "chat": "/p/{p}/chat",
    "skills": "/skills", "settings": "/settings",
}
_TASK_PAGE = re.compile(r"tasks/((?:TASK|GOAL)-[0-9A-Za-z-]{1,40})")
_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,80}")


def find_chrome():
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome", "msedge"):
        found = shutil.which(name)
        if found:
            return found
    return next((c for c in CANDIDATES if os.path.exists(c)), None)


def reveal(target):
    """Show a saved picture in this computer's own file manager, so nobody has to find the folder."""
    command = (["open", "-R", str(target)] if sys.platform == "darwin"
               else ["explorer", f"/select,{target}"] if os.name == "nt" else ["xdg-open", str(target.parent)])
    try:
        subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        raise BridgeError("Could not open the folder on this computer") from None


def local_url(url):
    """The address if it is a page on this computer, else an error."""
    parts = urlparse(str(url or ""))
    host = parts.hostname or ""
    if parts.scheme not in ("http", "https") or (host not in LOCAL_HOSTS and f"[{host}]" not in LOCAL_HOSTS):
        raise BridgeError("Only a page on this computer can be shown: use an address like http://localhost:3000")
    if parts.username or parts.password:
        raise BridgeError("An address with a password in it cannot be used")
    return parts.geturl()


def console_route(project_id, page):
    """The console's own address for a named page, e.g. "memory" or "tasks/TASK-0002"."""
    page = str(page or "").strip().strip("/")
    task = _TASK_PAGE.fullmatch(page)
    path = f"/p/{project_id}/tasks/{task[1]}" if task else PAGES.get(page, "").replace("{p}", project_id)
    if not path:
        raise BridgeError(f"Unknown page. Choose one of: {', '.join(PAGES)}, or tasks/TASK-0001")
    return path


def default_name(page, url, language):
    base = re.sub(r"[^A-Za-z0-9]+", "-", (page or urlparse(url or "").netloc or "page")).strip("-").lower()[:40]
    return f"docs/assets/screenshots/{base or 'page'}-{'zh' if language == 'zh-TW' else 'en'}.png"


TALLEST = 16000          # a picture taller than this is cut: browsers cannot draw one of any height
_PAGE_HEIGHT = re.compile(rb'data-page-height="(\d{1,6})"')


def capture(url, width=1280, height=900, language="zh-TW", wait=8, whole=False):
    """PNG bytes of the page at `url` (this computer only), after it had `wait` seconds to draw itself. With
    `whole`, a page that says how tall it is (the console does) is pictured from top to bottom; `whole` may also
    be that height itself, when the caller already knows it."""
    url = local_url(url)
    chrome = find_chrome()
    if not chrome:
        raise BridgeError("Google Chrome or Microsoft Edge is needed to take a picture, and none was found")
    if not (320 <= int(width) <= 3000 and 240 <= int(height) <= 4000):
        raise BridgeError("The size must be between 320x240 and 3000x4000")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        out = Path(folder) / "shot.png"
        def run(action, tall):
            args = [chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                    "--no-default-browser-check", f"--user-data-dir={Path(folder) / 'profile'}",
                    f"--window-size={int(width)},{tall}", f"--lang={LANGUAGES.get(language, 'en-US')}",
                    f"--virtual-time-budget={int(wait) * 1000}", action,
                    # every host name other than this computer's cannot be found: nothing outside is loaded
                    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1",
                    *(["--no-sandbox", "--disable-dev-shm-usage"] if os.environ.get("CI") else []), url]
            try:
                return subprocess.run(
                    args, capture_output=True, stdin=subprocess.DEVNULL, timeout=int(wait) + 60, check=False,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            except subprocess.TimeoutExpired:
                raise BridgeError("The page took too long to draw") from None

        tall = int(height)
        if whole and whole is not True:
            tall = min(max(tall, int(whole)), TALLEST)
        elif whole:             # look once to learn the height, then take the picture that tall
            said = _PAGE_HEIGHT.search(run("--dump-dom", tall).stdout or b"")
            if said:
                tall = min(max(tall, int(said[1])), TALLEST)
        run(f"--screenshot={out}", tall)
        if not out.is_file() or out.stat().st_size < 100:
            raise BridgeError("The browser could not take the picture. Is the address right and the page running?")
        return out.read_bytes()


@contextmanager
def console_session(home):
    """A console of its own on a free port, for a caller that is not the console (the MCP server, the command line).
    Yields (address, token)."""
    import uvicorn

    from .web import create_app

    token = secrets.token_urlsafe(24)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(home, token=token), host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 20
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}", token
    finally:
        server.should_exit = True
        thread.join(10)


_ROUTE = re.compile(r"/[A-Za-z0-9/_.%-]{0,200}")


def take(bridge, project_id, *, page=None, url=None, route=None, path=None, task_id=None, language="zh-TW",
         width=1280, height=900, console=None, tall=None):
    """Take the picture and save it into the project. A `page` of the console by name, or the console's own `route` as
    its address bar shows it, or the `url` of a page on this computer. `console` is (address, token) of a running
    console; without one a console of its own is started. Returns where it was saved."""
    if [bool(page), bool(url), bool(route)].count(True) != 1:
        raise BridgeError("Give either a page of the console or the address of a page on this computer")
    if route and not _ROUTE.fullmatch(route):
        raise BridgeError("That is not a page of the console")
    language = language if language in LANGUAGES else "zh-TW"
    path = path or default_name(page or route, url, language)
    bridge.screenshot_target(project_id, path, task_id)                 # refused here before any browser starts
    if url:
        png = capture(url, width, height, language, whole=tall or False)
    else:
        route = route or console_route(project_id, page)
        if console:
            png = capture(f"{console[0]}/#{route}?token={console[1]}&shot=1", width, height, language, whole=True)
        else:
            with console_session(bridge.home) as (address, token):
                png = capture(f"{address}/#{route}?token={token}&shot=1", width, height, language, whole=True)
    return {**bridge.save_screenshot(project_id, png, path, task_id), "page": page or route or url, "language": language}
