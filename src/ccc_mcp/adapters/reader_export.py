"""Render private copies, never an open user document. Use at most one alternate application."""

import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
import zlib
from contextlib import contextmanager
from pathlib import Path
from xml.etree import ElementTree as ET

import portalocker

from ..infra.errors import AgentProcessError, AgentTimeout, BridgeError
from .agents.base import run_process

APPLE = {".key": "Keynote", ".pages": "Pages", ".numbers": "Numbers"}
OFFICE = {".pptx": "PowerPoint", ".docx": "Word", ".xlsx": "Excel"}
LIMIT = 100 * 1024 * 1024


class RenderError(Exception):
    pass


class OfficeNotReady(RenderError):
    """Busy at the initial document inventory only. Export has not been attempted."""

    def __init__(self, process):
        super().__init__("office_busy")
        self.process = process


def validate(path):
    if path.stat().st_size > LIMIT:
        raise RenderError("document_size")
    if path.suffix.lower() == ".pdf":
        return
    try:
        with zipfile.ZipFile(path) as archive:
            if sum(i.file_size for i in archive.infolist()) > LIMIT * 3:
                raise RenderError("document_size")
            for name in archive.namelist():
                # Normal clickable hyperlinks are fine. Never refresh external data,
                # embedded macros, templates or remote images during unattended export.
                if (
                    name.lower().endswith(("vbaproject.bin", "connections.xml"))
                    or "/externalLinks/" in name
                ):
                    raise RenderError("document_links")
                if name.endswith(".rels"):
                    for rel in ET.fromstring(archive.read(name)):
                        if rel.get("TargetMode") == "External" and not rel.get("Type", "").endswith(
                            "/hyperlink"
                        ):
                            raise RenderError("document_links")
            validate_package(archive, path.suffix.lower())
    except (
        zipfile.BadZipFile,
        zlib.error,
        ET.ParseError,
        RuntimeError,
        KeyError,
        EOFError,
        ValueError,
    ) as exc:
        raise RenderError("document_corrupt") from exc


def validate_package(archive, suffix):
    names = set(archive.namelist())
    if len(names) != len(archive.infolist()) or archive.testzip() is not None:
        raise RenderError("document_corrupt")
    if suffix in APPLE:
        # iWork stores the document in framed Snappy blocks, not in the preview.
        content = archive.read("Index/Document.iwa")
        if (
            len(content) < 5
            or content[0] != 0
            or not 0 < int.from_bytes(content[1:4], "little") <= len(content) - 4
            or not any(x.startswith("Metadata/") for x in names)
        ):
            raise RenderError("document_corrupt")
        return
    main, tag, prefix = {
        ".docx": ("word/document.xml", "document", None),
        ".pptx": ("ppt/presentation.xml", "presentation", "ppt/slides/slide"),
        ".xlsx": ("xl/workbook.xml", "workbook", "xl/worksheets/sheet"),
    }[suffix]
    for name, expected in [
        ("[Content_Types].xml", "Types"),
        ("_rels/.rels", "Relationships"),
        (main, tag),
    ]:
        if ET.fromstring(archive.read(name)).tag.split("}")[-1] != expected:
            raise RenderError("document_corrupt")
    if prefix and not any(n.startswith(prefix) and n.endswith(".xml") for n in names):
        raise RenderError("document_corrupt")


def candidates(suffix):
    if suffix in APPLE:
        if sys.platform == "darwin" and Path("/Applications", APPLE[suffix] + ".app").is_dir():
            yield APPLE[suffix], None
        return
    app = OFFICE[suffix]
    if sys.platform == "darwin":
        if Path("/Applications", "Microsoft " + app + ".app").is_dir():
            yield app, None
        if suffix == ".pptx" and Path("/Applications/Keynote.app").is_dir():
            yield "Keynote", None
    elif sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, app + r".Application\CLSID"):
                yield app, None
        except FileNotFoundError:
            pass
    lo = shutil.which("soffice") or shutil.which("libreoffice")
    for location in [
        Path("/Applications/LibreOffice.app/Contents/MacOS/soffice"),
        *(
            Path(os.environ[x]) / "LibreOffice/program/soffice.exe"
            for x in ("ProgramFiles", "ProgramFiles(x86)")
            if x in os.environ
        ),
    ]:
        if not lo and location.is_file():
            lo = str(location)
    if lo:
        yield "LibreOffice", lo


