"""Local goal permissions, plans and observable delivery progress."""
import hashlib
import json
import os
import re
import shutil
from pathlib import Path
from subprocess import TimeoutExpired
from types import SimpleNamespace

from ..infra.errors import BridgeError


def grant_key(project, goal, created):
    return "local_delivery:" + json.dumps([project, goal, created])


def inherit_grant(conn, project, source, new_id, created):
    """Only carry forward a grant on this machine. enabled() still verifies the pinned root."""
    conn.execute("INSERT INTO operator_settings(key,value) SELECT ?,value FROM operator_settings WHERE key=?",
                 (grant_key(project, new_id, created), grant_key(project, source["id"], source["created"])))


def enabled(bridge, project, goal):
    row = bridge.store.one("SELECT created FROM goals WHERE project_id=? AND id=?", (project, goal))
    if not row:
        return False
    grant = bridge.store.one("SELECT value FROM operator_settings WHERE key=?",
                             (grant_key(project, goal, row["created"]),))
    return bool(grant and grant["value"] == str(bridge.goal_root(project, goal)))


def roster(mode, phase, flow, settings=None):
    from .flows import change_matches
    from .smart_delivery import pick
    from .visual_delivery import phase_kinds

    settings = settings or {}
    if mode not in ("smart", "quick") or flow["id"] not in ("standard", "classic", "full"):
        return flow
    if any(s.get("role_ref") or s.get("snapshot_id") for s in flow["steps"]):
        return flow
    if mode == "quick":
        return _short(mode, phase, flow)
    text = f"{getattr(phase, 'title', '')} {getattr(phase, 'scope', '')}"
    # Acceptance requirements can impose security or migration work absent from a short title.
    for item in phase.acceptance:
        statement = item.get("statement", "") if isinstance(item, dict) else getattr(item, "statement", item)
        if isinstance(statement, str):
            text += " " + statement
    sensitive, design = change_matches(text)
    visual = phase_kinds(phase)
    high = phase.risk == "high" or sensitive or bool(re.search(
        r"永久刪除|清空資料|刪除資料|不可逆|purge|drop table|permanent delet", text, re.I))
    if high or flow["id"] == "full":
        selected = flow
        reason = "sensitive" if sensitive else "high" if high else "full"
    elif design:
        selected = {**flow, "steps": [s for s in flow["steps"] if s["role"] != "SA"]}
        reason = "structure"
    elif visual or phase.risk != "low" or len(phase.acceptance) > 2:
        selected = _short(mode, SimpleNamespace(risk="medium", acceptance=[]), flow)
        reason = "visual" if visual else "review"
    else:
        selected = _short(mode, phase, flow)
        reason = "focused"
    steps = []
    for original in selected["steps"]:
        step = dict(original)
        if step.get("runtime") and not settings.get("roles", {}).get(step["role"]):
            level = "high" if high else "medium" if design or visual else phase.risk
            step["runtime"], step["allocation"] = pick(
                step["runtime"], step["role"], level, settings.get("allocation", {}))
        steps.append(step)
    trigger = (sensitive or design).group() if sensitive or design else None
    return {**selected, "steps": steps, "decision": reason, "trigger": trigger}


def _short(mode, phase, flow):
    """Only shorten built-in development teams, never remove a security or custom gate."""
    if mode not in ("smart", "quick") or flow["id"] not in ("standard", "classic"):
        return flow
    if any(step.get("role_ref") for step in flow["steps"]):
        return flow
    if phase.risk == "high":
        return flow
    solo = mode == "quick" or (phase.risk == "low" and len(phase.acceptance) <= 2)
    keep = {"RD", "SD/RD"} if solo else {"RD", "SD/RD", "REVIEW"}
    steps = [step for step in flow["steps"] if step["role"] in keep]
    return {**flow, "steps": steps} if any(s["role"] in {"RD", "SD/RD"} for s in steps) else flow


def pending_teams(version, phases, settings):
    """Apply a later operator choice to a copy, leaving approved and hand-edited snapshots intact."""
    edited = json.loads(version["phase_team_snapshots"] or "{}")
    if not settings.get("delivery_override"):
        return edited
    teams = json.loads(version["team_snapshots"] or "{}")
    for phase in phases:
        key = phase["id"]
        flow = teams.get(phase["workflow"])
        if not flow or (key in edited and not edited[key].get("automatic_delivery")):
            continue
        selected = roster(settings["delivery"], SimpleNamespace(**phase), flow, settings)
        if selected == flow:
            edited.pop(key, None)
        else:
            edited[key] = {**selected, "automatic_delivery": True}
    return edited


