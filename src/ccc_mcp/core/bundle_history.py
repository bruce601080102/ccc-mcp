"""Portable workflow history. Never transfer ownership of a running process."""

import base64
import json
import zlib

from ..adapters.storage import CHAT_TABLES, GOAL_TABLES, HOST_TEST_TABLES
from ..infra.errors import BridgeError
from ..infra.security import canonical, safe_path

HISTORY = (
    *reversed(GOAL_TABLES), *reversed(CHAT_TABLES), "chat_resume_links", *HOST_TEST_TABLES,
    "history_counters", "work_repositories", "repository_defaults", "file_acceptances", "security_exceptions",
)
MAX_EXPANSION = 512 * 1024 * 1024
BUSY = "Pause active work and wait for tests and chats to finish before exporting."


def check_idle(table, row):
    if table in (*GOAL_TABLES, "chat_turns", "host_test_runs") and row.get("status") in (
        "QUEUED", "STARTING", "RUNNING", "VERIFYING"
    ):
        raise BridgeError(BUSY)


def pack(rows, remaining):
    # Compress large text columns separately so even a multi-hundred-MB history
    # never needs a second, JSON-escaped copy of the entire database in memory.
    for row in rows:
        for key, value in row.items():
            if isinstance(value, str) and len(value) >= 4096:
                raw = value.encode()
                remaining -= len(raw)
                if remaining < 0:
                    raise BridgeError("Project history exceeds the 512 MB expansion limit")
                row[key] = {"zlib": base64.b64encode(zlib.compress(raw, 3)).decode("ascii")}
    return remaining


def unpack(tables):
    remaining = MAX_EXPANSION
    for rows in tables.values():
        for row in rows:
            if not isinstance(row, dict):
                raise BridgeError("Invalid project history record")
            for key, value in row.items():
                if not isinstance(value, dict):
                    continue
                try:
                    if set(value) != {"zlib"} or not isinstance(value["zlib"], str):
                        raise ValueError
                    decoder = zlib.decompressobj()
                    raw = decoder.decompress(base64.b64decode(value["zlib"], validate=True), remaining + 1)
                    remaining -= len(raw)
                    if remaining < 0 or not decoder.eof or decoder.unused_data:
                        raise ValueError
                    row[key] = raw.decode()
                except (ValueError, zlib.error) as exc:
                    raise BridgeError("Invalid or oversized compressed project history") from exc


def prepare_history(tables, root):
    from .context import identifier

    for row in tables["tasks"]:
        identifier(row["id"])
    for row in tables["agent_executions"]:
        row["worktree"] = None
    for table in HISTORY:
        for row in tables[table]:
            check_idle(table, row)
            if table in ("work_repositories", "repository_defaults", "security_exceptions"):
                path = row.get("repository" if table == "security_exceptions" else "path")
                if not isinstance(path, str) or "\\" in path or "\x00" in path:
                    raise BridgeError("Invalid repository in project backup")
                safe_path(root, path)
            if table == "chats":
                identifier(row["id"])
                row["session_id"] = None
            if table == "chat_turns":
                row.update(worker=None, skill_path=None)
    chats = {row["id"] for row in tables["chats"]}
    turns = {(row["chat_id"], row["id"]) for row in tables["chat_turns"]}
    # Both ends must belong to this bundle, even when the destination store
    # already has chat turns that would satisfy the SQLite foreign keys.
    rooms = {turn: chat for chat, turn in turns}
    for link in tables["chat_resume_links"]:
        origin, target = link.get("source_id"), link.get("turn_id")
        if origin not in rooms or target not in rooms or rooms[origin] == rooms[target]:
            raise BridgeError("Project backup has broken chat references")
    if any(chat not in chats for chat, _ in turns) or any(
        (row["chat_id"], row["turn_id"]) not in turns for row in tables["chat_events"]
    ):
        raise BridgeError("Project backup has broken chat references")


def remap_review(values, events):
    # SQLite allocates global event numbers. Only review_seq refers to an
    # event row; verification seq and attempt numbers are local to the run.
    try:
        detail = json.loads(values["detail"])
        if "review_seq" in detail:
            detail["review_seq"] = events[values["goal_id"], detail["review_seq"]]
            values["detail"] = canonical(detail)
    except (TypeError, ValueError, KeyError) as exc:
        raise BridgeError("Invalid goal event or missing security review") from exc


def chat_files(service, rows, *, restoring=None):
    """Carry only files attached to sent messages. Never follow a path from an archive."""
    from pathlib import Path

    from .chat import ATTACH_ID, ATTACH_MAX_COUNT, ATTACH_MAX_FILE

    for row in rows:
        row["worker"] = row["skill_path"] = None
        if not row.get("attachments"):
            continue
        try:
            chat = row["chat_id"]
            if not chat.startswith("CHAT-") or not chat.replace("-", "").isalnum():
                raise ValueError
            folder = safe_path(service.home, f"chat-files/{chat}")
            items = json.loads(row["attachments"])
            if not isinstance(items, list) or len(items) > ATTACH_MAX_COUNT:
                raise ValueError
            converted = []
            for item in items:
                name = service._safe_file_name(item["name"])
                filename = item["filename"] if restoring is not None else Path(item["path"]).name
                if not ATTACH_ID.fullmatch(filename[:16]) or filename[16:] != "-" + name:
                    raise ValueError
                target = safe_path(folder, filename)
                if restoring is None:
                    if target != Path(item["path"]).resolve() or target.stat().st_size > ATTACH_MAX_FILE:
                        raise ValueError
                    data = target.read_bytes()
                    entry = {"filename": filename, "data": base64.b64encode(data).decode("ascii")}
                else:
                    data = base64.b64decode(item["data"], validate=True)
                    if not 0 < len(data) <= ATTACH_MAX_FILE or len(data) != item["size"]:
                        raise ValueError
                    if not folder.exists():
                        folder.mkdir(parents=True)
                        restoring.callback(folder.rmdir)
                    with target.open("xb") as output:
                        restoring.callback(target.unlink, missing_ok=True)
                        output.write(data)
                    entry = {"path": str(target)}
                converted.append(dict(entry, name=name, size=len(data)))
            row["attachments"] = canonical(converted)
        except (OSError, KeyError, TypeError, AttributeError, ValueError) as exc:
            raise BridgeError("Cannot transfer a missing or invalid chat attachment") from exc