def mac_ready(app, source, cache, started):
    from . import reader_office as office

    try:
        before = office.inventory(app)
    except (OSError, subprocess.SubprocessError) as exc:
        # An earlier interrupted export may have left a window even if the
        # staging file was already unlinked. Don't open anything on uncertainty.
        if app not in OFFICE.values() or "-1743" in str(getattr(exc, "stderr", "")):
            office.audit(cache, app, None, None)
            raise RenderError(
                "office_permission"
                if "-1743" in str(getattr(exc, "stderr", ""))
                else "office_inventory"
            ) from exc
        after, reason = office.close_and_check(app, source, started)
        office.audit(cache, app, None, after)
        if reason == "office_open":
            raise RenderError(reason) from exc
        if office.busy(exc) and reason in (None, "office_busy"):
            raise OfficeNotReady(started) from exc
        raise RenderError(reason or "office_inventory") from exc
    matches = office.copy_paths(before, source)
    if not matches:
        return before
    if app not in OFFICE.values():
        raise RenderError("office_copy")
    after, reason = office.close_and_check(app, source, started, before)
    # The old staging window isn't a user document. All other paths must survive.
    error = office.audit(cache, app, [p for p in before if p not in matches], after)
    if reason or error:
        raise RenderError(error if error == "office_lost" else reason or error)
    return after


def mac_convert(app, source, out, cancelled):
    from . import reader_office as office

    cache = mac_cache()
    started = office.identity(app)
    before = mac_ready(app, source, cache, started)
    starter = office.startup_name(app, before) if started else None
    replaced = None
    exported = False
    try:
        script = office.mac_script(app, "export_startup" if starter else "export")
        argv = ["/usr/bin/osascript", "-e", script, str(source), str(out)]
        if starter:
            argv.append(starter)
        result = run_process(argv, source.parent, "", 38, cancelled, env=os.environ.copy())
        if starter and result and result[0].strip() == "pathless saved empty replaced":
            replaced = starter
        exported = True
    finally:
        # One close path for success, errors and cancellation. The export script
        # never closes anything, even if the OS interrupts its final command.
        after, reason = office.close_and_check(app, source, started)
        if replaced and (after is None or replaced in after or office.identity(app) != started):
            replaced = None
        if replaced and not after and not reason:
            # Office itself discarded its empty startup window. Never create a
            # second window if the user opened another document in the meantime.
            try:
                office.mac_call(app, "reopen")
                after = office.inventory(app)
            except (OSError, subprocess.SubprocessError):
                after = None
        error = office.audit(cache, app, before, after, replaced=replaced)
        if error != "office_lost":
            error = reason or error
        if not error:
            office.keep(app, cache, started, failed=not exported or cancelled())
        else:
            raise RenderError(error)


def convert(app, exe, source, out, cancelled):
    folder = source.parent
    env = os.environ.copy()
    if app == "LibreOffice":
        profile = folder / "profile"
        argv = [
            exe,
            "-env:UserInstallation=" + profile.as_uri(),
            "--headless",
            "--norestore",
            "--convert-to",
            "pdf",
            "--outdir",
            str(folder),
            str(source),
        ]
        if sys.platform == "darwin" and not env.get("FONTCONFIG_FILE"):
            fonts = [
                "/System/Library/Fonts",
                "/Library/Fonts",
                "/Applications/Microsoft PowerPoint.app/Contents/Resources/DFonts",
            ]
            config = folder / "fonts.conf"
            config.write_text(
                "<fontconfig>"
                + "".join(f"<dir>{f}</dir>" for f in fonts)
                + '<cachedir prefix="xdg">fontconfig</cachedir></fontconfig>',
                encoding="utf8",
            )
            env.update(
                FONTCONFIG_FILE=str(config),
                SAL_FONTPATH=";".join(fonts),
                XDG_CACHE_HOME=str(folder),
            )
    elif sys.platform == "win32":
        from . import reader_windows

        return reader_windows.process(app, folder, cancelled)
    else:
        return mac_convert(app, source, out, cancelled)
    # Building a private font cache on a busy Mac can take longer than the export.
    # Give one headless conversion the desktop export budget, still cancellable.
    run_process(argv, folder, "", 38 if sys.platform == "darwin" else 18, cancelled, env=env)


def mac_folder():
    return (
        Path.home().resolve()
        / "Library"
        / "Group Containers"
        / "UBF8T346G9.Office"
        / "ccc-mcp-render"
    )


def mac_cache():
    from .reader_office import cache

    return cache()


@contextmanager
def queued_export(lock, cancelled):
    """Serialize Office across workers. Waiting is cancellable and outside the conversion timeout."""
    end = time.monotonic() + 540
    while not cancelled():
        guard = portalocker.Lock(lock, timeout=.5, check_interval=.1)
        try:
            guard.acquire()
        except portalocker.exceptions.LockException:
            if time.monotonic() >= end:
                raise RenderError("timeout") from None
            continue
        try:
            yield
        finally:
            guard.release()
        return
    raise RenderError("stopped")