def configure(bridge, conn, project, goal, changes, settings):
    if "step_minutes" in changes:
        minutes = changes["step_minutes"]
        if type(minutes) is not int or minutes not in (0, 30, 60, 120):
            raise BridgeError("Invalid step time limit")
        settings["step_minutes"] = minutes
    if "delivery" not in changes and "local_tools" not in changes:
        return
    args = (project, goal["id"])
    if conn.execute("SELECT 1 FROM goal_plan_runs WHERE project_id=? AND goal_id=? "
                    "AND status IN ('QUEUED','RUNNING')", args).fetchone():
        raise BridgeError("Wait for planning to finish")
    if "delivery" in changes:
        mode = changes["delivery"]
        if mode not in ("team", "smart", "quick"):
            raise BridgeError("Invalid delivery mode")
        if goal["current_version"]:
            settings["delivery_override"] = True
        settings["delivery"] = mode
    if "local_tools" in changes:
        value = changes["local_tools"]
        if type(value) is not bool:
            raise BridgeError("Invalid local tools setting")
        key = grant_key(*args, goal["created"])
        conn.execute("DELETE FROM operator_settings WHERE key=?", (key,))
        if value:
            conn.execute("INSERT INTO operator_settings(key,value) VALUES (?,?)",
                         (key, str(bridge.goal_root(project, goal["id"]))))


def environment():
    return {name: bool(shutil.which(name)) for name in ("python", "node", "npm", "git", "go", "zip")}


def products(root, text):
    """Only metadata for relevant outputs, including ignored modules. Never send file bodies."""
    root = Path(root)
    items = {}
    remaining = 12000
    for folder, dirs, files in os.walk(root):
        remaining -= len(dirs) + len(files) + 1
        if remaining < 0:
            break
        here = Path(folder)
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in
                         {"node_modules", "__pycache__", "venv", "vendor", "target"}
                         and not (here / d).is_symlink()
                         and not getattr(here / d, "is_junction", lambda: False)())
        for name in sorted(files):
            path = here / name
            relative = path.relative_to(root)
            if name.startswith(".") or path.is_symlink():
                continue
            if path.suffix.lower() not in {".zip", ".whl", ".pptx", ".docx", ".xlsx", ".pdf", ".tar", ".gz", ".msi"} and not (
                len(relative.parts) > 1 and relative.parts[0] in text
                and path.suffix in {".py", ".js", ".ts", ".go", ".toml", ".sh", ".json"}
            ):
                continue
            try:
                if not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
                    continue
                stat = path.stat()
                items[relative.as_posix()] = [stat.st_size, stat.st_mtime_ns]
            except OSError:
                continue
            if len(items) >= 500:
                return items
    return items


def progress(tree, files):
    return hashlib.sha256(json.dumps([tree, files], sort_keys=True).encode()).hexdigest()


def blocked(text):
    return bool(re.search(r"(?:沒有|無法|不能|缺少|未提供|no |cannot |without |missing ).{0,35}"
                          r"(?:執行指令|指令工具|網路權限|shell access|shell tool|network access|bash tool)",
                          str(text), re.I))


