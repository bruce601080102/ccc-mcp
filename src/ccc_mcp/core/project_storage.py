"""Inventory and prune whole units of history, never individual workflow steps."""

import json
import re
import tempfile
from contextlib import ExitStack
from pathlib import Path

from ..adapters.storage import CHAT_TABLES, GOAL_TABLES, STEP_WORKFLOW_TABLES
from ..infra.config import PROJECT_RECORDS, metadata_name
from ..infra.errors import BridgeError
from ..infra.security import canonical, digest, safe_path
from . import experience_store
from .context import TASK_DOCUMENTS, identifier
from .models import ContextSnapshot

TASK_ROWS = (
    *STEP_WORKFLOW_TABLES, "task_controls", "task_interventions", "task_events", "task_titles",
    "pending_dispatch", "meeting_clarifications", "decisions", "plans", "approvals",
    "host_test_runs", "task_roster_pins", "contract_drift_log", "score_rounds", "agent_executions", "tasks",
)
CHANGED = "History changed. Refresh the list before cleaning."
BUSY = "Wait for running tasks, tests and chats to finish before cleaning."
PLACEHOLDERS = (
    "尚未產生；不得視為已完成。", "尚未生成；不得视为已完成。", "Not generated; do not treat as complete.",
)


def hidden(store, project):
    row = store.one("SELECT value FROM operator_settings WHERE key=?", ("copies:" + project,))
    return json.loads(row["value"]) if row else {}


def _groups(conn, project):
    groups, owners = {}, {}
    def rows(sql):
        return conn.execute(sql, (project,))

    def add(key, title, stamp, protected):
        if identifier(key) in groups:
            raise BridgeError("Two records share an ID. Cleanup stopped.")
        groups[key] = dict(id=key, title=title[:100], created=stamp, protected=protected,
                           files=[], size=0, records=0, tasks=[], goals=[], chats=[])

    for row in rows("SELECT g.*,r.status FROM goals g LEFT JOIN goal_runs r ON r.project_id=g.project_id "
                    "AND r.goal_id=g.id WHERE g.project_id=?"):
        key = row["id"]
        add(key, row["title"], row["created"], not row["cancelled"] and row["status"] not in
            ("PASSED", "CANCELLED", "FAILED", "EXHAUSTED"))
        groups[key]["goals"].append(key)
    for row in rows("SELECT task_id,goal_id,status FROM goal_phase_runs WHERE project_id=?"):
        if row["goal_id"] in groups:
            owners[row["task_id"]] = row["goal_id"]
            if row["status"] not in ("PASSED", "CANCELLED", "EXHAUSTED"):
                groups[row["goal_id"]]["protected"] = True
    for row in rows("SELECT * FROM tasks WHERE project_id=?"):
        task = row["id"]
        key = owners.get(task)
        match = re.fullmatch(r"(GOAL-\d+)-(?:SECURITY|VERIFY)", task)
        if not key and match and match[1] in groups:
            key = match[1]
        if not key:
            key = task
            add(key, row["requirement"], row["created"], row["state"] not in
                ("CANCELLED", "COMPLETED", "REJECTED", "FAILED"))
        groups[key]["tasks"].append(task)
    for row in rows("SELECT * FROM chats WHERE project_id=?"):
        key = row["goal_id"]
        if key not in groups:
            key = row["id"]
            add(key, row["title"], row["created"], False)
        groups[key]["chats"].append(row["id"])
    return sorted(groups.values(), key=lambda g: (g["created"], g["id"]), reverse=True)