@contextmanager
def staging(app, suffix, original, cancelled):
    """Mac desktop apps remember access to paths. Never give them a random folder per sheet."""
    if sys.platform not in ("darwin", "win32") or app == "LibreOffice":
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            yield Path(d).resolve() / ("ccc-reader" + suffix)
        return
    cache = mac_cache()
    folder = mac_folder() if sys.platform == "darwin" and app in OFFICE.values() else cache
    for directory in (cache, folder):
        if directory.resolve() != directory:
            raise RenderError("document_render")
        directory.mkdir(parents=True, mode=0o700, exist_ok=True)
        if sys.platform == "win32":
            continue
        if directory.stat().st_uid != os.getuid():
            raise RenderError("document_render")
        directory.chmod(0o700)
    lock = cache / ".export.lock"
    if lock.is_symlink():
        raise RenderError("document_render")
    source = folder / ("ccc-reader-" + suffix[1:] + suffix)
    out = source.with_suffix(".pdf")
    if original.resolve() in (source, out):
        raise RenderError("document_render")
    try:
        with queued_export(lock, cancelled):
            if cancelled():
                raise RenderError("stopped")
            if source.is_symlink() or out.is_symlink():
                raise RenderError("office_copy")
            if source.exists():
                if sys.platform == "win32":
                    raise RenderError("office_copy")
                from . import reader_office

                mac_ready(app, source, cache, reader_office.identity(app))
            # A killed worker may have left an earlier PDF. Never attribute that to a new job.
            for f in (source, out):
                f.unlink(missing_ok=True)
            try:
                yield source
            finally:
                source.unlink(missing_ok=True)
                out.unlink(missing_ok=True)
    except portalocker.exceptions.LockException as exc:
        raise RenderError("document_render") from exc


def _ready_again(app, process, cancelled):
    from . import reader_office as office

    if not process or office.identity(app) != process:
        return False
    for _ in range(5):
        if cancelled():
            raise RenderError("stopped")
        time.sleep(.2)
    try:
        return (not cancelled() and office.identity(app) == process and office.inventory(app) == []
                and office.identity(app) == process)
    except (OSError, subprocess.SubprocessError):
        return False


def export(path, cancelled, *, prepare=shutil.copyfile, unavailable=None):
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return "PDF", path.read_bytes()
    choices = list(candidates(suffix))
    if unavailable is not None:
        choices = [(app, exe) for app, exe in choices if app not in unavailable]
    # Keynote may silently omit native PowerPoint charts. Prefer Impress for those decks.
    if suffix == ".pptx" and ("Keynote", None) in choices:
        with zipfile.ZipFile(path) as book:
            if any("/charts/" in name for name in book.namelist()):
                choices.append(choices.pop(choices.index(("Keynote", None))))
    pending = choices[:2]
    retried = False
    while pending:
        app, exe = pending.pop(0)
        if cancelled():
            raise RenderError("stopped")
        try:
            with staging(app, suffix, path, cancelled) as source:
                prepare(path, source)
                out = source.with_suffix(".pdf")
                convert(app, exe, source, out, cancelled)
                if cancelled():
                    raise RenderError("stopped")
                if out.is_file() and not out.is_symlink() and out.stat().st_size <= LIMIT:
                    pdf = out.read_bytes()
                    if pdf.startswith(b"%PDF-"):
                        return app, pdf
        except OfficeNotReady as busy:
            # Never retry an open, export or cleanup failure. Release the staging lock
            # before probing and require the same app to respond with no open files.
            if retried or app not in OFFICE.values() or not _ready_again(app, busy.process, cancelled):
                raise
            retried = True
            pending.insert(0, (app, exe))
            continue
        except (OSError, BridgeError, TimeoutError) as exc:
            if cancelled():
                raise RenderError("stopped") from None
            if app in OFFICE.values():
                if unavailable is not None:
                    unavailable.add(app)
                diagnostic = str(exc).lower()
                if isinstance(exc, (AgentTimeout, TimeoutError)) or any(
                    s in diagnostic for s in ("-1712", "timed out", "逾時", "timeout")
                ):
                    raise RenderError("office_timeout") from exc
                if isinstance(exc, PermissionError) or any(
                    s in diagnostic
                    for s in (
                        "-1743",
                        "-54)",
                        "-5000",
                        "0x80070005",
                        "access denied",
                        "-2147024891",
                        "permission",
                        "not authorized",
                        "權限",
                        "授權",
                        "存取",
                        "access is denied",
                    )
                ):
                    raise RenderError("office_permission") from exc
                if sys.platform == "darwin" and isinstance(exc, AgentProcessError):
                    # After an interrupted export PowerPoint can reject even a fresh,
                    # validated copy at Open. Do not restart the user's app, remove
                    # locks or use Keynote (which can omit native charts).
                    if app == "PowerPoint" and "(-9074)" in diagnostic and pending:
                        impress = [item for item in choices if item[0] == "LibreOffice"]
                        if impress:
                            validate(path)
                            pending = impress[:1]
                            continue
                    raise RenderError("office_export") from exc
        if sys.platform == "darwin" and app in OFFICE.values():
            raise RenderError("office_export")
        if unavailable is not None and sys.platform == "darwin" and app != "LibreOffice":
            unavailable.add(app)
    if not choices:
        raise RenderError("apple_missing" if suffix in APPLE else "office_missing")
    raise RenderError("document_render")
