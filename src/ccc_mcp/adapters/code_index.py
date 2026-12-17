"""Optional local Codebase Memory hints. Never treat an index match as a tool call."""
import hashlib
import re
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from ..infra.errors import BridgeError
from ..infra.security import safe_path


@lru_cache(maxsize=48)
def _symbols(db, generation, project, root, names):
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0.1)) as con:
        con.execute("PRAGMA trusted_schema=OFF")
        row = con.execute("SELECT indexed_at FROM projects WHERE name=? AND root_path=?", (project, root)).fetchone()
        if not row:
            return None, ()
        if not names:
            return row[0], ()
        placeholders = ",".join("?" for _ in names)
        hits = con.execute(
            "SELECT n.name,n.file_path,n.start_line,f.sha256 FROM nodes n JOIN file_hashes f "
            "ON n.project=f.project AND n.file_path=f.rel_path WHERE n.project=? AND n.name IN ("
            + placeholders + ") AND n.label IN ('Class','Method','Function') LIMIT 12",
            (project, *names)).fetchall()
        return row[0], tuple(hits)


def hints(root, requirement, *, preview=False):
    """Cache locations by index generation. Recheck contents for every handoff."""
    try:
        root = Path(root).resolve()
        project = root.as_posix().strip("/").replace("/", "-").replace(":", "")
        db = Path.home() / ".cache" / "codebase-memory-mcp" / (project + ".db")
        if not db.is_file() or db.is_symlink():
            return None
        names = tuple(dict.fromkeys(re.findall(r"(?<!\w)[A-Za-z_][A-Za-z_0-9]{3,80}(?!\w)", requirement)))[:48]
        if not names and not preview:
            return None
        wal = db.with_name(db.name + "-wal")
        generation = (db.stat().st_mtime_ns, wal.stat().st_mtime_ns if wal.exists() else None)
        stamp, rows = _symbols(db, generation, project, str(root), names)
        if not rows and (not preview or not stamp):
            return None
        verified, stale, hashes = [], set(), {}
        for symbol, name, line, expected in rows:
            if not name or name.startswith(".") or "/." in name or not isinstance(line, int):
                continue
            if name not in hashes:
                path = safe_path(root, name)
                hashes[name] = (hashlib.sha256(path.read_bytes()).hexdigest()
                                if path.is_file() and path.stat().st_size <= 2_000_000 else None)
            if expected and hashes[name] == expected:
                verified.append({"symbol": symbol, "file": name, "line": line})
            else:
                stale.add(name)
        return {"indexed_at": stamp, "verified_in_project": verified, "recheck_from_source": sorted(stale)}
    except (OSError, sqlite3.Error, BridgeError, ValueError, TypeError):
        return None
