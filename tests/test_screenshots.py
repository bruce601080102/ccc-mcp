"""ccc-mcp takes pictures of pages itself, only of this computer, and saves them only into the project."""

import os
import stat
import sys

import pytest
from conftest import approve  # noqa: F401  (keeps the shared fixtures importable)

from ccc_mcp.infra.errors import BridgeError, PermissionDenied
from ccc_mcp.interfaces import screenshots

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 200


@pytest.fixture
def stand_in_browser(tmp_path, monkeypatch):
    """A program that behaves like `chrome --screenshot=...`: it writes a picture and notes how it was started."""
    log = tmp_path / "started.txt"
    script = tmp_path / "chrome.py"
    script.write_text(
        f"#!{sys.executable}\nimport sys\n"
        f"open({str(log)!r}, 'w').write('\\n'.join(sys.argv[1:]))\n"
        "if '--dump-dom' in sys.argv:\n    print('<html data-page-height=\"2345\">'); sys.exit()\n"
        "out = next(a.split('=', 1)[1] for a in sys.argv if a.startswith('--screenshot='))\n"
        f"open(out, 'wb').write({PNG!r})\n", encoding="utf-8")
    if os.name == "nt":
        # Windows does not run a script by its #! line: a small batch file starts it, as a program of its own
        program = tmp_path / "chrome.bat"
        program.write_text(f'@echo off\r\n"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        program = script
        program.chmod(program.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(screenshots, "find_chrome", lambda: str(program))
    return log


@pytest.mark.parametrize("address", ["http://localhost:3000/a", "https://127.0.0.1/", "http://[::1]:8000"])
def test_pages_on_this_computer_are_allowed(address):
    assert screenshots.local_url(address) == address


@pytest.mark.parametrize("address", [
    "http://example.com", "file:///etc/passwd", "http://localhost.evil.com/", "ftp://localhost/", "javascript:1",
    "http://user:secret@localhost/", "", None])
def test_any_other_address_is_refused(address):
    with pytest.raises(BridgeError):
        screenshots.local_url(address)


def test_the_browser_is_told_it_cannot_find_any_other_host(stand_in_browser):
    assert screenshots.capture("http://localhost:3000/", 800, 600, "en") == PNG
    started = stand_in_browser.read_text()
    assert "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1" in started
    assert "--window-size=800,600" in started and "--lang=en-US" in started and started.endswith("http://localhost:3000/")


def test_a_missing_browser_or_a_bad_size_is_said_plainly(monkeypatch):
    monkeypatch.setattr(screenshots, "find_chrome", lambda: None)
    with pytest.raises(BridgeError, match="Chrome or Microsoft Edge"):
        screenshots.capture("http://localhost:3000/")
    monkeypatch.setattr(screenshots, "find_chrome", lambda: "/bin/true")
    with pytest.raises(BridgeError, match="size"):
        screenshots.capture("http://localhost:3000/", width=10)


def test_console_pages_have_names_and_nothing_else_is_taken_for_one():
    assert screenshots.console_route("demo", "memory") == "/p/demo/memory"
    assert screenshots.console_route("demo", "tasks/TASK-0002") == "/p/demo/tasks/TASK-0002"
    for page in ("", "../x", "tasks/../x", "http://evil"):
        with pytest.raises(BridgeError):
            screenshots.console_route("demo", page)


def test_a_picture_is_saved_into_the_project_with_a_receipt_and_only_where_it_may_be(bridge, human, stand_in_browser):
    with pytest.raises(PermissionDenied, match="write access"):
        screenshots.take(bridge, "demo", url="http://localhost:3000/")          # not authorized yet
    bridge.authorize_project_web("demo", "demo")
    root = bridge.project("demo")["root"]

    done = screenshots.take(bridge, "demo", url="http://localhost:3000/", language="en")

    assert done["path"] == "docs/assets/screenshots/localhost-3000-en.png" and done["bytes"] == len(PNG)
    assert (root / done["path"] if hasattr(root, "joinpath") else __import__("pathlib").Path(root, done["path"])).read_bytes() == PNG
    for bad in ("src/app.py", "../outside.png", ".memowagon/x.png", ".ccc-mcp/x.png", ".git/x.png", "/etc/x.png"):
        with pytest.raises(BridgeError):
            screenshots.take(bridge, "demo", url="http://localhost:3000/", path=bad)


def test_exactly_one_of_page_route_or_address_is_needed(bridge, human, stand_in_browser):
    bridge.authorize_project_web("demo", "demo")
    for given in ({}, {"page": "memory", "url": "http://localhost:3000/"}):
        with pytest.raises(BridgeError):
            screenshots.take(bridge, "demo", **given)
    with pytest.raises(BridgeError, match="not a page of the console"):
        screenshots.take(bridge, "demo", route="/p/demo/../../x?a=b")


def test_a_picture_taken_for_a_task_is_noted_in_its_conversation(bridge, human, stand_in_browser):
    bridge.authorize_project_web("demo", "demo")
    task = bridge.create_task("demo", "show the page")["id"]

    screenshots.take(bridge, "demo", url="http://localhost:3000/", task_id=task)

    reasons = [row["reason"] for row in bridge.store.all("SELECT reason FROM task_events WHERE task_id=?", (task,))]
    assert any(reason.startswith("Picture saved: docs/assets/screenshots/") for reason in reasons)


def test_a_saved_picture_can_be_shown_in_its_folder_and_nothing_outside_the_project(bridge, human, monkeypatch):
    bridge.authorize_project_web("demo", "demo")          # first: this asks the system who the person is
    target = bridge.screenshot_target("demo", "docs/assets/screenshots/page.png")
    opened = []
    monkeypatch.setattr(screenshots.subprocess, "Popen", lambda command, **kwargs: opened.append(command))

    screenshots.reveal(target)

    assert len(opened) == 1 and any(str(target) in part or str(target.parent) == part for part in opened[0])
    with pytest.raises(BridgeError):
        bridge.screenshot_target("demo", "../outside.png")


def test_a_console_page_is_pictured_as_tall_as_it_says_it_is(stand_in_browser):
    screenshots.capture("http://localhost:3000/", 800, 600, "en", whole=True)
    assert "--window-size=800,2345" in stand_in_browser.read_text()
    screenshots.capture("http://localhost:3000/", 800, 600, "en")
    assert "--window-size=800,600" in stand_in_browser.read_text()
