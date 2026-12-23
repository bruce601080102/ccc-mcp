"""Keep one private COM reference between conversions. No network or user-supplied commands."""

import os
import secrets
import subprocess
import sys
import time
from contextlib import contextmanager, suppress
from pathlib import Path

import psutil

from . import reader_office as lifecycle
from .reader_export import OFFICE, RenderError, validate


@contextmanager
def application(app):
    import win32com.client

    # PowerPoint can reuse an existing process even with DispatchEx. It may
    # not yet be registered in the running object table during startup.
    shared = app == "PowerPoint" and any(
        (p.info["name"] or "").lower() == "powerpnt.exe" for p in psutil.process_iter(["name"])
    )
    office = win32com.client.DispatchEx(app + ".Application")
    group = {"PowerPoint": "Presentations", "Word": "Documents", "Excel": "Workbooks"}[app]
    docs = getattr(office, group)
    shared = shared or bool(docs.Count)
    try:
        yield office, docs
    finally:
        if not shared and not docs.Count:
            office.Quit()


def export_copy(app, office, docs, source, output, directory):
    before = [d.FullName for d in docs]
    if any(Path(name) == source for name in before):
        raise RenderError("office_copy")
    security = office.AutomationSecurity
    alerts = office.DisplayAlerts
    doc = None
    mismatch = False
    try:
        office.AutomationSecurity = 3
        if app == "PowerPoint":
            doc = docs.Open(str(source), ReadOnly=True, WithWindow=False)
        elif app == "Excel":
            office.DisplayAlerts = False
            doc = docs.Open(str(source), UpdateLinks=0, ReadOnly=True)
        else:
            office.DisplayAlerts = 0
            doc = docs.Open(str(source), ReadOnly=True, AddToRecentFiles=False, Visible=False)
        if Path(doc.FullName) != source:
            raise RenderError("office_copy")
        if app == "PowerPoint":
            doc.SaveCopyAs(str(output), 32)
        elif app == "Excel":
            doc.ExportAsFixedFormat(0, str(output))
        else:
            doc.ExportAsFixedFormat(str(output), 17)
    finally:
        try:
            if doc is not None:
                mismatch = Path(doc.FullName) != source
                if not mismatch:
                    doc.Close() if app == "PowerPoint" else doc.Close(False)
        finally:
            office.AutomationSecurity = security
            office.DisplayAlerts = alerts
            after = [d.FullName for d in docs]
            error = lifecycle.audit(directory, app, before, after)
            if error or mismatch or any(Path(name) == source for name in after):
                raise RenderError(error or "office_copy")


def signal(app, directory, request):
    import win32event

    job = directory / (app + ".job")
    tmp = job.with_suffix(".tmp")
    tmp.write_text(request, encoding="ascii")
    os.replace(tmp, job)
    # Local, per-converter auto-reset event. The event carries no data.
    state = lifecycle.read_state(directory / (app + ".json"))
    if state.get("event"):
        import pywintypes

        try:
            handle = win32event.OpenEvent(2, False, state["event"])
            win32event.SetEvent(handle)
            return True
        except pywintypes.error:
            pass
    return False


def process(app, directory, cancelled):
    token = secrets.token_hex(16)
    answer = directory / (app + ".reply")
    answer.unlink(missing_ok=True)
    child = None
    if not signal(app, directory, token):
        child = subprocess.Popen(
            [sys.executable, "-P", "-m", "ccc_mcp.adapters.reader_windows", app],
            cwd=directory,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    end = time.monotonic() + 18
    exited = False
    try:
        while time.monotonic() < end:
            if cancelled():
                raise RenderError("stopped")
            if answer.exists():
                key, _, status = answer.read_text(encoding="ascii").partition(" ")
                if key == token:
                    if status != "ok":
                        raise RenderError(status)
                    return
            if child and child.poll() is not None and not answer.exists():
                if exited:
                    raise RenderError("office_export")
                exited = True
            time.sleep(0.06)
        raise RenderError("office_timeout")
    except BaseException:
        signal(app, directory, "stop")
        stop_at = time.monotonic() + 3
        while time.monotonic() < stop_at and (directory / (app + ".json")).exists():
            time.sleep(0.06)
        raise


def serve(app):
    import json

    import win32event

    directory = lifecycle.cache()
    suffix = next(k for k, v in OFFICE.items() if v == app)
    source = directory / ("ccc-reader-" + suffix[1:] + suffix)
    job = directory / (app + ".job")
    name = "Local\\ccc-reader-" + secrets.token_hex(16)
    wake = win32event.CreateEvent(None, False, False, name)
    state = directory / (app + ".json")
    state.write_text(json.dumps({"event": name}), encoding="utf-8")
    try:
        with application(app) as (office, docs):
            while True:
                key = job.read_text(encoding="ascii")
                if key == "stop":
                    break
                status = "ok"
                try:
                    if source.is_symlink() or source.with_suffix(".pdf").is_symlink():
                        raise RenderError("office_copy")
                    validate(source)
                    export_copy(app, office, docs, source, source.with_suffix(".pdf"), directory)
                except RenderError as exc:
                    status = str(exc)
                except Exception:
                    status = "office_export"
                reply = directory / (app + ".reply")
                tmp = reply.with_suffix(".result")
                tmp.write_text(key + " " + status, encoding="ascii")
                os.replace(tmp, reply)
                if (
                    status != "ok"
                    or win32event.WaitForSingleObject(wake, lifecycle.IDLE * 1000)
                    != win32event.WAIT_OBJECT_0
                ):
                    break
    finally:
        if lifecycle.read_state(state).get("event") == name:
            state.unlink(missing_ok=True)


if __name__ == "__main__" and sys.argv[1] in OFFICE.values():
    with suppress(OSError):
        serve(sys.argv[1])
