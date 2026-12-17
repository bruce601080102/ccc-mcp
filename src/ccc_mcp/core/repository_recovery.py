"""Recover an old first-stage pytest stop only when the original request identifies the checkout."""
import json
import re
from datetime import datetime
from pathlib import Path

from ..adapters.storage import now
from ..infra.errors import BridgeError
from ..infra.security import canonical, safe_path
from .goal_repair import same_command
from .goal_verify import changed_paths, snapshot_of_tests
from .task_checks import phase_check, pytest_path
from .tasks import _content_marks


def candidate(service, phase, escalation):
    project, goal, task = phase["project_id"], phase["goal_id"], phase["task_id"]
    if not phase["goal_run_id"] or phase["synthetic"] or json.loads(escalation["detail"]).get("verdict") != "HOST_TEST":
        return None
    command = json.loads(phase["test_command"])
    path = pytest_path(command)
    if not path or path.suffix != ".py" or service.repository_path(project, "goal", goal) != ".":
        return None
    observed = service._latest_test_result(project, task) or {}
    if (not observed.get("executed_by_host") or observed.get("returncode") != 4 or observed.get("passed")
            or not same_command(observed.get("command"), command)
            or f"ERROR: file or directory not found: {path.as_posix()}" not in (observed.get("stderr") or "").splitlines()):
        return None
    access = service.get_project_access(project)
    approval = service.store.one("SELECT project_access,scope FROM goal_approvals WHERE id=? AND plan_sha256=?",
                                 (phase["approval_id"], phase["plan_sha256"]))
    if (not approval or "working_directory" in json.loads(approval["scope"])
            or access["mode"] != "read-write" or not access["authorization_id"]
            or json.loads(approval["project_access"]).get("authorization_id") != access["authorization_id"]):
        return None
    request, _, _, _ = service._bound_phase(phase)
    if request["cancelled"] or request["current_version"] != phase["plan_version"] or phase_check(service, phase) != command:
        return None
    parent = Path(access["root"])
    builder = service._last_builder_row(phase)
    if (not builder or builder["status"] != "SUCCEEDED" or builder["worktree"] != str(parent)
            or json.loads(builder["options"]).get("workspace_mode") != "project"
            or safe_path(parent, path.as_posix()).exists() or service._host_test_skipped(project, task)):
        return None
    directory = service.choose_repository(project, request["requirement"])
    if directory == "." or f"{parent.name}/{directory}" not in request["requirement"].replace("\\", "/"):
        return None
    root = service._repository_root(project, directory)
    if not safe_path(root, path.as_posix()).is_file() or service.git_revision(root) == "UNBORN":
        return None
    return root, builder["id"]


def reported_changes(root, builder):
    """Only consider files named by the developer and written during that execution."""
    report = json.loads(builder["result"]).get("report") or {}
    notes = "\n".join([report.get("summary") or "", *(report.get("context_updates") or [])])
    start, end = (datetime.fromisoformat(builder[key]).timestamp() for key in ("created", "finished"))
    paths = []
    for path in changed_paths(root):
        target = safe_path(root, path)
        if (target.is_file() and start <= target.stat().st_mtime <= end
                and re.search(r"(?<![a-zA-Z0-9_.-])" + re.escape(target.name) + r"(?![a-zA-Z0-9_.-])", notes)):
            paths.append(path)
    return _content_marks(root, paths[:80])