def _inventory(service, conn, project, root):
    groups = _groups(conn, project)
    task = {t: g for g in groups for t in g["tasks"]}
    chat = {c: g for g in groups for c in g["chats"]}
    goal = {k: g for g in groups for k in g["goals"]}
    meta = metadata_name(root)
    known = {r["path"]: r["sha256"] for r in conn.execute(
        "SELECT path,sha256 FROM artifacts WHERE project_id=?", (project,))}
    other = []
    for path, sha in known.items():
        parts = path.split("/")
        if len(parts) < 4 or parts[0] != meta:
            continue
        group = {"tasks": task, "chats": chat}.get(parts[1], {}).get(parts[2])
        if group:
            group["files"].append((path, sha))
    for key, group in task.items():
        for name in TASK_DOCUMENTS:
            path = f"{meta}/tasks/{key}/{name}"
            if path not in known:
                group["files"].append((path, None))
    files = {path: (g, sha) for g in groups for path, sha in g["files"]}
    for g in groups:
        g["files"] = []
    directory = safe_path(root, meta)
    pending = [directory]
    while pending:
        for path in pending.pop().iterdir():
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                continue
            if path.is_dir():
                pending.append(path)
            elif path.is_file():
                rel = path.relative_to(root).as_posix()
                group, sha = files.get(rel, (None, None))
                size = path.stat().st_size
                if group and sha is None:
                    valid = [f"# {path.name}\n\n{line}\n".encode() for line in PLACEHOLDERS]
                    if size < 256 and (raw := path.read_bytes()) in valid:
                        sha = digest(raw)
                if group and sha:
                    group["files"].append(dict(path=rel, size=size, sha=sha))
                    group["size"] += size
                else:
                    other.append(dict(path=rel, size=size))

    # Logical SQLite payload, without page slack, indexes or unrelated projects.
    total = 0
    present = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table in (*TASK_ROWS, *GOAL_TABLES, *CHAT_TABLES, "artifacts", "context_versions", "context_patches",
                  "execution_prompts", "approval_rosters"):
        if table not in present:
            continue
        columns = [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')]
        expr = "+".join('coalesce(length(cast("' + k.replace('"', '""') + '" as blob)),0)' for k in columns)
        owner, field = {}, "NULL"
        if table in TASK_ROWS:
            owner, field = task, "id" if table == "tasks" else "task_id"
        elif table in GOAL_TABLES:
            owner, field = goal, "id" if table == "goals" else "goal_id"
        elif table in CHAT_TABLES:
            owner, field = chat, "id" if table == "chats" else "chat_id"
        elif table == "artifacts":
            owner, field = {path: g for path, (g, _) in files.items()}, "path"
        elif table in ("execution_prompts", "approval_rosters"):
            src, field = ("agent_executions", "execution_id") if table == "execution_prompts" else (
                "approvals", "approval_id")
            owner = {r[0]: task.get(r[1]) for r in conn.execute(
                f"SELECT id,task_id FROM {src} WHERE project_id=?", (project,))}
        for key, size in conn.execute(f'SELECT {field},sum({expr}) FROM "{table}" WHERE project_id=? GROUP BY 1',
                                      (project,)):
            total += size
            if group := owner.get(key):
                group["records"] += size
    for g in groups:
        g["files"].sort(key=lambda f: f["path"])
    for g in groups:
        g["attachments"] = []
        for key in g["chats"]:
            if not re.fullmatch(r"CHAT-[0-9a-f]{12}", key):
                raise BridgeError(CHANGED)
            folder = safe_path(service.home, "chat-files/" + key)
            if folder.is_dir():
                for file in sorted(folder.iterdir()):
                    if not file.is_symlink() and file.is_file():
                        g["attachments"].append(dict(path=file.name, size=file.stat().st_size))
                        g["records"] += file.stat().st_size
                        total += file.stat().st_size
    return dict(groups=groups, other=other, records=total, hidden=len(hidden(service.store, project)),
                size=sum(g["size"] for g in groups) + sum(f["size"] for f in other),
                revision=digest(canonical(groups).encode()))


def inventory(service, project):
    root = Path(service.project(project)["root"])
    with service.store.connect() as conn:
        conn.execute("BEGIN")
        return _inventory(service, conn, project, root)


def _forget_context(conn, project, tasks, chats, executions, turns, prefixes):
    """Remove direct provenance and cached results while keeping other work's version numbers."""
    def keep(ref):
        return not ref["path"].startswith(prefixes)

    def related(data):
        return (tasks.intersection(data.get("source_task_ids", ())) or data.get("source_chat_id") in chats
                or executions.intersection(data.get("source_execution_ids", ()))
                or executions.intersection(data.get("recorded_execution_ids", ()))
                or any(not keep(ref) for ref in data.get("source_document_refs", ())))

    previous = {}
    inherited = {}
    for row in conn.execute("SELECT * FROM context_versions WHERE project_id=? ORDER BY version", (project,)):
        state, meta = json.loads(row["snapshot"]), json.loads(row["metadata"])
        original = canonical(state), canonical(meta)
        affected = related(meta)
        if affected:
            meta["update_reason"] = "History removed"
            meta.pop("source_chat_id", None)
            for name, removed in [("source_task_ids", tasks), ("source_execution_ids", executions),
                                  ("recorded_execution_ids", executions)]:
                if name in meta:
                    meta[name] = [s for s in meta[name] if s not in removed]
            meta["source_document_refs"] = [r for r in meta.get("source_document_refs", []) if keep(r)]
        for field in ("summary", "next_action", "status"):
            if affected and field in meta.get("changed_sections", ()) and field in previous:
                inherited[field] = state[field]
            if field in inherited and state.get(field) == inherited[field]:
                state[field] = previous[field]
            else:
                inherited.pop(field, None)
        previous = state
        for field, key, removed in (("agent_results", "task_id", tasks), ("workspace_changes", "edit_id", turns)):
            if field in state:
                state[field] = [r for r in state[field] if r[key] not in removed]
        if "source_document_refs" in state:
            state["source_document_refs"] = [r for r in state["source_document_refs"] if keep(r)]
        for fact in state.get("architecture", []):
            fact["source_document_refs"] = [r for r in fact["source_document_refs"] if keep(r)]
        if "architecture" in state:
            state["architecture"] = [f for f in state["architecture"] if f["source_document_refs"]]
        updated = canonical(state), canonical(meta)
        if original != updated:
            ContextSnapshot.model_validate(state)
            conn.execute("UPDATE context_versions SET snapshot=?,metadata=? WHERE project_id=? AND version=?",
                         (*updated, project, row["version"]))
    for row in conn.execute("SELECT id,payload FROM context_patches WHERE project_id=?", (project,)):
        if related(json.loads(row["payload"])):
            conn.execute("DELETE FROM context_patches WHERE project_id=? AND id=?", (project, row["id"]))


def _purge(conn, project, selected):
    tasks, goals, chats = ({v for g in selected for v in g[k]} for k in ("tasks", "goals", "chats"))
    prefixes = tuple(f"{meta}/{kind}/{key}/" for meta in PROJECT_RECORDS
                     for kind, keys in (("tasks", tasks), ("chats", chats)) for key in keys)
    def ids(table, column, keys):
        return {r[0] for r in conn.execute(f"SELECT id,{column} FROM {table} WHERE project_id=?", (project,))
                if r[1] in keys}

    executions = ids("agent_executions", "task_id", tasks)
    approvals = ids("approvals", "task_id", tasks)
    turns = ids("chat_turns", "chat_id", chats)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    # As with project removal, lift only the affected immutability triggers, inside the
    # same transaction. Any exception rolls back both data changes and DDL.
    affected = {*TASK_ROWS, *GOAL_TABLES, "execution_prompts", "approval_rosters"}
    triggers = [r for r in conn.execute("SELECT name,tbl_name,sql FROM sqlite_master WHERE type='trigger'")
                if (r[1] in affected and r[0].endswith("_no_delete")) or r[0] == "context_no_update"]
    for name, _, _ in triggers:
        conn.execute('DROP TRIGGER "' + name.replace('"', '""') + '"')
    _forget_context(conn, project, tasks, chats, executions, turns, prefixes)
    for kind, keys in (("task", tasks), ("goal", goals)):
        maximum = max((int(k.split("-")[1]) for k in keys if re.fullmatch(kind.upper() + r"-\d+", k)), default=0)
        if maximum:
            conn.execute("INSERT INTO history_counters VALUES(?,?,?) ON CONFLICT(project_id,kind) DO UPDATE "
                         "SET last_id=max(last_id,excluded.last_id)", (project, kind, maximum))
        conn.executemany("DELETE FROM work_repositories WHERE project_id=? AND kind=? AND work_id=?",
                         ((project, kind, key) for key in keys))

    def remove(table, column, values):
        if table in tables:
            conn.executemany(f"DELETE FROM {table} WHERE project_id=? AND {column}=?",
                             ((project, value) for value in values))

    paths = [r[0] for r in conn.execute("SELECT path FROM artifacts WHERE project_id=?", (project,))
             if r[0].startswith(prefixes)]
    remove("artifacts", "path", paths)
    remove("file_acceptances", "task_id", tasks)
    remove("execution_prompts", "execution_id", executions)
    remove("approval_rosters", "approval_id", approvals)
    for table in CHAT_TABLES:
        remove(table, "id" if table == "chats" else "chat_id", chats)
    for table in GOAL_TABLES:
        remove(table, "id" if table == "goals" else "goal_id", goals)
    for table in TASK_ROWS:
        remove(table, "id" if table == "tasks" else "task_id", tasks)
    for _, _, sql in triggers:
        conn.execute(sql)
    if conn.execute("PRAGMA foreign_key_check").fetchone():
        raise BridgeError("Other records still depend on this history.")
    return prefixes


def clean(service, project, request):
    mode = request.get("mode")
    if mode not in ("copies", "permanent", "restore") or request.get("confirm") != f"{mode} {project}":
        raise BridgeError("Confirm the selected cleanup first.")
    root = Path(service.project(project)["root"])
    key = "copies:" + project
    with service.lock(project):
        if service.active_experience(project):
            raise BridgeError(BUSY)
        with tempfile.TemporaryDirectory(dir=root, prefix=".ccc-clean-") as folder, ExitStack() as cleanup, ExitStack() as undo:
            with service.store.transaction() as conn:
                for table, clause in (("agent_executions", "status IN ('QUEUED','RUNNING')"),
                                      ("goal_runs", "status IN ('RUNNING','VERIFYING')"),
                                      ("goal_phase_runs", "status IN ('STARTING','RUNNING')"),
                                      ("goal_plan_runs", "status IN ('QUEUED','RUNNING')"),
                                      ("host_test_runs", "status='RUNNING'"), ("chat_turns", "status='RUNNING'"),
                                      ("task_controls", "host_test_running=1"), ("pending_dispatch", "1")):
                    if conn.execute(f"SELECT 1 FROM {table} WHERE project_id=? AND {clause}", (project,)).fetchone():
                        raise BridgeError(BUSY)
                view = _inventory(service, conn, project, root)
                if request.get("revision") != view["revision"]:
                    raise BridgeError(CHANGED)
                chosen = set(request.get("ids", []))
                selected = [g for g in view["groups"] if g["id"] in chosen and not g["protected"]]
                if mode != "restore" and (not selected or len(selected) != len(chosen)):
                    raise BridgeError(CHANGED)
                omitted = hidden(service.store, project)
                if mode == "restore":
                    if any(safe_path(root, rel).exists() for rel in omitted):
                        raise BridgeError("A report was edited. Your files were kept.")
                    omitted.clear()
                    selected = []
                index = 0
                for group in selected:
                    for item in group["files"]:
                        path = safe_path(root, item["path"])
                        if digest(path.read_bytes()) != item["sha"]:
                            raise BridgeError("A report was edited. Your files were kept.")
                        index += 1
                        staged = Path(folder) / str(index)
                        path.rename(staged)
                        undo.callback(staged.rename, path)
                        omitted[item["path"]] = item["sha"]
                if mode == "permanent":
                    keys = {(kind, work) for group in selected for kind in ("task", "goal")
                            for work in group[kind + "s"]}
                    for run in experience_store.remove_history(conn, project, keys):
                        source = experience_store.folder(service.home, project, run)
                        if source.is_dir():
                            temp = cleanup.enter_context(tempfile.TemporaryDirectory(dir=service.home))
                            target = Path(temp) / run
                            source.rename(target)
                            undo.callback(target.rename, source)
                    prefixes = _purge(conn, project, selected)
                    omitted = {k: v for k, v in omitted.items() if not k.startswith(prefixes)}
                    for group in selected:
                        for chat in group["chats"]:
                            if not re.fullmatch(r"CHAT-[0-9a-f]{12}", chat):
                                raise BridgeError(CHANGED)
                            source = safe_path(service.home, "chat-files/" + chat)
                            if source.exists():
                                temp = cleanup.enter_context(tempfile.TemporaryDirectory(dir=service.home))
                                target = Path(temp) / chat
                                source.rename(target)
                                undo.callback(target.rename, source)
                conn.execute("INSERT OR REPLACE INTO operator_settings VALUES(?,?)", (key, canonical(omitted)))
            undo.pop_all()
        if mode != "copies":
            service.sync_documents(project)
    return {"count": len(selected), "bytes": sum(g["size"] for g in selected)}
