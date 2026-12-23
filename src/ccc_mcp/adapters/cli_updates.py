"""Version checks for the CLI actually selected by native_executable. No browser-supplied commands."""

import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import portalocker

from ..infra.errors import BridgeError
from ..infra.net import tls_context
from . import model_catalog
from .agent_setup import NPM_PACKAGE
from .agents.base import native_executable
from .self_update import CHECK_EVERY, is_newer
from .storage import now

_VERSION = re.compile(r"\d+\.\d+\.\d+(?:-[\w.-]+)?")
_checks = {}
_locks = {name: threading.Lock() for name in NPM_PACKAGE}


def _run(argv, timeout=12):
    return subprocess.run(argv, capture_output=True, text=True, errors="replace", check=True,
                          cwd=Path.home(), stdin=subprocess.DEVNULL, timeout=timeout).stdout.strip()


def _latest(provider):
    package = NPM_PACKAGE[provider].removesuffix("@latest")
    url = "https://registry.npmjs.org/" + package.replace("/", "%2f") + "/latest"
    with urllib.request.urlopen(url, timeout=6, context=tls_context()) as response:
        data = json.load(response)
    if data["name"] == package and _VERSION.fullmatch(data["version"]):
        return data["version"]
    return None


def _release(provider, refresh):
    if os.environ.get("CCC_MCP_UPDATE_CHECK") == "0":
        return None, None
    with _locks[provider]:
        cached = _checks.get(provider)
        if cached and not refresh and time.monotonic() - cached[0] < (CHECK_EVERY if cached[1] else 600):
            return cached[1:]
        try:
            version = _latest(provider)
        except (OSError, ValueError, TypeError, KeyError):
            version = None
        _checks[provider] = (time.monotonic(), version, now())
        return _checks[provider][1:]


def _installation(provider, path):
    resolved = path.resolve()
    package = NPM_PACKAGE[provider].removesuffix("@latest")
    if provider == "gemini" and "Cellar" in resolved.parts and "gemini-cli" in resolved.parts:
        return "brew"
    if f"/node_modules/{package}/" in resolved.as_posix():
        return "npm"
    if provider == "gemini":
        return "external"
    if (provider == "claude" and resolved.name.lower() == "claude.exe"
            and resolved.parent.name.startswith("Anthropic.ClaudeCode_")
            and resolved.parent.parent.parts[-2:] == ("WinGet", "Packages")):
        return "winget"
    if "Caskroom" in resolved.parts:
        return "brew"
    if resolved.is_relative_to(Path.home() / ".local" / "share" / provider) or (
            path.parent == Path.home() / ".local" / "bin" and not path.is_symlink()):
        return "native"
    return "external"


def _command(provider, path, kind):
    if kind == "winget" and provider == "claude":
        winget = shutil.which("winget")
        return [winget, "upgrade", "--id", "Anthropic.ClaudeCode", "--exact", "--disable-interactivity"] if winget else None
    if kind == "native":
        return [str(path), "update"]
    if kind == "npm":
        npm = shutil.which("npm")
        package = NPM_PACKAGE[provider].removesuffix("@latest")
        if npm and path.resolve().is_relative_to(Path(_run([npm, "root", "-g"])).resolve() / package):
            return [npm, "install", "-g", package + "@latest"]
    if kind == "brew":
        if provider == "gemini":
            brew = shutil.which("brew")
            return [brew, "upgrade", "gemini-cli"] if brew else None
        cask = "codex" if provider == "codex" else "claude-code"
        if cask + "@latest" in path.resolve().parts:
            cask += "@latest"
        brew = shutil.which("brew")
        if brew and cask in path.resolve().parts:
            return [brew, "upgrade", "--cask", cask]
    return None


def _auto(bridge, provider):
    row = bridge.store.one("SELECT value FROM operator_settings WHERE key=?", ("auto_update_" + provider,))
    return bool(row and row["value"] == "1")


