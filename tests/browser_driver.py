"""A very small real-browser driver: headless Chrome over the DevTools protocol, with no extra
dependency (aiohttp is already installed for the MCP SDK). It exists so the console's behaviour is
tested in a browser, not by reading its source.

`find_chrome()` returns None when no Chrome/Chromium/Edge is installed; the browser tests then skip,
loudly, instead of passing on nothing.
"""

import asyncio
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

import aiohttp
from clean_machine import real_environment

CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser",
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
)


def find_chrome():
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    return next((c for c in CANDIDATES if os.path.exists(c)), None)


# How long a test waits for the page to show something. A pass returns the moment it is there, so being patient costs
# nothing; a short wait only turns a busy runner into a red one.
PATIENCE = 60


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Browser:
    """One headless Chrome; `page()` opens a tab (a second call is a second tab of the same browser)."""

    def __init__(self, chrome):
        # A busy Windows runner sometimes starts a Chrome that never publishes its port, and then every test of the
        # worker that owns it fails at once. A fresh Chrome nearly always starts, so a stuck one is replaced, twice.
        for attempt in range(3):
            try:
                self._start(chrome)
                break
            except RuntimeError:
                if attempt == 2:
                    raise
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.session = self.run(self._session())

    def _start(self, chrome):
        self.profile = tempfile.mkdtemp(prefix="ccc-chrome-")
        # GitHub-hosted Linux runners restrict the user namespaces Chrome's sandbox needs and have a
        # small /dev/shm; the browser only opens this program's own local pages there.
        ci_flags = ["--no-sandbox", "--disable-dev-shm-usage"] if os.environ.get("CI") else []
        self.process = subprocess.Popen(
            [chrome, "--headless=new", "--remote-debugging-port=0",
             f"--user-data-dir={self.profile}", "--no-first-run", "--no-default-browser-check",
             "--disable-gpu", "--window-size=1280,900", "--disable-background-timer-throttling",
             "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows",
             *ci_flags, "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            # the tests run with a made-up user folder (clean_machine); Chrome only starts with the real one
            env=real_environment())
        try:
            self.port = self._wait_for_port()
        except BaseException:
            self._stop_chrome()
            raise

    def _wait_for_port(self):
        # Chrome binds its own port and publishes it after listening. Reserving a port
        # in Python and releasing it before Chrome starts races other xdist workers.
        port_file = Path(self.profile) / "DevToolsActivePort"
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            code = self.process.poll()
            if code is not None:
                raise RuntimeError(f"Chrome exited before opening DevTools (exit {code})")
            try:
                port, endpoint = port_file.read_text(encoding="ascii").splitlines()
                if endpoint.startswith("/devtools/browser/"):
                    return int(port)
            except (OSError, ValueError):
                pass
            time.sleep(0.15)
        raise RuntimeError("Chrome did not open DevTools within 45 seconds")

    async def _session(self):
        return aiohttp.ClientSession()

    def run(self, coroutine, timeout=60):
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop).result(timeout)

    def page(self, url):
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/json/new?{url}", method="PUT")
        # a Windows runner busy with other tests can take more than ten seconds to open a tab
        target = json.loads(urllib.request.urlopen(request, timeout=PATIENCE).read())
        return Page(self, target)

    def close(self):
        try:
            self.run(self.session.close(), 5)
        except Exception:
            pass
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._stop_chrome()

    def _stop_chrome(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(5)
        shutil.rmtree(self.profile, ignore_errors=True)


class Page:
    def __init__(self, browser, target):
        self.browser, self.target = browser, target
        self.ws = browser.run(browser.session.ws_connect(target["webSocketDebuggerUrl"], max_msg_size=0))
        self._id = 0
        self.send("Runtime.enable")
        self.send("Page.enable")
        # The tests read the console's Chinese. Its language follows the browser's, which is the machine's (English on
        # the CI runners), so every page says which one it is.
        agent = self.send("Browser.getVersion")["userAgent"]
        self.send("Emulation.setUserAgentOverride", userAgent=agent, acceptLanguage="zh-TW")
        # CCC_TEST_SLOW=<milliseconds>: behave like a busy CI runner, to find the tests that only pass on a fast
        # machine. The page's processor is four times slower here; the test server answers up to that much later.
        if os.environ.get("CCC_TEST_SLOW"):
            self.send("Emulation.setCPUThrottlingRate", rate=4)

    def send(self, method, **params):
        async def call():
            self._id += 1
            wanted = self._id
            await self.ws.send_json({"id": wanted, "method": method, "params": params})
            while True:
                message = await self.ws.receive_json()
                if message.get("id") == wanted:
                    if "error" in message:
                        raise RuntimeError(message["error"])
                    return message.get("result", {})
        return self.browser.run(call())

    def eval(self, expression):
        """Evaluate JavaScript (a promise is awaited) and return its JSON value.

        The console draws parts of a page after others, so on a busy machine the element a test reads may not be there
        yet. A plain read, or one single action, that finds nothing is tried again for a while; nothing happened the
        first time, so trying again changes nothing. Several statements are never repeated."""
        text = expression.strip()
        repeatable = text.startswith("return ") or ";" not in text.rstrip(";")
        deadline = time.time() + PATIENCE / 2
        while True:
            try:
                return self._eval(expression)
            except RuntimeError as error:
                if not repeatable or not any(f"Cannot read properties of {kind}" in str(error)
                                             for kind in ("null", "undefined")):
                    raise
                if time.time() >= deadline:
                    raise RuntimeError(f"{error}\nreading: {text[:200]}\nthe page showed: {self._shown()}") from None
                time.sleep(0.15)

    def _shown(self):
        try:
            return self._eval("return document.body.innerText.replace(/\\s+/g, ' ').slice(0, 900);")
        except Exception as error:      # the page may be gone
            return f"(the page could not be read: {error})"

    def reload(self):
        """Reload from the browser, outside the JS context that is about to disappear."""
        self._eval("window.__before_reload = true;")
        self.send("Page.reload")
        try:
            self.wait_for("!window.__before_reload && document.getElementById('sheet')", 30)
        except AssertionError as error:
            # A failed startup can leave body.innerText empty. Distinguish a stuck
            # navigation from an incomplete load or a console that never mounted.
            state = self._eval("""
                return {oldPage: !!window.__before_reload, ready: document.readyState,
                        root: !!document.getElementById('root'), scripts: document.scripts.length,
                        loaded: performance.getEntriesByType('resource')
                            .filter(r => r.initiatorType === 'script')
                            .map(r => [new URL(r.name).pathname.split('/').pop(), r.responseStatus])};
            """)
            raise AssertionError(f"{error}\nreload state: {state}") from error

    def _eval(self, expression):
        result = self.send("Runtime.evaluate", expression=f"(async () => {{ {expression} }})()",
                           awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in result:
            raise RuntimeError(result["exceptionDetails"].get("exception", {}).get("description"))
        return result["result"].get("value")

    def goto(self, url):
        self.send("Page.navigate", url=url)

    def wait_for(self, expression, timeout=15):
        """Poll a JavaScript boolean expression until it is true, for at least PATIENCE seconds."""
        timeout = max(timeout, PATIENCE)
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            try:
                last = self._eval(f"return Boolean({expression});")
            except RuntimeError:
                last = False
            if last:
                return True
            time.sleep(0.15)
        # say what the page showed instead, so a failure on a machine nobody can look at explains itself
        raise AssertionError(f"timed out waiting for: {expression}\nthe page showed: {self._shown()}")

    def key(self, text):
        """Type real key events into whatever has focus."""
        for char in text:
            self.send("Input.dispatchKeyEvent", type="keyDown", text=char)
            self.send("Input.dispatchKeyEvent", type="keyUp", text=char)

    def close(self):
        try:
            self.browser.run(self.ws.close(), 5)
            urllib.request.urlopen(
                f"http://127.0.0.1:{self.browser.port}/json/close/{self.target['id']}", timeout=5).read()
        except Exception:
            pass