def prepare(bridge, phase, cwd, cancelled):
    """A diagnostic baseline, never evidence of passing. Only repeat recognised test runners."""
    from ..adapters.agents.base import run_process
    from ..adapters.test_runner import (
        _resolve_against_venv,
        _venv_environment,
        install_dependencies,
    )
    from ..infra.errors import AgentCancelled, AgentProcessError
    from .goal_repair import failure_signature

    project, task = phase["project_id"], phase["task_id"]
    last = bridge.store.one(
        "SELECT json_extract(result,'$.delivery') AS info FROM agent_executions WHERE project_id=? AND task_id=? "
        "AND status='SUCCEEDED' AND json_extract(result,'$.delivery') IS NOT NULL ORDER BY created DESC LIMIT 1",
        (project, task))
    if last:
        info = json.loads(last["info"])
        return info["baseline"], info["files"][:20]
    from .task_checks import phase_check, scoped_root

    command = phase_check(bridge, phase)
    if not command:
        return {}, []
    if scoped_root(cwd, command):
        # The test runner prepares the nested project. Never baseline the outer project.
        return {}, []
    settings = bridge.work_settings(project, task_id=task)
    scripts = None
    if any((Path(cwd) / manifest).is_file() for manifest in ("requirements.txt", "pyproject.toml", "package.json")):
        try:
            environment_id = bridge.task_environment_id(project, task)
            deps = install_dependencies(cwd, home=bridge.home, project_id=environment_id,
                                        runtime=settings.get("runtime"), timeout=None)
            scripts = deps.get("venv_scripts_dir")
            if deps.get("installed") is False:
                return {"lines": ["Dependency setup failed. Diagnose the manifest and retry locally."]}, []
        except (OSError, BridgeError, TimeoutExpired):
            return {"lines": ["Dependency setup unavailable. Check local runtime and dependencies."]}, []
    # A speculative one-minute baseline cannot establish acceptance. Leave broad
    # project suites to the host gate, retaining focused before/after diagnostics.
    if command in (["go", "test", "./..."], ["cargo", "test"], ["pytest"], ["pytest", "-q"]) or (
        command[1:3] == ["-m", "pytest"] and command[3:] in ([], ["-q"])
    ):
        return {}, []
    if not command or command != settings.get("test_command") or not (
        command[:2] == ["go", "test"] or command[:1] == ["pytest"] or command[1:3] == ["-m", "pytest"]
        or command[:2] == ["cargo", "test"]
    ):
        return {}, []
    try:
        if scripts:
            command = _resolve_against_venv(command, scripts)
        run_process(command, cwd, "", 60, cancelled, env=_venv_environment(scripts) if scripts else None)
    except AgentCancelled:
        raise
    except AgentProcessError as exc:
        signature, lines, _ = failure_signature(exc.stdout, exc.stderr)
        return {"signature": signature, "command": command, "lines": lines[:5]}, []
    except (BridgeError, OSError):
        return {}, []
    return {"passed": True}, []


def records(bridge, project, goal):
    rows = bridge.store.all(
        "SELECT json_extract(e.result,'$.delivery.files') AS files FROM agent_executions e "
        "JOIN goal_phase_runs p ON p.project_id=e.project_id AND p.task_id=e.task_id "
        "WHERE p.project_id=? AND p.goal_id=? AND e.status='SUCCEEDED' AND e.role IN ('RD','SD/RD') "
        "ORDER BY e.created DESC LIMIT 30", (project, goal))
    names = dict.fromkeys(name for row in rows for name in json.loads(row["files"] or "[]"))
    return sorted(names, key=lambda p: not p.lower().endswith(".zip"))[:60]


def archive_ok(path):
    """Check CRC without extracting files or allowing unbounded decompression."""
    import zipfile
    import zlib

    try:
        if path.stat().st_size > 512 * 1024**2:
            return False
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > 50000 or sum(e.file_size for e in entries) > 1024**3:
                return False
            for entry in entries:
                name = entry.filename.replace("\\", "/")
                if name.startswith("/") or ".." in name.split("/") or ":" in name or entry.flag_bits & 1:
                    return False
                if entry.compress_type not in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED):
                    return False
            return any(e.file_size and not e.is_dir() for e in entries) and archive.testzip() is None
    except (OSError, ValueError, RuntimeError, EOFError, zipfile.BadZipFile, zlib.error):
        return False


def archive_problems(root, plan, outputs):
    text = " ".join(s for phase in plan["phases"] for s in phase["outputs"])
    if not re.search(r"\bzip\b|離線包|壓縮包|壓縮檔|\.zip", text, re.I | re.ASCII):
        return []
    root = Path(root).resolve()
    names = [p for p in outputs if p.lower().endswith(".zip")]
    if not names:
        return [{"code": "MISSING_ARCHIVE", "detail": "No new ZIP was recorded. Check the delivery folder."}]
    for name in names:
        path = root / name
        if (not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root)
                or not archive_ok(path)):
            return [{"code": "CHECK_ARCHIVE", "detail": "Check the ZIP before accepting this goal."}]
    return []


def task_permission(bridge, project, task):
    """A local grant belongs to one task, creation time and repository, never its exported settings."""
    row = bridge.store.one("SELECT created FROM tasks WHERE project_id=? AND id=?", (project, task))
    key = "task_" + grant_key(project, task, row["created"])
    return key, str(bridge.task_root(project, task))


def task_enabled(bridge, project, task):
    key, root = task_permission(bridge, project, task)
    row = bridge.store.one("SELECT value FROM operator_settings WHERE key=?", (key,))
    return bool(row and row["value"] == root and bridge.get_project_access(project)["mode"] == "read-write")