def set_auto(bridge, provider, enabled):
    if provider not in NPM_PACKAGE or not isinstance(enabled, bool):
        raise BridgeError("Invalid CLI update setting")
    bridge.store.execute("INSERT INTO operator_settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                         ("auto_update_" + provider, str(int(enabled))))


def status(bridge, provider, refresh=False):
    if provider not in NPM_PACKAGE:
        raise BridgeError("Unsupported provider")
    try:
        path = Path(native_executable(provider))
    except BridgeError:
        return {"installed": False}
    result = {"installed": True, "auto": _auto(bridge, provider)}
    try:
        result["kind"] = _installation(provider, path)
        result["file_time"] = datetime.fromtimestamp(max(path.stat().st_mtime, path.lstat().st_mtime), UTC).isoformat()
        from .gemini_cli import command
        argv = command(path) if provider == "gemini" else [str(path)]
        match = _VERSION.search(_run([*argv, "--version"]))
        result["current"] = match[0] if match else None
    except (OSError, subprocess.SubprocessError):
        result["current"] = None
    latest, checked = _release(provider, refresh)
    return {**result, "latest": latest, "checked_at": checked,
            "newer": bool(result["current"] and is_newer(latest, result["current"]))}


def _busy(bridge, managers):
    if any(manager.state == "running" for manager in managers.values()):
        return True
    # A ChatGPT hand-off can stay open indefinitely and does not run a native executable.
    return bool(bridge.store.one(
        "SELECT 1 WHERE EXISTS (SELECT 1 FROM agent_executions WHERE status IN ('QUEUED','RUNNING') "
        "AND adapter!='interactive') OR EXISTS (SELECT 1 FROM goal_runs WHERE status IN ('RUNNING','VERIFYING')) "
        "OR EXISTS (SELECT 1 FROM goal_phase_runs WHERE status IN ('STARTING','RUNNING')) "
        "OR EXISTS (SELECT 1 FROM goal_plan_runs WHERE status IN ('QUEUED','RUNNING')) "
        "OR EXISTS (SELECT 1 FROM chat_turns WHERE status IN ('QUEUED','RUNNING')) "
        "OR EXISTS (SELECT 1 FROM host_test_runs WHERE status='RUNNING')"))


def update(bridge, managers, provider, automatic=False):
    if provider not in NPM_PACKAGE:
        raise BridgeError("Unsupported provider")
    try:
        # Across tabs, reject duplicate clicks for the same CLI, but let the other CLI
        # wait for one install (300 seconds plus version and installer checks).
        with (
            portalocker.Lock(bridge.home / f"cli-update-{provider}.lock", timeout=0),
            portalocker.Lock(bridge.home / "cli-update.lock", timeout=0 if automatic else 360),
        ):
            if _busy(bridge, managers):
                return {"result": "busy"}
            before = status(bridge, provider)
            if not before.get("current"):
                return {"result": "unknown"}
            if automatic and (not before["newer"] or not before["auto"]):
                return {"result": "unchanged"}
            path = Path(native_executable(provider))
            command = _command(provider, path, _installation(provider, path))
            if not command:
                return {"result": "external"}
            if _busy(bridge, managers):
                return {"result": "busy"}
            _run(command, timeout=300)
            model_catalog.invalidate(provider)
            after = status(bridge, provider)
            if is_newer(after.get("current"), before["current"]):
                return {"result": "updated", "info": after}
            return {"result": "unchanged", "info": after}
    except portalocker.exceptions.LockException:
        return {"result": "busy"}
    except (OSError, subprocess.SubprocessError, BridgeError):
        return {"result": "failed"}


def watch(bridge, managers, stop):
    """The console checks on launch and periodically. Only an explicit opt-in enables installs."""
    while not stop.is_set():
        delay = CHECK_EVERY
        for provider in NPM_PACKAGE:
            try:
                info = status(bridge, provider, refresh=True)
                if info.get("auto") and info.get("newer") and not stop.is_set():
                    if update(bridge, managers, provider, automatic=True)["result"] == "busy":
                        delay = 600
            except (OSError, BridgeError, ValueError):
                continue
        stop.wait(delay)
