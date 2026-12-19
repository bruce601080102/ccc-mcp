"""Local hints only. Never launch a project executable, change permissions or claim a check ran."""
import os
import re
import shutil
import sys
import time
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=32)
def _locate(names, path, platform, interval):
    for name in names:
        executable = shutil.which(name, path=path)
        if executable and Path(executable).is_absolute():
            return name
    if platform == "darwin" and "chromium" in names:
        if Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome").is_file():
            return "Google Chrome.app"
    return None


@lru_cache(maxsize=32)
def _python_hint(path, modules, interval, home):
    # Login shells can resolve python3 differently. Inspect the interpreter's own
    # installation only, without importing anything or searching the project.
    # A virtualenv may shadow a complete installation later on PATH. Codex
    # also ships an isolated runtime which need not be on the login PATH.
    bundle = home / ".cache" / "codex-runtimes" / "codex-primary-runtime" / "dependencies" / "python"
    bundled = bundle / ("python.exe" if os.name == "nt" else "bin/python")
    candidates = dict.fromkeys(
        shutil.which(name, path=directory)
        for directory in path.split(os.pathsep) if directory
        for name in ("python3", "python")
    )
    if bundled.is_file() and os.access(bundled, os.X_OK):
        candidates[str(bundled)] = None
    for executable in candidates:
        if not executable or not Path(executable).is_absolute() or not re.fullmatch(r"[\w ./\\:+()-]+", executable):
            continue
        binary = Path(executable)
        base = binary.parent
        if base.name.lower() in ("bin", "scripts"):
            base = base.parent
        try:
            sites = [base / "Lib" / "site-packages"]
            sites.extend((base / "lib").glob("python3.*/site-packages"))
            if any(all((site / m / "__init__.py").is_file() for m in modules) for site in sites):
                return (f' Local package files for {", ".join(modules)} found beside "{binary}". '
                        "If using these modules, prefer this absolute interpreter path over login-shell "
                        "aliases. Imports are unverified. Respect project and guide environment requirements.")
        except OSError:
            continue
    return ""


def runtime_hint(targets, *, external=False, provider=None):
    """Cache positive and negative probes for one minute, scoped to the actual PATH."""
    path = os.pathsep.join(p for p in os.get_exec_path() if os.path.isabs(p))
    tools = [("python3", "python"), ("node",)]
    if not external:
        if "ui" in targets:
            tools.append(("chromium", "chrome", "google-chrome", "msedge"))
        if set(targets) - {"ui"}:
            tools.extend([("soffice", "libreoffice"), ("pdftoppm",)])
    interval = int(time.monotonic() // 60)
    found = [name for names in tools if (name := _locate(names, path, sys.platform, interval))]
    modules = tuple(m for kind, m in (("word", "docx"), ("sheet", "openpyxl"), ("slides", "pptx"))
                    if kind in targets)
    runtime = _python_hint(path, modules, interval, Path.home()) if modules and provider == "codex" else ""
    deck_check = ""
    if "slides" in targets:
        checker = Path(__file__).with_name("slide_geometry.py").resolve()
        if checker.is_file():
            deck_check = (
                f' For PPTX use this existing read-only checker for top-level slide geometry if permitted: python -I "{checker}" '
                "<output.pptx>. It reads saved shapes and lists possible collisions, overlays and bounds errors "
                "as JSON ([] means no flags). Run alongside the build. Do not write a second checker for "
                "those checks. If unavailable, use equivalent local checks. Check groups, wrapping and "
                "chart labels separately when present. Draw backgrounds before text. "
                'Move any obscured title into the visible area. This does not render or prove visual quality.')
    return ("Local executable hints only, availability in the sandbox may differ: "
            + (", ".join(found) or "none detected") + ". Prefer existing project tools. "
            "Confirm all needed imports together before writing the generator. Reuse that environment for checks. "
            "Do not infer verification from tool availability." + runtime + deck_check)


def nested_hint(root, request):
    """Check only ancestors of paths the user named. This never selects or grants a workspace."""
    from ..infra.errors import BridgeError
    from ..infra.security import canonical, safe_path
    from .workspace import allowed_path

    if "/" not in request and "\\" not in request:
        return ""
    seen, found = set(), set()
    for token in re.findall(r"(?<![\w./:-])(?:\./)?[\w.-]+(?:/[\w.-]+)+", request.replace("\\", "/")):
        path = Path(token)
        if ".." in path.parts:
            continue
        for parent in path.parents:
            if not parent.parts or parent in seen:
                break
            seen.add(parent)
            try:
                folder = allowed_path(Path(root), parent.as_posix())
                if safe_path(folder, ".git").exists():
                    found.add(parent.as_posix())
            except (BridgeError, OSError, ValueError):
                continue
    if not found:
        return ""
    return ("\nNested Git markers on named paths, relative to the current folder: " + canonical(sorted(found))
            + ". Inspect the named paths directly. Avoid rediscovering the whole tree. Keep checks in their "
              "requested directories and sequence. Batch related cases with assertions on results and exit codes.")
