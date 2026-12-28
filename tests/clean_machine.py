"""Make the computer the tests run on look like a CI runner, so that what passes here passes there.

The suite used to depend on the machine it was written on: a Chinese browser, codex and claude installed, the
developer's own skills, Git settings and Python. It passed here and failed on release day. Now every run gets an
empty user folder with CI's Git settings, no codex or claude, UTC, no asking PyPI or local model servers, and none of the developer's ccc-mcp settings.
A test that needs a tool brings its own stand-in. (The browser's language is set in browser_driver.)

Not covered: what differs between operating systems, and Python versions. Only CI itself shows those: run the
"Package checks" workflow by hand."""

import atexit
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

TOOLS = ("codex", "claude", "gemini")
GITCONFIG = """[user]
\tname = ci
\temail = ci@example.invalid
[init]
\tdefaultBranch = main
[maintenance]
\tauto = false
[gc]
\tauto = 0
"""


def _without_tools(path, workdir):
    """PATH with codex and claude taken out. A folder that holds them is replaced by one that links to everything
    else in it, so git, node and the rest are still found, by this process and by the ones the tests start."""
    kept = []
    for number, entry in enumerate(path.split(os.pathsep)):
        if not entry or not any(os.path.lexists(os.path.join(entry, tool)) for tool in TOOLS):
            kept.append(entry)
            continue
        shadow = workdir / f"path-{number}"
        shadow.mkdir(exist_ok=True)
        for item in os.scandir(entry):
            if item.name not in TOOLS and not (shadow / item.name).exists():
                os.symlink(item.path, shadow / item.name)
        kept.append(str(shadow))
    return os.pathsep.join(kept)


def real_environment():
    """The environment with the real user folder, for the one program that needs it: the browser."""
    env = dict(os.environ)
    for name, value in json.loads(env.get("CCC_TEST_REAL_ENV") or "{}").items():
        if value is None:
            env.pop(name, None)
        else:
            env[name] = value
    return env


def apply():
    """Once per run; the xdist workers inherit it from the process that started them."""
    if os.environ.get("CCC_TEST_HOME"):
        _hide_install_locations()
        return
    workdir = Path(tempfile.mkdtemp(prefix="ccc-clean-machine-"))
    atexit.register(shutil.rmtree, workdir, True)
    home = workdir / "home"
    home.mkdir()
    (home / ".gitconfig").write_text(GITCONFIG, encoding="utf-8")
    # Chrome does not start with a made-up user folder (macOS hangs, Windows never opens): the browser driver
    # gives it the real one back.
    os.environ["CCC_TEST_REAL_ENV"] = json.dumps({name: os.environ.get(name) for name in ("HOME", "USERPROFILE", "APPDATA")})
    os.environ["CCC_TEST_HOME"] = str(home)
    os.environ["HOME"] = os.environ["USERPROFILE"] = str(home)
    for name in list(os.environ):
        if name.startswith(("MEMOWAGON_", "CCC_MCP_", "AGENTBRIDGE_", "CHUB_", "GEMINI_", "GOOGLE_", "XDG_")) or name in (
                "COPILOT_HOME", "CODEX_HOME", "CLAUDE_CONFIG_DIR", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "CONTROL_PLANE_API_KEY"):
            del os.environ[name]
    os.environ["APPDATA"] = str(home / "AppData" / "Roaming")
    os.environ["TZ"] = "UTC"
    os.environ["CCC_MCP_UPDATE_CHECK"] = "0"           # the console does not ask PyPI for a newer version
    os.environ["CCC_MCP_LOCAL_MODELS"] = "0"           # nor Ollama or LM Studio for the models they have
    if hasattr(time, "tzset"):
        time.tzset()
    if sys.platform != "win32":      # a Windows runner has no such tools, and making links there needs rights
        os.environ["PATH"] = _without_tools(os.environ.get("PATH", ""), workdir)
    _hide_install_locations()


def _hide_install_locations():
    """ccc-mcp also looks in the places the tools' installers use, whatever PATH says."""
    from ccc_mcp.adapters.agents import base

    if getattr(base.installed_native_candidates, "clean_machine", False):
        return
    real = base.installed_native_candidates

    def candidates(executable, **where):
        found = real(executable, **where)
        if executable not in TOOLS or where.get("home") is not None:      # a test that says where is testing this
            return found
        return [path for path in found if str(path).startswith(os.environ["CCC_TEST_HOME"])]

    candidates.clean_machine = True
    base.installed_native_candidates = candidates
