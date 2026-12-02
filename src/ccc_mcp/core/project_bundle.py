"""Portable, project-scoped settings and history snapshots.

The repository itself is deliberately outside this format. SQLite remains the source
of truth for the saved Context, reports, task conversation and workflow evidence.
"""

import json
import sqlite3
import tempfile
import uuid
from pathlib import Path

from ..adapters.storage import ADDED_COLUMNS, HOST_TEST_TABLES, now
from ..infra.config import metadata_name
from ..infra.errors import BridgeError
from ..infra.security import canonical, digest, safe_path
from .context import identifier
from .role_bundle import (
    OMITTED_TABLES,
    ROLE_TABLES,
    export_role_tables,
    history_names_snapshots,
    insert_role_records,
    restore_identity_check,
    validate_role_records,
)

FORMAT = "ccc-mcp-project"
# Version 1 is what every earlier ccc-mcp writes and reads. A bundle is written as version 2 only
# when it carries custom-role records (roles, snapshots, roster pins); an older ccc-mcp refuses
# those by version instead of importing half of a project. Both versions are read here.
VERSION = 1
ROLES_VERSION = 2
SUPPORTED_VERSIONS = (VERSION, ROLES_VERSION)
MAX_BYTES = 100 * 1024 * 1024

# Parent rows precede their dependants. Keep this explicit: a new project-scoped table
# must be considered before a backup can claim it contains the full project history.
TABLES = (
    "project_settings",
    "project_access_events",
    "workspace_edits",
    "project_write_receipts",
    "workspace_batches",
    "context_versions",
    "context_patches",
    "tasks",
    "task_titles",
    "task_events",
    "task_controls",
    "task_interventions",
    "plans",
    "approvals",
    "decisions",
    "agent_executions",
    "score_rounds",
    "artifacts",
    "pending_dispatch",
    "task_deletions",
    "task_flows",
    "flow_gate_results",
    "flow_escalations",
    "meeting_clarifications",
    "evaluations",
    "reputation_events",
)
SEQUENCE_TABLES = {"project_access_events", "task_events", "task_interventions"}
OPTIONAL_TABLES = {
    # Older installations created this scoring ledger. Current code no longer
    # creates it, but a project export must still carry its historical rows.
    "score_rounds": """CREATE TABLE score_rounds (
        id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
        task_id TEXT NOT NULL, round INTEGER NOT NULL,
        source_execution_id TEXT NOT NULL,
        layer1_score INTEGER NOT NULL, layer1_breakdown TEXT NOT NULL,
        layer2_score INTEGER NOT NULL, layer2_rationale TEXT NOT NULL,
        total_score INTEGER NOT NULL, pass_threshold INTEGER NOT NULL,
        decision TEXT NOT NULL, created TEXT NOT NULL)""",
}


def _quoted(name):
    return '"' + name.replace('"', '""') + '"'


def _columns(conn, table):
    return [row[1] for row in conn.execute(f"PRAGMA table_info({_quoted(table)})")]


def _check_schema(conn, project_id=None):
    known = (
        set(TABLES) | set(ROLE_TABLES) | set(OMITTED_TABLES) | set(HOST_TEST_TABLES)
        | {"projects", "project_deletions", "operator_settings"}
    )
    for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        if table.startswith("sqlite_"):
            continue
        if "project_id" in _columns(conn, table) and table not in known:
            # A historical extension with no rows for this project cannot lose
            # anything. Other projects' extensions must not block an import.
            if (
                project_id is not None
                and conn.execute(
                    f"SELECT 1 FROM {_quoted(table)} WHERE project_id=? LIMIT 1", (project_id,)
                ).fetchone()
            ):
                raise BridgeError(f"Project bundle does not yet support table {table}")
    for table in TABLES:
        if table not in OPTIONAL_TABLES and not _columns(conn, table):
            raise BridgeError(f"Project bundle requires table {table}")


