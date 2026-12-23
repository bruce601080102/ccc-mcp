"""Local Office lifecycle. Only a process started by this converter can become idle."""

import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from collections import Counter
from contextlib import suppress
from pathlib import Path

import portalocker
import psutil

IDLE = 180
KINDS = {
    "PowerPoint": "presentation",
    "Excel": "workbook",
    "Word": "document",
    "Keynote": "document",
    "Pages": "document",
    "Numbers": "document",
}


def cache():
    if sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"]) / "ccc-mcp" / "reader"
    return Path.home().resolve() / "Library" / "Caches" / "ccc-mcp" / "reader"


def audit(directory, app, before, after, *, replaced=None):
    """Keep file names on this computer only, never in a prompt or an exported report."""
    lost = []
    if before is not None and after is not None:
        lost = list((Counter(before) - Counter(after)).elements())
        if replaced and replaced in lost:
            lost.remove(replaced)

    def names(paths):
        return [Path(p).name for p in paths] if paths is not None else None

    entry = dict(
        time=time.time(),
        app=app,
        before=names(before),
        after=names(after),
        missing=names(lost),
        error="office_lost"
        if lost
        else "office_inventory"
        if before is None or after is None
        else None,
    )
    if replaced:
        entry["replaced_by"] = app
        entry["replaced"] = [replaced]
    path = directory / "documents.jsonl"
    if path.is_symlink():
        raise PermissionError
    if path.exists() and path.stat().st_size >= 1_000_000:
        path.replace(path.with_suffix(".previous"))
    with path.open("a", encoding="utf-8") as log:
        log.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry["error"]


def program(app):
    return "Microsoft " + app if app in ("Word", "PowerPoint", "Excel") else app


def identity(app):
    """Don't trust a pid after the user has closed and reopened the application."""
    for process in psutil.process_iter(["name", "create_time"]):
        if process.info["name"] == program(app):
            return [process.pid, process.info["create_time"]]


def startup_name(app, paths):
    """Only probe a lone, pathless first document. Unknown locales stay protected."""
    stems = {
        "Excel": r"Book|Workbook|活頁簿|工作簿|Classeur|Mappe|Libro|Boek|Pasta|Arbetsbok|Книга|통합 문서",
        "Word": r"Document|文件|文档|Dokument|Documento|Документ|문서|文書",
    }
    if app in stems and len(paths) == 1:
        name = unicodedata.normalize("NFKC", paths[0])
        if re.fullmatch(rf"({stems[app]}) ?1", name):
            return paths[0]


def startup_probe(app):
    # Never return cell or document contents to the caller. Only a pristine
    # single-cell used range or Word's mandatory final paragraph is empty.
    if app == "Excel":
        empty = """if (count of sheets of initialDoc) is 1 and (count of worksheets of initialDoc) is 1 then
set sh to worksheet 1 of initialDoc
set rg to used range of sh
if (count of shapes of sh) is 0 and (count of cells of rg) is 1 and (first row index of rg) is 1 and (first column index of rg) is 1 then
if (formula of rg) is "" and (value of rg) is "" then set proof to proof & "empty "
end if
end if"""
    else:
        empty = """if (count of shapes of initialDoc) is 0 and (count of inline shapes of initialDoc) is 0 then
if (end of content of text object of initialDoc) is 1 and (content of text object of initialDoc) is return then set proof to proof & "empty "
end if"""
    kind = KINDS[app]
    return f"""set proof to ""
try
if (count of {kind}s) is 1 then
set initialDoc to {kind} 1
if my samePath(name of initialDoc, item 3 of argv) and my samePath(full name of initialDoc, item 3 of argv) then
if (path of initialDoc) is "" then set proof to "pathless "
if (saved of initialDoc) is true then
set proof to proof & "saved "
{empty}
end if
end if
end if
end try"""


