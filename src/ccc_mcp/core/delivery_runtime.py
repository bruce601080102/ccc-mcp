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


def runtime_hint(targets, *, external=False, provider=None, artwork=False, material=False, request="", skill_body=""):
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
    if provider == "claude" and set(targets) & {"sheet", "pdf"}:
        # Only inspect installation metadata; never import code from a workspace.
        packages = (("openpyxl",) if "sheet" in targets else ()) + (
            ("reportlab", "pypdf") if "pdf" in targets else ())
        runtime = _python_hint(path, packages, interval, Path.home())
        if "sheet" in targets and "@oai/artifact-tool" in skill_body:
            node = Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node"
            executable = node / ("node.exe" if os.name == "nt" else "bin/node")
            if (executable.is_file() and (node / "node_modules/@oai/artifact-tool/package.json").is_file()
                    and re.fullmatch(r"[\w ./\\:+()-]+", str(node))):
                runtime = (f' For guides requiring @oai/artifact-tool, node and node_modules are under "{node}".'
                            " Batch required reference reads. columnWidth is character units, columnWidthPx pixels. "
                            "Preserve exact labels. chart.setPosition takes two cell addresses.")
                helper = Path(__file__).with_name("sheet_fit.py")
                if (os.name != "nt" and helper.is_file() and re.search(r"列印|打印|\bprint", request, re.I)
                        and re.fullmatch(r"[\w ./\\:+()-]+", str(helper))):
                    runtime += (f' If page setup is missing from the documented API and one page per worksheet '
                                f'is requested for a new XLSX, use this provided binary filter: python -I "{helper}" '
                                '< draft.xlsx > new.xlsx (distinct paths, POSIX shell). Sets fit flags only. '
                                'No need to probe for pageLayout.')
    if "sheet" in targets:
        runtime += (" Verify saved chart anchors clear all populated cells with a gutter. When one printed page "
                    "is requested, include entire charts in print bounds, set fitToPage and fit width/height "
                    "to 1. Check in the build call (XML namespaces may omit prefixes). This is not render evidence.")
    if "pdf" in targets:
        if (provider == "claude" and sys.platform == "darwin" and re.search(r"[一-鿿]", request)
                and Path("/System/Library/Fonts/STHeiti Light.ttc").is_file()):
            runtime += (" Local CJK fallback for ReportLab TTFont: /System/Library/Fonts/STHeiti Light.ttc, "
                        "subfontIndex=0. Check glyph coverage in the build, not separate font probes.")
        runtime += " Check label clearance, including wrapped lines and footer bounds."
        helper = Path(__file__).with_name("pdf_geometry.py")
        if ("pypdf" in runtime and helper.is_file() and re.fullmatch(r"[\w ./\\:+()-]+", str(helper))):
            runtime += (f' Batch source check: with that interpreter run -I "{helper}" file.pdf. '
                        'Keep long divider lines clear of text. Review crossings and punctuation stranded on its own line. '
                        'This does not render or prove visual quality.')
        runtime += (" Verify searchable text and page count in the build call. Use a Unicode font with "
                    "matching glyphs and text mapping for the requested language.")
    if provider == "claude" and set(targets) in ({"sheet"}, {"pdf"}) and runtime:
        return ("Local hints only, imports unverified. Honor project tools and required guides first. "
                "Keep named output paths. Verify in one pass with the build." + runtime)
    deck_check = ""
    if "slides" in targets:
        checker = Path(__file__).with_name("slide_geometry.py").resolve()
        if checker.is_file():
            flags = " --artwork --material" if material else " --artwork" if artwork else ""
            deck_check = (
                f' For PPTX use this existing read-only checker for top-level slide geometry if permitted: python -I "{checker}" '
                f"<output.pptx>{flags}. It reads saved shapes and lists possible collisions, overlays, repeated text or columns, tight captions, low text contrast and bounds errors "
                "as JSON ([] means no flags). Run alongside the build. Do not write a second checker for "
                "those checks. For possible_orphan widen the box or trim copy to keep the last word together. "
                "Shorten tight labels, increase flagged contrast and fix unintended panel "
                "overflow (below_pt) or decoration touching the edge (check_panel_edge.overlap_pt). "
                "For move_together, raise both shape IDs by up_pt points, then recheck. "
                "If unavailable, use equivalent local checks. Check groups, wrapping and "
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
    return ("\nNested Git roots relative to cwd: " + canonical(sorted(found))
            + ". Read named sources directly together. Keep requested order and directories. "
              "Run each stage check after its edit. Python bytecode disabled by default. "
              "Batch related checks, exit assertions and final Git status.")


def illustration_hint(*, material=False):
    """A maker-only local primitive, not a project dependency or a remote tool."""
    helper = Path(__file__).with_name("slide_art.py").resolve()
    if not helper.is_file():
        return ""
    if material:
        return (" For editable vector art only, optional curve helper scene in " + str(helper)
                + ". Keep machine paths out of deliverables.")
    return (
        " For inline python-pptx you can draw editable curves. In the build run: import runpy; "
        f"scene = runpy.run_path({str(helper)!r})['scene']. "
        "Syntax: scene(slide, left_inches, top_inches, width_inches, height_inches, "
        "[('134A43','M5 80 C20 55 55 40 94 5 Q70 55 5 80 Z')]). "
        "Use (hex, path) for filled silhouettes and (hex, path, stroke_pt) for unfilled ink lines. "
        "On a 0..100 square use absolute M L Q C Z. Group fine detail strokes with multiple M commands. "
        "Use portable native freeforms in saved scripts. Never save local paths."
    )


def draft_hint():
    """Do not probe by running programs or ask a local maker to install tools."""
    path = os.pathsep.join(p for p in os.get_exec_path() if os.path.isabs(p))
    office = _locate(("soffice", "libreoffice"), path, sys.platform, int(time.monotonic() // 60))
    if not office or not shutil.which("pdftoppm", path=path):
        return ""
    fonts = ""
    if sys.platform == "darwin" and not os.environ.get("FONTCONFIG_FILE"):
        fonts = (
            " For this Mac preview only, put fonts.conf in scratch containing "
            "<fontconfig><dir>/System/Library/Fonts</dir><dir>/Library/Fonts</dir>"
            "<dir>/Applications/Microsoft PowerPoint.app/Contents/Resources/DFonts</dir>"
            "<cachedir prefix='xdg'>fontconfig</cachedir></fontconfig>. Prefix only the conversion "
            "command with FONTCONFIG_FILE=<absolute scratch>/fonts.conf XDG_CACHE_HOME=<absolute scratch>.")
    return (
        fonts + f" Draft proof: {office} --headless with a fresh -env:UserInstallation=file:///... profile "
        "in workspace scratch, then pdftoppm -scale-to 960 -png. View each page image. Fix label collisions, "
        "stray characters and weak illustrations. Clean up your scratch files. If images are unreadable or "
        "fonts missing, report pending. Never retry, install or change the environment."
    )


def named_paths(request):
    # Exclude tokens embedded in URLs, absolute paths, parent paths or shell expressions.
    names = re.findall(
        r"(?<![a-z0-9_./:@$~-])(?:\./)?[a-z0-9_][a-z0-9_./-]*\."
        r"(?:py|rb|go|js|ts|cs|java|rs|cpp|sql|csv|tsv|json|jsonl|xml|yaml|toml)(?=\.(?:\s|$)|(?![a-z0-9_./-]))",
        request.replace("\\", "/"), re.I | re.ASCII)
    return list(dict.fromkeys(names))[:8]


def file_operation(request):
    """Recognise explicit file work even if the person hasn't said 'offline'."""
    return bool(named_paths(request) and re.search(
        r"修改|修正|修復|修好|新增|實作|完成|更新|改寫|寫入|寫一(?:個|份|支)|撰寫|轉成|轉換|產生|建立|調整|重構|补充|实现|修复|转换|创建|重构"
        r"|\b(?:edit|update|change|fix|create|write|implement|refactor|convert|transform|repair|add)\b",
        request, re.I))


def local_files_hint(root, request, encodings=None):
    """Use only file metadata for explicitly named local inputs and outputs."""
    from ..infra.errors import BridgeError
    from ..infra.security import canonical
    from .workspace import allowed_path

    present, absent = [], []
    for name in named_paths(request):
        try:
            file = allowed_path(Path(root), name)
            if file.is_file():
                present.append(name)
            elif file.parent.is_dir() and not file.exists():
                absent.append(name)
        except (BridgeError, OSError, ValueError):
            continue
    if not present and not absent:
        return ""
    encodings = encodings or {}
    inputs = {n: encodings.get(Path(n).as_posix()) or "present" for n in present}
    hint = "\nAt start: " + canonical(dict(existing=inputs, absent=absent))
    if absent and not present:
        hint += ". Prefer direct creation. Honor requested checks."
    elif absent and all(name.lower().endswith((".csv", ".tsv", ".json", ".jsonl")) for name in present):
        hint += (". For privacy, prefer one local call to read, convert and verify the saved data. "
                 "Avoid extra Read or printing raw rows. Apply only requested constraints, preserve all other values.")
    return hint
