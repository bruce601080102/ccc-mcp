"""Recover only the short gap between a passed local check and a single task's reviewer."""

import hashlib
import json

import portalocker

from ..adapters.git import revision, working_files
from ..infra.errors import BridgeError, PermissionDenied
from ..infra.security import canonical
from . import task_quality
from .flows import BUILDER_ROLES


def signature(hub, source, flow, index, pointer):
    """Fail closed. Bind evidence to this execution, context, reviewer, command and workspace."""
    if (not task_quality.supported(flow) or not flow.get("project_chat")
            or source["adapter"] != "real" or pointer["adapter"] != "real"
            or source["status"] != "SUCCEEDED" or source["role"] not in BUILDER_ROLES
            or source["role_ref"] or not source["worktree"] or index + 1 >= len(flow["steps"])):
        return None
    next_step = flow["steps"][index + 1]
    runtime = next_step.get("runtime_override") or next_step.get("runtime") or {}
    report = json.loads(source["result"] or "{}").get("report") or {}
    if (next_step["role"] != "REVIEW" or next_step.get("role_ref")
            or (next_step.get("provider_override") or runtime.get("provider")) not in ("claude", "codex")
            or not report or report.get("simulated") or report.get("needs_revision")):
        return None
    project, task = source["project_id"], source["task_id"]
    try:
        if (hub._phase_run_of_task(project, task) or hub.latest(project)["version"] != pointer["context_version"]
                or hub.get_project_access(project)["mode"] != "read-write"):
            return None
        settings = hub.work_settings(project, task_id=task)
        root = hub.verified_workspace(source)
        digest = hashlib.sha256(canonical([source["id"], pointer["context_version"], flow, index,
                                           settings.get("test_command"), settings.get("runtime"),
                                           str(root), revision(root)]).encode())
        for name, path in working_files(root):
            if isinstance(path, bytes):
                content = hashlib.sha256(path)
            else:
                with path.open("rb") as stream:
                    content = hashlib.file_digest(stream, "sha256")
            digest.update(name.encode() + b"\0" + content.digest())
        return digest.hexdigest()
    except (OSError, ValueError, PermissionDenied, BridgeError):
        return None


def checkpoint(hub, source, flow, index, pointer, before, evidence):
    if not (before and evidence.get("executed_by_host") and evidence.get("passed") is True):
        return
    if any(evidence.get(k) for k in ("interrupted", "runtime_blocked", "no_tests_collected")):
        return
    if signature(hub, source, flow, index, pointer) == before:
        proof = hashlib.sha256(canonical([before, evidence]).encode()).hexdigest()
        hub.store.execute("UPDATE agent_executions SET options=json_set(options,'$.review_handoff',?) "
                          "WHERE id=?", (proof, source["id"]))


def evidence_for(hub, source, signature):
    proof = json.loads(source["options"]).get("review_handoff")
    if proof and signature:
        evidence = hub._latest_test_result(source["project_id"], source["task_id"])
        if hashlib.sha256(canonical([signature, evidence]).encode()).hexdigest() == proof:
            return evidence


def waiting(hub):
    return {row["id"] for row in hub.store.all(
        "SELECT e.id FROM pending_dispatch p JOIN agent_executions e ON e.id=p.source_execution_id "
        "WHERE e.status='SUCCEEDED' AND json_extract(e.options,'$.review_handoff') IS NOT NULL "
        "AND json_extract(e.options,'$.review_retried') IS NULL")}


def recover(hub, execution_id):
    """Exactly one recovery attempt, through the same dispatch path. Never re-run a builder or test."""
    with hub.store.transaction() as conn:
        row = conn.execute(
            "SELECT project_id,task_id FROM agent_executions WHERE id=?", (execution_id,)
        ).fetchone()
        if not row:
            return False
        project, task = row["project_id"], row["task_id"]
        hub._require_task_runnable(project, task, conn)
        if not conn.execute(
            "UPDATE agent_executions SET options=json_set(options,'$.review_retried',1) "
            "WHERE id=? AND status='SUCCEEDED' AND json_extract(options,'$.review_handoff') IS NOT NULL "
            "AND json_extract(options,'$.review_retried') IS NULL AND id=("
            "SELECT id FROM agent_executions WHERE project_id=? AND task_id=? ORDER BY created DESC,rowid DESC LIMIT 1)",
            (execution_id, project, task),
        ).rowcount:
            return False
    pointer = hub._pending_dispatch_row(project, task)
    if (not pointer or pointer["source_execution_id"] != execution_id
            or hub.task(project, task)["state"] != "AWAITING_PM_REVIEW"
            or hub._host_test_in_progress(project, task)):
        return False
    hub._require_task_runnable(project, task)
    return bool(hub._flow_advance(project, pointer, recovering=True).get("next_execution"))


def resume(hub, execution_id):
    lock = hub.home / "locks" / f"{execution_id}.lock"
    lock.parent.mkdir(exist_ok=True)
    try:
        with portalocker.Lock(lock, timeout=0):
            return recover(hub, execution_id)
    except portalocker.exceptions.LockException:
        return False


def watch(hub, previous):
    """Two consecutive idle samples also cover a process dying before it can launch recovery."""
    idle = {key for key in waiting(hub) if not hub._worker_still_settling(key)}
    for key in idle & previous:
        try:
            resume(hub, key)
        except (PermissionDenied, BridgeError):
            continue
    return idle