def mac_script(app, operation):
    kind = KINDS[app]
    apple = app in ("Keynote", "Numbers", "Pages")
    path = "POSIX path of (file of candidate)" if apple else "my localPath(full name of candidate)"
    # Word normally reports a colon-separated HFS name. Avoid coercing an
    # already POSIX name or a relative (unsaved) document into an alias.
    path_handler = """on localPath(v)
if v is missing value then return missing value
set p to v as text
if p does not start with "/" and p contains ":" then set p to POSIX path of p
return p
end localPath"""
    tell = f'tell application "{program(app)}"'
    running = f'if application "{program(app)}" is running then'
    if operation == "reopen":
        return f"""{running}
{tell}
if (count of {kind}s) is 0 then make new {kind}
end tell
end if"""
    if operation == "quit":
        return f"""{running}
{tell}
if (count of {kind}s) is 0 then quit
end tell
end if"""
    if operation == "list":
        return f"""{path_handler}
set paths to "0" & (ASCII character 30)
{running}
{tell}
set paths to ((count of {kind}s) as text) & (ASCII character 30)
repeat with candidate in (get every {kind})
try
set docPath to {path}
if docPath is missing value or docPath is "" then error
on error
set docPath to "?" & (name of candidate as text)
end try
set paths to paths & docPath & (ASCII character 30)
end repeat
end tell
end if
return paths"""
    # Re-enumerate *after* export. A cached reference can resolve differently
    # once Office has reordered its windows. Never fall back to the active file.
    locate = f"""set matchesFound to 0
repeat with candidate in (get every {kind})
set docPath to missing value
try
set docPath to {path}
end try
if my samePath(docPath, sourcePath) then
set matchesFound to matchesFound + 1
set copyRef to contents of candidate
end if
end repeat"""
    verify = path.replace("candidate", "copyRef")
    verify = f'if not my samePath(({verify}), sourcePath) then error "Copy changed"'
    compare = (
        path_handler
        + """
on samePath(a, b)
if a is missing value then return false
return (id of (a as text)) is (id of (b as text))
end samePath"""
    )
    if operation == "close":
        saved = "" if apple else 'if (saved of copyRef) is not true then return "modified"'
        return f"""{compare}
on run argv
set sourcePath to item 1 of argv
{running}
{tell}
{locate}
if matchesFound is 1 then
{saved}
{verify}
close copyRef saving no
else if matchesFound is not 0 then
error "Ambiguous export copy"
end if
end tell
end if
end run"""
    export = {
        "PowerPoint": "save copyRef in targetFile as save as PDF",
        "Word": "save as copyRef file name targetPath file format format PDF",
        "Excel": "save workbook as copyRef filename targetPath file format PDF file format",
    }.get(app, "export copyRef to targetFile as PDF")
    probe = operation == "export_startup"
    return f"""{compare}
on run argv
set sourcePath to item 1 of argv
set sourceFile to POSIX file sourcePath as alias
set targetPath to item 2 of argv
set targetFile to POSIX file targetPath
{tell}
with timeout of 12 seconds
{startup_probe(app) if probe else ""}
open sourceFile
repeat 20 times
{locate}
if matchesFound is 1 then exit repeat
delay 0.1
end repeat
if matchesFound is not 1 then error "Cannot identify private copy"
{f'if (count of {kind}s) is 1 then set proof to proof & "replaced"' if probe else ""}
{verify}
{export}
{"return proof" if probe else ""}
end timeout
end tell
end run"""


def mac_call(app, operation, *args, timeout=8):
    if operation == "close":
        # Leave time for one more full-path lookup if Office was busy.
        timeout = min(3, timeout)
    return subprocess.check_output(
        ["/usr/bin/osascript", "-e", mac_script(app, operation), *map(str, args)],
        text=True,
        stderr=subprocess.PIPE,
        timeout=timeout,
    ).rstrip("\n")


def inventory(app):
    process = identity(app)
    if not process:
        return []
    # In background Word can still count its windows but temporarily return
    # missing value for "every document" when a different window closes.
    for attempt in range(3):
        if attempt:
            time.sleep(0.15)
        total, *parts = mac_call(app, "list").split("\x1e")
        paths = [p for p in parts if p and not p.endswith("missing value")]
        if total == str(len(paths)):
            return paths
    if app == "Word" and identity(app) == process:
        # Read-only corroboration, never a reference for Close or Save.
        try:
            opened = sorted(
                {
                    f.path
                    for f in psutil.Process(process[0]).open_files()
                    if Path(f.path).suffix.lower() in (".doc", ".docx", ".docm", ".rtf")
                    and not Path(f.path).name.startswith("~$")
                }
            )
            if total == str(len(opened)) and set(paths).issubset(opened):
                return opened
        except psutil.Error:
            pass
    raise OSError("office_inventory")


