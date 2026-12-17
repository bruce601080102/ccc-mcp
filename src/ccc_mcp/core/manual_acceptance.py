"""A human verification step never starts an agent, even on the target platform."""
import json
import platform
import re

from ..adapters.storage import event, now
from ..infra.errors import BridgeError
from ..infra.security import canonical

SYSTEMS = {"Windows": r"windows|win32|win64",
           "macOS": r"macos|darwin|\bmac\b", "Linux": r"linux"}


def manual_only(stage):
    checks = stage["acceptance"]
    if not checks or any(item["verify"]["kind"] != "manual" for item in checks):
        return False
    # An implementation stage can have only manual checks too. Require an explicit human handoff.
    title = stage["title"]
    if re.search(r"開發|實作|开发|实现|修正|建置|\b(?:implement|build|fix|develop)\b", title, re.I):
        return False
    descriptions = " ".join(item["verify"].get("description") or "" for item in checks)
    return bool(re.search(r"人工驗收|人工验收|實機驗收|实机验收|手動驗收|手动验收|人工確認|人工检查|"
                          r"manual (?:acceptance|verification|check|test)|human (?:acceptance|verification)|"
                          r"驗收（人工）|验收（人工）|實機測試|实机测试|人工測試|手動測試|手动测试|"
                          r"\b(?:windows|linux|macos) (?:acceptance|verification)\b", title, re.I)
                or re.search(r"由人員|由使用者|由用户|human.only|must be performed by a person", descriptions, re.I))


def instructions(stage):
    host = platform.system()
    host = "macOS" if host == "Darwin" else host
    criteria = [item["statement"] for item in stage["acceptance"]]
    target = " ".join([stage["title"], *criteria, *(item["verify"].get("description") or ""
                                                   for item in stage["acceptance"])])
    systems = [name for name, pattern in SYSTEMS.items() if re.search(pattern, target, re.I)]
    if not systems:
        systems = [name for name, pattern in SYSTEMS.items() if re.search(pattern, stage["scope"], re.I)]
    return {"host": host, "targets": systems, "different_host": bool(systems and host not in systems),
            "instructions": stage["scope"], "checks": criteria, "outputs": stage["outputs"]}


def finish(service, phase, identity, evidence):
    from .phase_runner import _clean_note

    if not isinstance(evidence, str) or not (note := _clean_note(evidence)):
        raise BridgeError("Enter the actual checks and results before confirming.")
    project, goal, task = phase["project_id"], phase["goal_id"], phase["task_id"]
    _, _, stage, _, approval = service._approved_phase(project, goal, phase["phase_id"])
    if approval["id"] != phase["approval_id"] or not manual_only(stage):
        raise BridgeError("The approved checks changed.")
    with service.store.transaction() as conn:
        if not service._set_status(
                phase["id"], "PASSED", expect=("AWAITING_ACCEPTANCE",), reason="PASSED_WITH_ACCEPTANCE",
                actor=identity, kind="phase_run_passed", transaction=conn,
                detail={"accepted_by": identity, "manual_evidence": note,
                        "accepted_criteria": [item["id"] for item in stage["acceptance"]]}):
            raise BridgeError("This stage is no longer waiting for acceptance.")
        if conn.execute("UPDATE tasks SET state='COMPLETED' WHERE project_id=? AND id=? AND state='CREATED'",
                        (project, task)).rowcount:
            event(conn, project, task, "CREATED", "COMPLETED", "Manual acceptance recorded")
    if phase["goal_run_id"]:
        service._notify_goal_run(phase["goal_run_id"])
    return service.get_phase_run(project, phase["id"])


def restore(service, project, run_id):
    """Explicit legacy recovery only. Preserve the cancelled agent task as historical evidence."""
    run = service._owned(project, run_id)
    goal = run["goal_id"]
    phase = service._phase_run(json.loads(run["detail"])["phase_run_id"])
    _, _, stage, _, approval = service._approved_phase(project, goal, phase["phase_id"])
    if (run["status"] != "EXHAUSTED" or run["reason"] != "TIME_BUDGET"
            or phase["goal_run_id"] != run_id or phase["status"] != "EXHAUSTED" or phase["reason"] != "TIME_BUDGET"
            or not manual_only(stage) or phase["approval_id"] != approval["id"] or run["approval_id"] != approval["id"]
            or not set(stage["depends_on"]) <= {item["phase_id"] for item in service._ledger(run_id)}):
        raise BridgeError("Only a timed-out manual check with its original approval can be restored.")
    stamp = now()
    detail = {"phase_id": phase["phase_id"], "phase_run_id": phase["id"], "phase_reason": "MANUAL_CHECK",
              "manual": instructions(stage)}
    with service.store.transaction() as conn:
        if conn.execute(
                "SELECT 1 FROM goal_runs WHERE project_id=? AND status IN ('RUNNING','PAUSED','WAITING_USER','VERIFYING') "
                "UNION ALL SELECT 1 FROM goal_phase_runs WHERE project_id=? AND status IN "
                "('STARTING','RUNNING','PAUSED','NEEDS_HUMAN','AWAITING_ACCEPTANCE') "
                "UNION ALL SELECT 1 FROM goal_events WHERE project_id=? AND goal_id=? AND kind='goal_restart_prepared' "
                "UNION ALL SELECT 1 FROM goal_plan_runs WHERE project_id=? AND goal_id=? AND status IN ('QUEUED','RUNNING')",
                (project, project, project, goal, project, goal)).fetchone():
            raise BridgeError("There is other work in progress or a replacement goal.")
        current = service._goal(conn, project, goal)
        if current["cancelled"] or current["current_version"] != run["plan_version"]:
            raise BridgeError("The goal or plan changed.")
        service._event(conn, project, goal, "manual_check_restored", service._goal_actor(),
                       {"goal_run_id": run_id, "run_id": phase["id"], "stamp": stamp,
                        "previous_goal": run["detail"], "previous_phase": phase["detail"],
                        "goal_finished": run["finished"], "phase_finished": phase["finished"]})
        for table, key, status in (("goal_phase_runs", phase["id"], "AWAITING_ACCEPTANCE"),
                                   ("goal_runs", run_id, "WAITING_USER")):
            if not conn.execute(
                    f"UPDATE {table} SET status=?,reason='MANUAL_CHECK',detail=?,finished=NULL,updated=? "
                    "WHERE id=? AND status='EXHAUSTED' AND reason='TIME_BUDGET'",
                    (status, canonical(detail), stamp, key)).rowcount:
                raise BridgeError("The goal or plan changed.")
    return service.get_goal_run(project, run_id)