def recover(service, phase, escalation, *, waiting):
    try:
        match = candidate(service, phase, escalation)
    except (BridgeError, OSError):
        return False
    if not match:
        return False
    root, execution_id = match
    project, goal, task = phase["project_id"], phase["goal_id"], phase["task_id"]
    parent = Path(service.project(project)["root"])
    directory = root.relative_to(parent).as_posix()
    builder = service.store.one("SELECT * FROM agent_executions WHERE id=?", (execution_id,))
    reported = reported_changes(root, builder)
    tests = snapshot_of_tests(root)
    head = service.git_revision(root)
    # Preserve the original approvals, failed attempt, worker cwd and original Git baseline.
    # Claim both scopes and schedule one normal host recheck in the same transaction.
    with service.store.transaction() as conn:
        row = conn.execute(
            "SELECT g.status,g.reason,g.detail,p.status AS phase_status,p.reason AS phase_reason "
            "FROM goal_runs g JOIN goal_phase_runs p ON p.goal_run_id=g.id "
            "JOIN goals d ON d.project_id=g.project_id AND d.id=g.goal_id "
            "WHERE p.id=? AND d.current_version=g.plan_version AND g.plan_sha256=p.plan_sha256 "
            "AND g.approval_id=p.approval_id AND d.cancelled IS NULL", (phase["id"],)).fetchone()
        if not row:
            return False
        if waiting:
            if (row["status"] != "WAITING_USER" or row["reason"] != "PLAN_REVISION_NEEDED"
                    or json.loads(row["detail"])["phase_run_id"] != phase["id"]
                    or row["phase_status"] != "NEEDS_HUMAN" or row["phase_reason"] != "PM_NEEDS_HUMAN"):
                return False
        elif row["status"] != "RUNNING" or row["phase_status"] != "RUNNING":
            return False
        if conn.execute(
            "SELECT 1 FROM work_repositories WHERE project_id=? AND ((kind='goal' AND work_id=?) OR "
            "(kind='task' AND work_id=?)) UNION ALL SELECT 1 FROM goal_phase_runs WHERE project_id=? AND goal_id=? "
            "AND id<>? UNION ALL SELECT 1 FROM goal_plan_runs WHERE project_id=? AND goal_id=? AND status IN "
            "('QUEUED','RUNNING') UNION ALL SELECT 1 FROM task_controls WHERE project_id=? AND task_id=? "
            "AND (paused OR stop_requested) UNION ALL SELECT 1 FROM agent_executions WHERE project_id=? AND "
            "status IN ('QUEUED','RUNNING') UNION ALL SELECT 1 FROM host_test_runs WHERE project_id=? AND status='RUNNING'",
            (project, goal, task, project, goal, phase["id"], project, goal, project, task, project, project)).fetchone():
            return False
        if not conn.execute("SELECT 1 FROM flow_escalations WHERE id=? AND status='OPEN'", (escalation["id"],)).fetchone():
            return False
        service.pin_repository(conn, project, "goal", goal, directory)
        service.pin_repository(conn, project, "task", task, directory)
        detail = {"run_id": phase["id"], "task_id": task, "phase_id": phase["phase_id"],
                  "working_directory": directory, "head": head, "execution_id": execution_id, "escalation_id": escalation["id"]}
        service._event(conn, project, goal, "repository_located", "system", {**detail, "reported": reported})
        conn.execute("UPDATE flow_escalations SET detail=json_set(detail,'$.tests',json(?)) WHERE id=?",
                     (canonical(tests), escalation["id"]))
        if waiting:
            stamp = now()
            conn.execute("UPDATE goal_runs SET status='RUNNING',reason=NULL,detail=NULL,resume_to=NULL,updated=? "
                         "WHERE id=?", (stamp, phase["goal_run_id"]))
            conn.execute("UPDATE goal_phase_runs SET status='RUNNING',reason=NULL,detail=NULL,resume_to=NULL,"
                         "active_since=?,updated=? WHERE id=?", (stamp, stamp, phase["id"]))
        service._event(conn, project, goal, "phase_run_resumed", "system",
                       {**detail, "detail": {"recheck": escalation["id"]}})
    return True


def recover_waiting(service):
    """One startup pass, outside the request thread. Pauses and explicit directory choices stay put."""
    for phase in service.store.all(
            "SELECT p.* FROM goal_phase_runs p JOIN goal_runs g ON p.goal_run_id=g.id "
            "WHERE g.status='WAITING_USER' AND g.reason='PLAN_REVISION_NEEDED' AND p.status='NEEDS_HUMAN' "
            "AND p.reason='PM_NEEDS_HUMAN'"):
        try:
            stop = service.store.one("SELECT * FROM flow_escalations WHERE project_id=? AND task_id=? "
                                     "AND status='OPEN' ORDER BY created DESC LIMIT 1",
                                     (phase["project_id"], phase["task_id"]))
            if stop and recover(service, phase, stop, waiting=True):
                service.wake_phase_run(phase["id"])
                service.wake_goal_run(phase["goal_run_id"])
        except (BridgeError, OSError, ValueError):
            continue