class ProjectBundleHub:
    def export_project_bundle(self, project_id):
        project = self.project(project_id)
        # Import any local settings.json edits before taking the SQLite snapshot.
        self.get_project_settings(project_id)
        with self.lock(project_id):
            with self.store.connect() as conn:
                conn.execute("BEGIN")
                _check_schema(conn, project_id)
                busy = conn.execute(
                    "SELECT 1 FROM agent_executions WHERE project_id=? "
                    "AND status IN ('QUEUED','RUNNING') LIMIT 1",
                    (project_id,),
                ).fetchone()
                pending = conn.execute(
                    "SELECT 1 FROM pending_dispatch WHERE project_id=? LIMIT 1",
                    (project_id,),
                ).fetchone()
                host_test = conn.execute(
                    "SELECT 1 FROM task_controls WHERE project_id=? AND host_test_running=1 LIMIT 1",
                    (project_id,),
                ).fetchone()
                if busy or pending or host_test:
                    raise BridgeError("Wait for the current agent handoff before exporting")
                tables = {}
                for table in TABLES:
                    if table in OPTIONAL_TABLES and not _columns(conn, table):
                        tables[table] = []
                        continue
                    if table == "project_write_receipts":
                        query = (
                            "SELECT r.* FROM project_write_receipts r "
                            "JOIN workspace_edits e ON e.id=r.edit_id "
                            "WHERE e.project_id=? ORDER BY r.rowid"
                        )
                    else:
                        query = f"SELECT * FROM {table} WHERE project_id=? ORDER BY rowid"
                    rows = [dict(row) for row in conn.execute(query, (project_id,))]
                    # Columns added in later versions stay out of a row that never used them,
                    # so a bundle with no custom roles still imports on an older ccc-mcp.
                    added = ADDED_COLUMNS.get(table, ())
                    rows = [
                        {key: value for key, value in row.items()
                         if not (key in added and value is None)}
                        for row in rows
                    ]
                    if table == "project_settings":
                        for row in rows:
                            settings = json.loads(row["content"])
                            for key in (
                                "mcp_servers",
                                "read_roots",
                                "writable_files",
                                "writable_roots",
                                "worktree_dir",
                                "project_access",
                            ):
                                settings.pop(key, None)
                            row["content"] = canonical(settings)
                    tables[table] = rows
                role_tables, omitted = export_role_tables(conn, project_id)
        # Role tables are written only when they hold something, so a project that never used
        # them produces exactly the bundle earlier versions did.
        # Written only when there is something, so a project without task names produces the earlier format.
        if not tables.get("task_titles"):
            tables.pop("task_titles", None)
        with_roles = any(role_tables.values())
        if with_roles:
            tables.update({table: rows for table, rows in role_tables.items() if rows})
        payload = {
            "format": FORMAT,
            "version": ROLES_VERSION if with_roles else VERSION,
            "exported_at": now(),
            "project": {key: project[key] for key in ("id", "name", "created")},
            "tables": tables,
        }
        if omitted:
            payload["omitted"] = omitted
        bundle = canonical({"payload": payload, "sha256": digest(canonical(payload).encode())})
        if len(bundle.encode("utf-8")) > MAX_BYTES:
            raise BridgeError("Project bundle exceeds 100 MB")
        return bundle

    def import_project_bundle(self, data, path):
        if isinstance(data, bytes):
            if len(data) > MAX_BYTES:
                raise BridgeError("Project bundle exceeds 100 MB")
            try:
                data = data.decode("utf-8")
            except UnicodeError as exc:
                raise BridgeError("Project bundle must be UTF-8 JSON") from exc
        if not isinstance(data, str) or len(data.encode("utf-8")) > MAX_BYTES:
            raise BridgeError("Project bundle must be UTF-8 JSON under 100 MB")
        try:
            envelope = json.loads(data)
        except json.JSONDecodeError as exc:
            raise BridgeError("Invalid project bundle JSON") from exc
        if not isinstance(envelope, dict) or set(envelope) != {"payload", "sha256"}:
            raise BridgeError("Invalid project bundle envelope")
        payload = envelope["payload"]
        if (
            not isinstance(payload, dict)
            or digest(canonical(payload).encode()) != envelope["sha256"]
        ):
            raise BridgeError("Project bundle checksum mismatch")
        version = payload.get("version")
        if (
            payload.get("format") != FORMAT
            or isinstance(version, bool)
            or version not in SUPPORTED_VERSIONS
        ):
            raise BridgeError("Unsupported project bundle version")
        source = payload.get("project")
        tables = payload.get("tables")
        known = set(TABLES) | (set(ROLE_TABLES) if version >= ROLES_VERSION else set())
        if (
            not isinstance(source, dict)
            or not isinstance(tables, dict)
            or not set(tables) <= known
        ):
            raise BridgeError("Project bundle is missing project records")
        tables = {table: tables.get(table, []) for table in (*TABLES, *ROLE_TABLES)}
        if not all(isinstance(rows, list) for rows in tables.values()):
            raise BridgeError("Invalid project bundle tables")
        if tables["pending_dispatch"] or any(
            isinstance(row, dict) and row.get("status") in {"QUEUED", "RUNNING"}
            for row in tables["agent_executions"]
        ):
            raise BridgeError("Project bundle contains an active agent handoff")
        if any(
            isinstance(row, dict) and row.get("host_test_running")
            for row in tables["task_controls"]
        ):
            raise BridgeError("Project bundle contains an active host test")
        if not isinstance(source.get("id"), str):
            raise BridgeError("Project bundle has an invalid ID")
        project_id = identifier(source["id"])
        # Every role record is checked before anything is written. Imported roles arrive
        # unconfirmed whatever the file says; see core/role_bundle.py.
        roles = validate_role_records(self, project_id, version, tables)
        exported_at = payload.get("exported_at")
        provenance = {
            "bundle_sha256": envelope["sha256"],
            "exported_at": exported_at if isinstance(exported_at, str) else None,
            "source_project_id": project_id,
        }
        candidate = Path(path).expanduser().absolute()
        if candidate.is_symlink() or (
            hasattr(candidate, "is_junction") and candidate.is_junction()
        ):
            raise BridgeError("Cannot import into a symlink or junction")
        root = candidate.resolve()
        if not root.is_dir():
            raise BridgeError("Import target must be an existing project directory")
        metadata = safe_path(root, metadata_name(root))
        if metadata.exists():
            raise BridgeError("Target already has .ccc-mcp records; choose a clean project folder")
        try:
            with tempfile.TemporaryDirectory(prefix=".ccc-mcp-import-", dir=root):
                pass
        except OSError as exc:
            raise BridgeError(f"Import target is not writable: {exc}") from exc

        for row in tables["artifacts"]:
            if not isinstance(row, dict) or not isinstance(row.get("path"), str):
                raise BridgeError("Invalid artifact path in project bundle")
            parts = Path(row["path"]).parts
            if not parts or parts[0] not in {".ccc-mcp", ".agentbridge"}:
                raise BridgeError("Project bundle artifact is outside its metadata folder")
            safe_path(root, row["path"])
            if not isinstance(row.get("content"), str) or digest(
                row["content"].encode()
            ) != row.get("sha256"):
                raise BridgeError("Project bundle artifact checksum mismatch")

        with self.lock(project_id):
            try:
                with self.store.transaction() as conn:
                    self._insert_bundle(conn, project_id, root, source, tables, roles, provenance)
            except sqlite3.DatabaseError as exc:
                raise BridgeError(f"Invalid project bundle records: {exc}") from exc
            self.sync_documents(project_id)
        return {
            "project_id": project_id,
            "root": str(root),
            "read_only": True,
            "tasks": len(tables["tasks"]),
            "context_versions": len(tables["context_versions"]),
            "custom_roles": len(roles.roles),
            # Imported roles cannot run until a person confirms each one in the local console.
            "custom_roles_pending": len(roles.roles),
        }

    def _insert_bundle(self, conn, project_id, root, source, tables, roles, provenance):
        _check_schema(conn)
        if conn.execute(
            "SELECT 1 FROM projects WHERE id=? OR root=?", (project_id, str(root))
        ).fetchone():
            raise BridgeError("Project ID or folder is already registered")
        if conn.execute(
            "SELECT 1 FROM project_deletions WHERE project_id=?", (project_id,)
        ).fetchone():
            raise BridgeError("This project ID was permanently retired on this device")
        conn.execute(
            "INSERT INTO projects(id,root,name,created) VALUES(?,?,?,?)",
            (
                project_id,
                str(root),
                source.get("name") or root.name,
                source.get("created") or now(),
            ),
        )
        insert_role_records(conn, project_id, tables, roles, provenance)
        # Finished runs that name a role snapshot are history. The dispatch-time check that
        # refuses an untrusted snapshot is paused for this transaction only (the DDL rolls back
        # with it) and put back, then verified, before anything is committed.
        paused = history_names_snapshots(tables)
        if paused:
            conn.execute("DROP TRIGGER IF EXISTS agent_executions_role_identity")
        for table in TABLES:
            rows = tables[table]
            if table in OPTIONAL_TABLES and not _columns(conn, table):
                if not rows:
                    continue
                conn.execute(OPTIONAL_TABLES[table])
            columns = _columns(conn, table)
            for row in rows:
                if not isinstance(row, dict) or not set(row) <= set(columns):
                    raise BridgeError(f"Invalid {table} record columns")
                if table != "project_write_receipts" and row.get("project_id") != project_id:
                    raise BridgeError(f"Foreign project record in {table}")
                values = dict(row)
                if table == "project_settings":
                    try:
                        settings = json.loads(values["content"])
                    except (KeyError, TypeError, ValueError) as exc:
                        raise BridgeError("Invalid project settings") from exc
                    if not isinstance(settings, dict):
                        raise BridgeError("Invalid project settings")
                    # Machine-specific grants and executable MCP registrations are
                    # never authority transported by a downloaded file.
                    for key in (
                        "mcp_servers",
                        "read_roots",
                        "writable_files",
                        "writable_roots",
                        "worktree_dir",
                        "project_access",
                    ):
                        settings.pop(key, None)
                    settings["workspace_mode"] = "worktree"
                    settings["workflow_mode"] = "direct"
                    values["content"] = canonical(settings)
                insert_columns = [
                    c
                    for c in columns
                    if c in values and not (c == "seq" and table in SEQUENCE_TABLES)
                ]
                sql = f"INSERT INTO {table} ({','.join(insert_columns)}) VALUES ({','.join('?' for _ in insert_columns)})"
                conn.execute(sql, tuple(values[column] for column in insert_columns))
        if paused:
            restore_identity_check(conn)
        if len(tables["project_settings"]) != 1 or not tables["context_versions"]:
            raise BridgeError("Project bundle lacks settings or Context history")
        # Preserve the old access audit, then explicitly revoke it on this
        # device. Even an import to the identical path starts read-only.
        conn.execute(
            "INSERT INTO project_access_events(id,project_id,root,access,identity,created) "
            "VALUES(?,?,?,'read-only','import',?)",
            ("AUTH-" + uuid.uuid4().hex[:16], project_id, str(root), now()),
        )
        for task in tables["tasks"]:
            if task["state"] not in {"COMPLETED", "CANCELLED"}:
                conn.execute(
                    "INSERT INTO task_controls(project_id,task_id,paused) VALUES(?,?,1) "
                    "ON CONFLICT(project_id,task_id) DO UPDATE SET paused=1,host_test_running=0",
                    (project_id, task["id"]),
                )
        violations = conn.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise BridgeError("Project bundle has broken record references")
