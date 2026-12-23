"""Private browser evidence. A project grant is required only to export a copy."""
import hashlib
import os
import re
import secrets
import shutil
from pathlib import Path

from ..infra.errors import BridgeError

KEEP = 10


def remove_history(conn, project, keys=None):
    """Drop the calls and reports together, returning only their own picture directories."""
    runs = [(r[0],) for r in conn.execute(
        "SELECT id,kind,work_id FROM experience_runs WHERE project_id=?", (project,))
        if keys is None or (r[1], r[2]) in keys]
    conn.executemany("DELETE FROM experience_calls WHERE run_id=?", runs)
    conn.executemany("DELETE FROM experience_runs WHERE id=?", runs)
    return [run for run, in runs]


def folder(home, project, run):
    if not re.fullmatch(r"[0-9a-f]{32}", run):
        raise BridgeError("Unknown check")
    # Use a stable key even for case-insensitive filesystems and Windows device names.
    key = hashlib.sha256(project.encode()).hexdigest()[:24]
    base = Path(home).resolve()
    result = base / "experience" / key / run
    if result.resolve() != result:
        raise BridgeError("Invalid evidence folder")
    return result


def save(home, project, run, number, data):
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) > 15_000_000:
        raise BridgeError("Invalid screenshot")
    directory = folder(home, project, run)
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    target = directory / f"{number:02d}.png"
    temp = directory / secrets.token_hex(12)
    try:
        with temp.open("xb") as f:
            f.write(data)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
    return {"path": str(target), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def finish(home, project, run):
    """Only closed rounds compete for retention. Never remove an active round."""
    directory = folder(home, project, run)
    if not directory.is_dir():
        return
    (directory / ".done").touch()
    closed = []
    for child in directory.parent.iterdir():
        if not re.fullmatch(r"[0-9a-f]{32}", child.name) or child.is_symlink():
            continue
        try:
            closed.append(((child / ".done").stat().st_mtime_ns, child))
        except FileNotFoundError:
            continue
    for _, old in sorted(closed, reverse=True)[KEEP:]:
        if old.resolve() == old:
            shutil.rmtree(old, ignore_errors=True)