def path_key(value):
    """Keep case and the whole path. Never match by basename or follow a symlink."""
    path = unicodedata.normalize("NFC", str(value))
    if path.startswith(("/private/tmp/", "/private/var/", "/private/etc/")):
        path = path[len("/private") :]
    return path


def copy_paths(paths, source):
    return [p for p in paths if path_key(p) == path_key(source)]


def busy(exc):
    detail = str(getattr(exc, "stderr", "") or exc).lower()
    return isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)) or any(
        x in detail for x in ("-1712", "-1718", "-600)", "timed out", "busy", "逾時")
    )


def close_and_check(app, source, started, known=()):
    """Only target the private path. A failed close must retry Close, not just List."""
    target = source
    matches = copy_paths(known, source)
    if len(matches) > 1:
        return known, "office_copy"
    if matches:
        target = matches[0]
    waiting = False
    after = None
    for attempt in range(2):
        if attempt:
            time.sleep(0.3)
        current = identity(app)
        if started and current and current != started:
            return None, "office_inventory"
        try:
            if current and mac_call(app, "close", target) == "modified":
                return inventory(app), "office_open"
        except (OSError, subprocess.SubprocessError) as exc:
            waiting |= busy(exc)
        try:
            after = inventory(app)
        except (OSError, subprocess.SubprocessError) as exc:
            waiting |= busy(exc)
            after = None
            continue
        matches = copy_paths(after, source)
        if not matches:
            return after, None
        if len(matches) > 1:
            return after, "office_copy"
        # Reuse the exact spelling Office reported, after comparing its full path.
        target = matches[0]
    if after is not None:
        return after, "office_open"
    return None, "office_busy" if waiting else "office_inventory"


def read_state(path):
    try:
        if not path.is_symlink():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except (OSError, ValueError):
        pass
    return {}


def retire(app, directory, *, force=False, now=None):
    """Called under the same lock as export. Return time until the next check."""
    path = directory / (app + ".json")
    state = read_state(path)
    if not state:
        return 0
    left = state.get("until", 0) - (time.time() if now is None else now)
    if left > 0 and not force:
        return min(left, IDLE)
    # Excel may take several seconds to answer under load. Do not forget
    # ownership before it answers. Recheck process and open documents on retry.
    for attempt in range(2):
        if not state.get("process") or state["process"] != identity(app):
            break
        try:
            mac_call(app, "quit")
            break
        except subprocess.TimeoutExpired:
            if attempt:
                raise
            time.sleep(0.2)
    path.unlink(missing_ok=True)
    return 0


def keep(app, directory, started, failed):
    path = directory / (app + ".json")
    state = read_state(path)
    current = identity(app)
    if not current or (started and started != current):
        return
    if started and state.get("process") != current:
        return
    if path.is_symlink():
        raise PermissionError
    path.write_text(json.dumps(dict(process=current, until=time.time() + IDLE)), encoding="utf-8")
    if failed:
        retire(app, directory, force=True)
        return
    if not started or not state:
        try:
            subprocess.Popen(
                [sys.executable, "-P", "-m", "ccc_mcp.adapters.reader_office", app],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=directory,
                start_new_session=True,
            )
        except OSError:
            retire(app, directory, force=True)


def shutdown():
    if sys.platform not in ("darwin", "win32"):
        return
    directory = cache()
    if not directory.is_dir() or directory.resolve() != directory:
        return
    with suppress(OSError, portalocker.exceptions.LockException):
        with portalocker.Lock(directory / ".export.lock", timeout=20):
            for app in KINDS:
                with suppress(OSError, subprocess.SubprocessError):
                    if sys.platform == "win32":
                        from . import reader_windows

                        if (directory / (app + ".json")).exists():
                            reader_windows.signal(app, directory, "stop")
                    else:
                        retire(app, directory, force=True)


def watch(app):
    directory = cache()
    while True:
        with portalocker.Lock(directory / ".export.lock", timeout=65):
            delay = retire(app, directory)
        if not delay:
            return
        time.sleep(delay)


if __name__ == "__main__" and sys.argv[1] in KINDS:
    watch(sys.argv[1])
