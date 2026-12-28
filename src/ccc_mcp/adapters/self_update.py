"""Is a newer memowagon on PyPI, and update this copy to it.

The console asks once when it opens. The answer is kept for a few hours, so PyPI is not asked on every page. A copy
run from source code (`pip install -e .`) is never updated here: its owner updates it with git. Updating needs the
console restarted before the new version runs, and is refused while work is running, because the program would be
replaced under it."""

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from importlib import metadata

from .. import __version__
from ..infra.net import tls_context

PACKAGE = "memowagon"
PYPI_URL = f"https://pypi.org/pypi/{PACKAGE}/json"
CHECK_EVERY = 6 * 3600
_cache = {"at": 0.0, "latest": None}
_update_lock = threading.Lock()


def _key(version):
    """(major, minor, patch, ...) of the release part; "0.3.1rc1" counts as 0.3.1."""
    match = re.match(r"\d+(?:\.\d+)*", str(version or "").strip())
    return tuple(int(part) for part in match.group(0).split(".")) if match else ()


def is_newer(latest, current):
    return bool(_key(latest)) and _key(latest) > _key(current)


def fetch_latest(timeout=5):
    """The newest version on PyPI, or None when it cannot be reached."""
    request = urllib.request.Request(PYPI_URL, headers={"User-Agent": f"memowagon/{__version__}",
                                                        "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=tls_context()) as response:
            return str(json.load(response)["info"]["version"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def latest_version():
    """PyPI's newest version, asked at most once every CHECK_EVERY seconds. A failed ask is retried sooner."""
    if os.environ.get("CCC_MCP_UPDATE_CHECK") == "0":
        return None
    now = time.monotonic()
    if _cache["at"] and now - _cache["at"] < (CHECK_EVERY if _cache["latest"] else 600):
        return _cache["latest"]
    _cache["latest"], _cache["at"] = fetch_latest(), now
    return _cache["latest"]


def install_kind():
    """How this copy was installed: "source", "uv", "pipx" or "pip"."""
    try:
        direct = json.loads(metadata.distribution(PACKAGE).read_text("direct_url.json") or "{}")
    except (metadata.PackageNotFoundError, ValueError):
        direct = {}
    if direct.get("dir_info", {}).get("editable"):
        return "source"
    prefix = sys.prefix.replace("\\", "/").lower()
    if "/uv/tools/" in prefix:
        return "uv"
    if "/pipx/venvs/" in prefix:
        return "pipx"
    return "pip"


def update_command(kind, latest):
    """The command that updates this copy, or None when memowagon cannot run it itself."""
    if kind == "uv":
        return ["uv", "tool", "upgrade", PACKAGE] if shutil.which("uv") else None
    if kind == "pipx":
        return ["pipx", "upgrade", PACKAGE] if shutil.which("pipx") else None
    if kind == "pip":
        return [sys.executable, "-m", "pip", "install", "--upgrade", f"{PACKAGE}=={latest}" if latest else PACKAGE]
    return None


def shown_command(kind, latest):
    """What a person types to update by hand."""
    if kind == "source":
        return "git pull"
    command = update_command(kind, latest) or {"uv": ["uv", "tool", "upgrade", PACKAGE],
                                               "pipx": ["pipx", "upgrade", PACKAGE]}.get(kind)
    if not command:
        return f"pip install --upgrade {PACKAGE}"
    if command[0] == sys.executable:
        return f"pip install --upgrade {PACKAGE}"
    return " ".join(command)


def status():
    latest = latest_version()
    kind = install_kind()
    return {
        "current": __version__,
        "latest": latest,
        "newer": is_newer(latest, __version__),
        "kind": kind,
        "can_update": update_command(kind, latest) is not None,
        "command": shown_command(kind, latest),
    }


def installed_version():
    """The version a newly started memowagon would run, read in a new process so the update is seen."""
    try:
        done = subprocess.run([sys.executable, "-c", f"import importlib.metadata as m; print(m.version({PACKAGE!r}))"],
                              capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() or None


def update(running_work):
    """Install the newest version. Refused while work is running or another update is under way."""
    if running_work:
        return {"ok": False, "reason": "busy", "running": running_work}
    if not _update_lock.acquire(blocking=False):
        return {"ok": False, "reason": "already_updating"}
    try:
        kind = install_kind()
        latest = latest_version()
        command = update_command(kind, latest)
        if command is None:
            return {"ok": False, "reason": "manual", "command": shown_command(kind, latest)}
        try:
            done = subprocess.run(command, capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL,
                                  check=False)
            output, code = (done.stdout or "") + (done.stderr or ""), done.returncode
        except (OSError, subprocess.SubprocessError) as exc:
            output, code = str(exc), -1
        after = installed_version()
        if code != 0:
            return {"ok": False, "reason": "failed", "command": shown_command(kind, latest),
                    "detail": output.strip()[-2000:]}
        _cache["at"] = 0.0
        return {"ok": True, "version": after or latest, "restart": after != __version__}
    finally:
        _update_lock.release()
