"""Goal runs (Stage C): the supervisor that carries one approved goal from its first phase to a verified end.

A goal run does not run agents and is not a second engine. It owns a few decisions the Stage B phase
runner cannot make, because they are about the *goal*: which phase is next (the plan's dependency graph
decides, never the phase number), what a finished phase hands on to the next one, and whether the whole
goal is done. Every phase is started through `PhaseHub.start_phase_run`, so the Task/Workflow engine,
Agent Studio roles, the project's authorization, Review Gate, Host Test and the per-phase repair loop
are exactly the ones Stage B uses.

Who keeps it moving (this is the honest answer to "is it autonomous?"):

* Not a resident daemon. Each time something changes (an execution ends, a phase run changes state, a
  person acts) a short `ccc_mcp.goal_run_worker` process is started. It takes the goal run's file lock,
  reads the durable state, makes the next decision, acts, looks again if it was woken meanwhile, and
  exits. Closing the browser changes nothing: the chain does not run through the browser.
* If every process dies (a reboot, `kill -9`), nothing wakes the run by itself. It resumes when the web
  console starts or its watchdog sees it stalled, or when `ccc-mcp goal run-recover` is run. Until then
  the goal run is simply waiting in SQLite, and it says so (`stalled`).
* One supervisor per goal run: the file lock. A second worker finds it held and leaves; the wake it
  carried is noticed by the first before it lets go.

What it will not do, whatever a model says or a caller asks:

* start a phase that is not in the plan version a person approved, whose dependencies have not passed,
  or while another phase of the project is open; run two phases at once;
* run any command from the plan or from a model. The host runs only the operator's configured test
  command, in phases and in the final verification;
* take a new budget when a new phase begins: the budget is frozen when the run starts and counted over
  the whole goal (see `PhaseHub.goal_usage`);
* commit, push, release or deploy; widen a provider's permissions; change the requirement or the
  acceptance criteria; or change the approved plan. A model can only *suggest* a different plan: it
  becomes a new version, and a run continues under it only after a person approves that exact version;
* call the goal passed because every phase says PASSED. The whole project is tested again, and the
  checks listed in core/goal_verify.py must also hold.
"""

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import uuid
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path

import portalocker

from ..adapters.storage import decode, now, reads
from ..infra.config import LONG_TEXT
from ..infra.errors import BridgeError, PermissionDenied
from ..infra.security import canonical, redact, reject_secrets
from ..infra.telemetry import sign_in_tool, unusable_model
from . import experience_actions, run_policy
from .context import identifier
from .design_review import checked_design_points
from .flows import (
    BUILDER_ROLES,
    GATE_ROLES,
    SEVERITY_RANK,
    finding_kind,
    is_accepted,
    is_environment,
    parse_findings,
    skips_code_test,
)
from .goal_plan import DEFAULT_BUDGET
from .goal_repair import failure_signature, protected_changes, settings_changes
from .goal_security import GoalSecurityMixin
from .goal_verify import GoalVerifyMixin, changed_paths, tree_digest
from .host_test_run import stop_process
from .phase_runner import REASONS as PHASE_REASONS
from .phase_runner import BudgetExhausted, asks_the_person, phase_requirement
from .roles import ROLE_CATALOG
from .tasks import REDO_NOW_ERROR

ACTIVE = ("RUNNING", "VERIFYING")
LIVE = ("RUNNING", "VERIFYING", "WAITING_USER", "PAUSED")
TERMINAL = ("PASSED", "EXHAUSTED", "FAILED", "CANCELLED")
PHASE_ACTIVE = ("STARTING", "RUNNING")
# A phase stopped because an AI tool did not run, not because of what was built.
TOOL_STOPS = ("PM_QUOTA", "PM_UNAVAILABLE", "PM_TIMEOUT", "PM_INVALID_OUTPUT", "QUOTA_EXHAUSTED",
              "PROVIDER_UNAVAILABLE")
NOTE_MAX = LONG_TEXT
REVISION_MAX = LONG_TEXT      # what the planner is told when a plan is revised; goals.REQUEST_MAX

# reason code -> (what a person reads, can `resume` move it on)
GOAL_REASONS = {
    "MANUAL_CHECK": PHASE_REASONS["MANUAL_CHECK"],
    "TIME_BUDGET": PHASE_REASONS["TIME_BUDGET"],
    "CHATGPT_HANDOFF": PHASE_REASONS["CHATGPT_HANDOFF"],
    "PRE_IMPLEMENTATION_REVIEW": PHASE_REASONS["PRE_IMPLEMENTATION_REVIEW"],
    "PAUSED_BY_USER": ("Paused by a person.", True),
    "PHASE_CHECKPOINT": ("A phase passed. Look at what it produced, then continue.", True),
    "PHASE_NEEDS_PERSON": ("A phase stopped and needs a person. Deal with it, then resume.", True),
    "PHASE_AWAITING_ACCEPTANCE": (
        "A phase passed its tests, and some of its criteria can only be judged by a person.", False),
    # Only what a page is told, never stored: asking for a new plan ended the stage the run was stopped on.
    "STAGE_REPLACED": (
        "The stage this run was stopped on was withdrawn for a new plan. Nothing is running until a plan "
        "is approved and the run is resumed.", False),
    "PLAN_CHANGED": (
        "The goal's plan is not the version this run was started with, so the approval it runs under "
        "no longer covers it. A person has to approve the new version.", True),
    "PLAN_REVISION_NEEDED": (
        "The Delivery PM says this cannot be finished inside the approved plan. A revised plan needs "
        "a person's approval before anything continues.", True),
    "FINAL_ACCEPTANCE_NEEDED": (
        "Every check the computer can do passed. Some final criteria can only be judged by a person.",
        False),
    "EXCEPTIONS_RECORDED": ("Exceptions recorded. The remaining acceptance checks still apply.", False),
    "VERIFICATION_NEEDS_PERSON": (
        "The tests pass, but something around them needs a person's decision before the goal can be "
        "accepted.", False),
    "FINAL_VERIFICATION_FAILED": (
        "The project tests failed. Progress is saved and automatic repairs have stopped.", False),
    "ENVIRONMENT_BLOCKED": ("The test environment is blocked; a code change cannot fix it.", True),
    "HOST_TEST_UNSAFE": ("A host test may still be running; it was not run again.", True),
    "HOST_TEST_INTERRUPTED": ("Whole-project tests were interrupted. Passed stages are saved. "
                              "Resume to check the previous results and run tests only if needed.", True),
    "SUPERVISOR_ERROR": ("The supervisor met something unexpected and stopped to be safe.", True),
    "PHASE_CANCELLED": ("A phase run was cancelled, so the goal cannot be completed as planned.", False),
    "GOAL_CANCELLED": ("The goal was cancelled.", False),
    "DEPENDENCY_DEADLOCK": ("No phase can start: the remaining ones depend on a phase that did not pass.", False),
    "PASSED": ("Every phase passed and the whole project passed the final verification.", False),
    "PASSED_WITH_ACCEPTANCE": ("A person accepted the final result.", False),
    "SECURITY_REVIEW_READY": (
        "The security review is done. Choose the problems to fix, or finish the goal.", False),
    "CANCELLED_BY_USER": ("Cancelled by a person.", False),
}
# A goal run stopped for these is waiting on the phase run named in its detail, and moves on by itself
# when that phase run does (a person may act on the phase directly, not only through the goal).
PHASE_DERIVED = {"MANUAL_CHECK", "PHASE_NEEDS_PERSON", "PHASE_AWAITING_ACCEPTANCE", "PAUSED_BY_USER", "CHATGPT_HANDOFF"}


_FAILED_TEST = re.compile(r"^(?:--- FAIL: (\S+)|FAILED (\S+)|not ok \d+ (?:- )?(.+))")


def failed_tests(lines):
    """The failed tests named in a test run's failing lines (Go, pytest, TAP), each once and in order."""
    names = []
    for line in lines or []:
        match = _FAILED_TEST.match(str(line).strip())
        name = match and next(group for group in match.groups() if group)
        if name and name not in names:
            names.append(name)
    return names


def reason_text(code):
    if code in GOAL_REASONS:
        return GOAL_REASONS[code][0]
    if code in PHASE_REASONS:
        return PHASE_REASONS[code][0]
    return code or ""


def plan_budget(plan):
    """The budget a plan declares, capped. Frozen into the goal run when it starts."""
    budget = {key: plan.get("budget", {}).get(key, DEFAULT_BUDGET[key]) for key in DEFAULT_BUDGET}
    return {key: int(budget[key]) for key in DEFAULT_BUDGET}


# What a stage changed that used to stop it. Now it carries on and the owner is only told.
_FILE_NOTE_WORDS = {
    "zh-TW": {"settings": "這一階段改了測試或 CI 設定，工作沒有停下來：",
              "comments": "這些檔案的原有註解不見了，或沒辦法自動檢查，工作沒有停下來："},
    "ch": {"settings": "这一阶段改了测试或 CI 设置，工作没有停下来：",
           "comments": "这些文件的原有注释不见了，或没办法自动检查，工作没有停下来："},
    "en": {"settings": "This stage changed test or CI settings; the work was not stopped: ",
           "comments": "Comments in these files are gone or could not be checked; the work was not stopped: "},
}


def _json(value, default=None):
    try:
        return json.loads(value) if value else default
    except ValueError:
        return default


def _note(value):
    if value is None or not str(value).strip():
        return ""
    text = str(value).replace("\r\n", "\n").strip()
    if len(text) > NOTE_MAX:
        raise BridgeError(f"Note must be at most {NOTE_MAX} characters")
    reject_secrets(text)
    return text


class StaleVerification(BridgeError):
    """What was verified is not what is in the project now. `changed` names some files edited since."""

    def __init__(self, message, changed=()):
        super().__init__(message)
        self.changed = list(changed)


def _changed_after(root, finished):
    """Up to five changed files that were written after the verification finished, to tell the person which."""
    try:
        since = datetime.fromisoformat(finished).timestamp()
        names = [path for path in changed_paths(root)
                 if (Path(root) / path).is_file() and (Path(root) / path).stat().st_mtime > since]
    except (TypeError, ValueError, OSError, BridgeError):
        return []
    return names[:5]


class GoalRunHub(GoalVerifyMixin, GoalSecurityMixin):
    # Which adapter goal runs use when the caller does not say. Tests and demos set "fake".
    goal_adapter_default = "real"
    # A run nobody is working on is woken after a few seconds, by itself. Only one that stays quiet this long after
    # that is shown as stopped: a person should not see a red card for the gap between two steps.
    goal_wake_seconds = 8
    goal_stall_seconds = 90

    # ---- small readers ----------------------------------------------------------------------------

    def _goal_run(self, run_id):
        row = self.store.one("SELECT * FROM goal_runs WHERE id=?", (run_id,))
        if not row:
            raise BridgeError("Goal run not found")
        return row

    def _event_now(self, run, kind, detail, actor="system"):
        with self.store.transaction() as conn:
            self._event(conn, run["project_id"], run["goal_id"], kind, actor, detail)

    def _goal_lock_path(self, run_id):
        path = self.home / "locks" / f"goalrun-{run_id}.lock"
        path.parent.mkdir(exist_ok=True)
        return path

    def _supervisor_alive(self, run_id):
        try:
            with portalocker.Lock(self._goal_lock_path(run_id), timeout=0):
                return False
        except portalocker.exceptions.LockException:
            return True

    def _plan_version_row(self, run):
        return self.store.one(
            "SELECT * FROM goal_plan_versions WHERE project_id=? AND goal_id=? AND version=?",
            (run["project_id"], run["goal_id"], run["plan_version"]))

    def _relevant_phase_runs(self, run, plan):
        """The goal's phase runs that belong to the plan this run is bound to, plus its integration
        fixes. A cancelled run of a phase that a revised plan no longer has is history, not state."""
        ids = {phase["id"] for phase in plan["phases"]}
        return [
            row for row in self.store.all(
                "SELECT * FROM goal_phase_runs WHERE project_id=? AND goal_id=? ORDER BY created, id",
                (run["project_id"], run["goal_id"]))
            if (row["kind"] or "PLAN") == "INTEGRATION" or row["phase_id"] in ids
        ]

    # ---- state changes ---------------------------------------------------------------------------

    def _set_goal_status(
        self, run_id, new, *, expect=None, reason=None, detail=None, resume_to=None, kind=None,
        actor="system", transaction=None,
    ):
        """Move a goal run to `new` if it is still in one of the `expect` statuses; the one place a
        goal run's status changes. Verification time is accounted for here. Returns True when it
        moved."""
        stamp = now()
        with (nullcontext(transaction) if transaction is not None else self.store.transaction()) as conn:
            row = conn.execute("SELECT * FROM goal_runs WHERE id=?", (run_id,)).fetchone()
            if not row:
                raise BridgeError("Goal run not found")
            reclassify = (new == "WAITING_USER" and row["reason"] == "FINAL_VERIFICATION_FAILED"
                          and reason == "EXCEPTIONS_RECORDED" and kind == "goal_exception_recorded")
            if (row["status"] == new and not reclassify) or (expect and row["status"] not in expect):
                return False
            if row["status"] in TERMINAL:
                return False
            seconds, since = row["active_seconds"] or 0.0, row["active_since"]
            if row["status"] == "VERIFYING" and since:
                seconds += max(0.0, (datetime.now(UTC) - self._clock(since)).total_seconds())
                since = None
            since = (since or stamp) if new == "VERIFYING" else None
            conn.execute(
                "UPDATE goal_runs SET status=?,reason=?,detail=?,resume_to=?,active_seconds=?,"
                "active_since=?,updated=?,finished=? WHERE id=?",
                (new, reason, canonical(detail) if detail is not None else None, resume_to, seconds,
                 since, stamp, stamp if new in TERMINAL else None, run_id))
            self._event(
                conn, row["project_id"], row["goal_id"], kind or f"goal_run_{new.lower()}", actor,
                {"goal_run_id": run_id, "from": row["status"], "to": new, "reason": reason,
                 "detail": detail})
        if new == "PASSED" and transaction is None:
            if not self.store.one("SELECT 1 FROM experience_runs WHERE kind='goal' AND source=?", (run_id,)):
                self.after_acceptance(row["project_id"], "goal", row["goal_id"])
        return True

    # ---- starting ----------------------------------------------------------------------------------

    def start_goal_run(
        self, project_id, goal_id, *, adapter=None, fake_scenario="success", pm_provider=None,
        pm_scenario="success", pm_timeout=300, allow_chatgpt=False, spawn=True,
        confirm_each_phase=False, security_review=None,
    ):
        """Start the whole approved goal, on purpose. One call, one run: calling it again returns the
        run that exists and creates nothing. Everything that could stop it half way is checked first."""
        self.project(project_id)
        goal_id = identifier(goal_id)
        adapter = adapter or self.goal_adapter_default
        if adapter not in {"real", "fake"}:
            raise BridgeError("Unsupported adapter")
        if not isinstance(pm_timeout, int) or isinstance(pm_timeout, bool) or not 5 <= pm_timeout <= 900:
            raise BridgeError("pm_timeout must be 5 to 900 seconds")
        existing = self.store.one(
            "SELECT * FROM goal_runs WHERE project_id=? AND goal_id=?", (project_id, goal_id))
        if existing:
            if existing["status"] in ACTIVE and spawn:
                self.wake_goal_run(existing["id"])
            return {**self.get_goal_run(project_id, existing["id"]), "already_started": True}

        goal, version, _, plan, approval = self._approved_phase(project_id, goal_id, "-", synthetic={})
        saved = json.loads(goal["role_settings"] or "{}")
        overrides = saved.get("roles", {})
        others = self.store.one(
            "SELECT r.goal_id, r.status, g.title FROM goal_runs r JOIN goals g ON g.project_id=r.project_id "
            "AND g.id=r.goal_id WHERE r.project_id=? AND r.goal_id<>? AND r.status IN "
            "('RUNNING','WAITING_USER','PAUSED','VERIFYING')", (project_id, goal_id))
        if others:
            waiting = others["status"] in ("WAITING_USER", "PAUSED")
            raise BridgeError(
                f"Goal {others['goal_id']} ({others['title']}) is still open in this project"
                f"{', waiting for you' if waiting else ''}. One goal at a time works on "
                "the project's files; stop it first (the Start execution page has a button for that)")
        open_phase = self.store.one(
            "SELECT goal_id,phase_id,status FROM goal_phase_runs WHERE project_id=? AND status IN "
            "('STARTING','RUNNING','PAUSED','NEEDS_HUMAN','AWAITING_ACCEPTANCE')", (project_id,))
        if open_phase:
            raise BridgeError(
                f"Phase {open_phase['phase_id']} of {open_phase['goal_id']} is still open; finish or "
                "cancel it first")
        if self.store.one(
            "SELECT 1 FROM goal_phase_runs WHERE project_id=? AND goal_id=? AND plan_sha256<>?",
            (project_id, goal_id, version["sha256"])):
            raise BridgeError(
                "A phase of this goal already ran under an older plan version. Start the goal run "
                "only on the plan that run was approved under")
        # What the request or the specification says about the language decides the project's runtime
        # before anything is checked against it. Document-only goals run no code, so they leave it be.
        runtime_auto = test_auto = None
        from .manual_acceptance import manual_only
        from .task_checks import final_check, pytest_path, select_check

        checks = [select_check(p["acceptance"], []) for p in plan["phases"]
                  if not skips_code_test(p) and not manual_only(p)]
        if checks and not all(pytest_path(command) for command in checks):
            runtime_auto = self.auto_configure_runtime(project_id, goal["requirement"], plan, goal_id)
            test_auto = self.auto_configure_test_command(project_id, goal["requirement"], plan, goal_id)
        access, test_command = None, None
        for phase in plan["phases"]:
            try:
                access, test_command, *_ = self.check_phase_runnable(
                    project_id, goal, phase, adapter, phase_requirement(goal, phase),
                    version=version, role_overrides=overrides, allow_chatgpt=allow_chatgpt)
            except (BridgeError, PermissionDenied) as exc:
                raise type(exc)(f"Phase {phase['id']} cannot run: {exc}") from None
        test_command = final_check(plan, self.work_settings(project_id, goal_id=goal_id).get("test_command"))
        pm = self._planning_settings(project_id, pm_provider, adapter, override=saved.get("planner"), allow_chatgpt=True)
        if adapter == "fake":
            pm = {**pm, "scenario": pm_scenario}
        root = self.goal_root(project_id, goal_id)
        tree = tree_digest(root)
        base = {"head": tree["head"], "tree_digest": tree["digest"], "dirty": changed_paths(root)}
        goal_path = self.repository_path(project_id, "goal", goal_id)
        if goal_path != ".":
            base["working_directory"] = goal_path
        run_id = "GORUN-" + uuid.uuid4().hex[:16]
        actor = self._goal_actor()
        stamp = now()
        budget = plan_budget(plan)
        try:
            with self.store.transaction() as conn:
                current = self._goal(conn, project_id, goal_id)
                if (current["current_version"], current["role_settings"], current["cancelled"]) != (
                    version["version"], goal["role_settings"], goal["cancelled"]
                ):
                    raise BridgeError("The plan or goal role settings changed. Review them and try again.")
                conn.execute(
                    "INSERT INTO goal_runs(id,project_id,goal_id,plan_version,plan_sha256,approval_id,"
                    "adapter,fake_scenario,pm_settings,pm_timeout,test_command,budget,base,status,"
                    "creator,created,updated,role_overrides,allow_chatgpt,confirm_each,security_review) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,'RUNNING',?,?,?,?,?,?,?)",
                    (run_id, project_id, goal["id"], version["version"], version["sha256"],
                     approval["id"], adapter, fake_scenario if adapter == "fake" else None,
                     canonical(pm), pm_timeout, canonical(list(test_command or [])), canonical(budget),
                     canonical(base), actor, stamp, stamp, canonical(overrides),
                     "yes" if allow_chatgpt else None, "yes" if confirm_each_phase else None,
                     "yes" if security_review else None))
                self._event(
                    conn, project_id, goal["id"], "goal_run_started", actor,
                    {"goal_run_id": run_id, "plan_version": version["version"],
                     "plan_sha256": version["sha256"], "approval_id": approval["id"],
                     "budget": budget, "test_command": list(test_command or []),
                     "project_authorization": access["authorization_id"],
                     "phases": [p["id"] for p in plan["phases"]], "base": base,
                     **({"runtime_auto": runtime_auto} if runtime_auto and runtime_auto["status"] == "configured" else {}),
                     **({"test_command_auto": test_auto} if test_auto and test_auto["status"] == "configured" else {})})
        except sqlite3.IntegrityError:
            winner = self.store.one(
                "SELECT id FROM goal_runs WHERE project_id=? AND goal_id=?", (project_id, goal_id))
            if not winner:
                raise
            return {**self.get_goal_run(project_id, winner["id"]), "already_started": True}
        if spawn:
            self.wake_goal_run(run_id)
        return {**self.get_goal_run(project_id, run_id), "already_started": False}

    def _open_phase_run(self, project_id, goal_id):
        """The stage that is not over yet. One waiting for acceptance counts: it can still be sent back to its
        developer, so a change of tool has to reach it."""
        return self.store.one(
            "SELECT * FROM goal_phase_runs WHERE project_id=? AND goal_id=? AND status IN "
            "('STARTING','RUNNING','PAUSED','NEEDS_HUMAN','AWAITING_ACCEPTANCE')", (project_id, goal_id))

    def _chatgpt_roles(self, run, plan):
        """The roles ChatGPT still plays in this run, in team order: {id, name, custom, this_stage}.
        `this_stage` says the open stage's Task still has that role on ChatGPT."""
        project_id = run["project_id"]
        teams = self.goal_role_settings(
            project_id, {"id": run["goal_id"], "plan": {"version": run["plan_version"], "plan": plan},
                         "goal_run": run["id"]},          # it is running: no start checks apply
            preflight=False)["phase_teams"]
        passed = self._passed_phase_ids(project_id, run["goal_id"])
        overrides = json.loads(run["role_overrides"] or "{}")
        found = {}
        for phase_id, team in teams.items():
            if phase_id in passed:
                continue
            for member in team:
                chosen = overrides.get(member["id"])
                if (self.goal_tool_provider(chosen) if chosen else member["provider"]) == "chatgpt":
                    found.setdefault(member["id"], {"id": member["id"], "name": member["name"],
                                                    "custom": member["custom"], "this_stage": False})
        open_phase = self._open_phase_run(project_id, run["goal_id"])
        flow = self._task_flow(project_id, open_phase["task_id"]) if open_phase else None
        for step in (flow or {}).get("steps", []):
            key = step.get("role_ref") or step["role"]
            runtime = step.get("runtime_override") or self.goal_step_runtime(project_id, step)[1]
            if runtime["provider"] == "chatgpt":
                found.setdefault(key, {"id": key, "name": key, "custom": True, "this_stage": False})
                found[key]["this_stage"] = True
        return list(found.values())

    def _remaining_roles(self, run, plan):
        """Every role still to run in this goal run with what it runs on now, in team order:
        {id, name, custom, provider, model, effort, this_stage}. A model or level of None is the tool's default."""
        project_id = run["project_id"]
        teams = self.goal_role_settings(
            project_id, {"id": run["goal_id"], "plan": {"version": run["plan_version"], "plan": plan},
                         "goal_run": run["id"]}, preflight=False)["phase_teams"]
        passed = self._passed_phase_ids(project_id, run["goal_id"])
        overrides = json.loads(run["role_overrides"] or "{}")
        found = {}
        for phase_id, team in teams.items():
            if phase_id in passed:
                continue
            for member in team:
                chosen = overrides.get(member["id"])
                provider = self.goal_tool_provider(chosen) if chosen else member["provider"]
                kept = chosen if isinstance(chosen, dict) else member if provider == member["provider"] else {}
                found.setdefault(member["id"], {
                    "id": member["id"], "name": member["name"], "custom": member["custom"], "this_stage": False,
                    "provider": provider, "model": kept.get("model"), "effort": kept.get("effort")})
        open_phase = self._open_phase_run(project_id, run["goal_id"])
        flow = self._task_flow(project_id, open_phase["task_id"]) if open_phase else None
        for step in (flow or {}).get("steps", []):
            key = step.get("role_ref") or step["role"]
            runtime = step.get("runtime_override") or self.goal_step_runtime(project_id, step)[1]
            entry = found.setdefault(key, {"id": key, "name": key, "custom": True})
            entry.update(this_stage=True, provider=runtime["provider"], model=runtime.get("model"),
                         effort=runtime.get("effort"))
        return list(found.values())

    def goal_pm_settings(self, project_id, goal_id, goal_run_id, saved):
        """The tool the Delivery PM uses in a goal run: what the run started with, unless the person
        has changed it since (the latest such change in the goal's history wins)."""
        for row in self.store.all(
                "SELECT detail FROM goal_events WHERE project_id=? AND goal_id=? "
                "AND kind='goal_run_tools_switched' ORDER BY seq DESC", (project_id, goal_id)):
            detail = _json(row["detail"], {})
            if detail.get("goal_run_id") == goal_run_id and detail.get("pm"):
                return {**saved, **detail["pm"]}
        return saved

    def switch_goal_run_tools(self, project_id, run_id, roles=None, pm=None, start=False, redo_now=False):
        """Change which AI tool (ChatGPT, Codex or Claude Code, with a model and thinking level) runs some
        roles of a live goal run, from the open stage's next step onwards: a step that is already working
        finishes with the tool it was sent with, and `running_role` names it. A person's decision (console
        only, never a ChatGPT tool), written to the goal's history. What the run stopped for stays as it
        is; the next step that runs uses the new tool. Saving starts nothing: only `start` (the person asking
        to run a step that was waiting to be pasted into ChatGPT with its new tool) does. `pm` changes the
        Delivery PM: Codex or Claude Code
        analyse a failure; "chatgpt" means no analysis, the findings go straight to the writer."""
        run = self._owned(project_id, run_id)
        if run["status"] not in LIVE:
            raise BridgeError("This goal run has already ended")
        roles = {} if roles is None else roles
        if (not isinstance(roles, dict) or not (roles or pm) or (pm and not isinstance(pm, dict))
                or any(not isinstance(value, dict) for value in roles.values())):
            raise BridgeError("Choose at least one role and the tool it should use")
        if pm:
            pm = self._validated_goal_tool(
                {"model": None, "effort": None, **pm}, {"chatgpt", "codex", "claude", "gemini", "copilot"},
                "Choose ChatGPT, Codex or Claude Code for the Delivery PM")
            if (run["adapter"] != "fake" and pm["provider"] != "chatgpt"
                    and not self._tool_installed(pm["provider"])):
                raise BridgeError(f"{pm['provider']} is not installed on this computer")
            pm = {**pm, "quota_fallback": None}
        plan = json.loads(self.store.one(
            "SELECT content FROM goal_plan_versions WHERE project_id=? AND goal_id=? AND version=?",
            (project_id, run["goal_id"], run["plan_version"]))["content"])
        remaining = {role["id"]: role for role in self._remaining_roles(run, plan)}
        if unknown := sorted(set(roles) - set(remaining)):
            raise BridgeError("No remaining stage has these roles: " + ", ".join(unknown))
        open_phase = self._open_phase_run(project_id, run["goal_id"])
        # Roles take turns with hardly a gap, so a change made only between steps could not be made at all.
        working = self.store.one(
            "SELECT id,role,role_ref,options FROM agent_executions WHERE project_id=? AND task_id=? "
            "AND adapter<>'interactive' AND status IN ('QUEUED','RUNNING') ORDER BY created DESC LIMIT 1",
            (project_id, open_phase["task_id"])) if open_phase else None
        switched = {}
        for key, value in roles.items():
            checked = self._validated_goal_tool(
                {"model": None, "effort": None, **value}, {"chatgpt", "codex", "claude", "gemini", "copilot"},
                "Choose ChatGPT, Codex or Claude Code")
            # A model or level sent as null means "back to the default"; left out, only the tool was chosen.
            explicit = checked["model"] or checked["effort"] or {"model", "effort"} & value.keys()
            switched[key] = checked if explicit else checked["provider"]
        tools = {key: self.goal_tool_provider(value) for key, value in switched.items()}
        for tool in sorted(set(tools.values()) - {"chatgpt"}):
            if run["adapter"] != "fake" and not self._tool_installed(tool):
                raise BridgeError(f"{tool} is not installed on this computer")
        with_chatgpt = any(tools.get(key, role["provider"]) == "chatgpt" for key, role in remaining.items())
        overrides = json.loads(run["role_overrides"] or "{}")
        overrides.update(switched)
        flow = self._task_flow(project_id, open_phase["task_id"]) if open_phase else None
        changed = self._with_goal_role_overrides(project_id, flow, switched) if flow and switched else None
        waiting = self.store.one(
            "SELECT * FROM agent_executions WHERE project_id=? AND task_id=? AND adapter='interactive' "
            "AND status IN ('QUEUED','RUNNING') ORDER BY created DESC LIMIT 1",
            (project_id, open_phase["task_id"])) if open_phase else None
        # A step waiting to be pasted into ChatGPT moves only if its own role leaves ChatGPT.
        moved = start and waiting and tools.get(waiting["role_ref"] or waiting["role"], "chatgpt") != "chatgpt"
        actor = self._goal_actor()
        with self.store.transaction() as conn:
            conn.execute("UPDATE goal_runs SET role_overrides=?,allow_chatgpt=?,updated=? WHERE id=?",
                         (canonical(overrides), "yes" if with_chatgpt else None, now(), run_id))
            if changed:
                conn.execute("UPDATE task_flows SET snapshot=? WHERE project_id=? AND task_id=?",
                             (canonical(changed), project_id, open_phase["task_id"]))
            if moved:
                conn.execute(
                    "UPDATE agent_executions SET status='CANCELLED',cancel_requested=1,error=?,finished=? "
                    "WHERE id=? AND status IN ('QUEUED','RUNNING')",
                    ("The person changed the tool before ChatGPT took it", now(), waiting["id"]))
            self._event(conn, project_id, run["goal_id"], "goal_run_tools_switched", actor,
                        {"goal_run_id": run_id, "choices": switched, **({"pm": pm} if pm else {}),
                         "phase_id": open_phase["phase_id"] if open_phase else None,
                         "was": {"role_overrides": json.loads(run["role_overrides"] or "{}"),
                                 "allow_chatgpt": run["allow_chatgpt"]}})
        if moved:
            if open_phase["status"] == "NEEDS_HUMAN" and open_phase["reason"] == "CHATGPT_HANDOFF":
                self._set_status(open_phase["id"], "RUNNING", expect=("NEEDS_HUMAN",), kind="phase_run_resumed",
                                 actor=actor, detail={"was": "CHATGPT_HANDOFF"})
            if run["status"] == "WAITING_USER" and run["reason"] == "CHATGPT_HANDOFF":
                self._set_goal_status(
                    run_id, "RUNNING", expect=("WAITING_USER",), kind="goal_run_resumed", actor=actor,
                    detail={"was": run["reason"], "by": "the tool was changed"})
            step = json.loads(waiting["options"]).get("flow_step")
            if step is not None:
                self.restart_from_step(project_id, open_phase["task_id"], step,
                                       "This step now runs automatically. Do it from the current state of the files.")
            self.wake_phase_run(open_phase["id"])
            self.wake_goal_run(run_id)
        self._remember_team_tools(project_id, switched)
        # A step that is working keeps the tool it was sent with. Say so when the person changed that very role,
        # and do it again with the new tool at once when they ask for that.
        stale = False
        if working:
            key = working["role_ref"] or working["role"]
            now_using = (json.loads(working["options"]).get("agent_settings") or {}).get("provider")
            stale = key in tools and tools[key] != now_using
        redone = self._redo_step_now(project_id, run_id, working["id"]) if redo_now and stale and not moved else None
        return {**self.get_goal_run(project_id, run_id),
                "running_role": (working["role_ref"] or working["role"]) if working else None,
                "stale": stale and redone is None, "redone": redone}

    def _redo_step_now(self, project_id, run_id, execution_id, patience=60):
        """The person changed the tool of the step that is working and wants it now: that step is stopped (what it
        already wrote stays in the files) and, once it has stopped, it is done again with the new tool, as if the
        person had pressed "try again". It is closed as interrupted, which is not an attempt and does not end the
        task as a person stopping it would. False when it did not stop in time: the stop then waits for that press."""
        # Said on the step before anything is stopped: from here on, however its end is recorded, and by whom, it
        # is recorded as this. cancel_requested also makes its worker stop the tool itself.
        self.store.execute(
            "UPDATE agent_executions SET options=json_set(options,'$.redo_requested',1),cancel_requested=1 "
            "WHERE id=? AND status IN ('QUEUED','RUNNING')", (execution_id,))
        row = self.store.one("SELECT * FROM agent_executions WHERE id=?", (execution_id,))
        if not row or not json.loads(row["options"]).get("redo_requested"):
            return False                                  # it had already finished
        if stop_process(json.loads(row["options"]).get("child")) == "failed":
            return False                                  # its AI tool still runs and could not be stopped
        self.finish_execution(execution_id, state="BLOCKED", error=REDO_NOW_ERROR)   # nothing, if the worker did
        self.notify_phase_runner(execution_id)
        deadline = time.time() + patience
        while time.time() < deadline:
            step = self.store.one("SELECT status FROM agent_executions WHERE id=?", (execution_id,))
            current = self._goal_run(run_id)
            if current["status"] not in LIVE or step["status"] == "SUCCEEDED":
                return False                              # it finished before it could be stopped
            if step["status"] not in ("QUEUED", "RUNNING") and current["status"] == "WAITING_USER":
                self.resume_goal_run(project_id, run_id)
                return True
            time.sleep(0.5)
        return False

    def _remember_team_tools(self, project_id, choices):
        """What the person chose for a role is also kept as the project's team setting, so later work
        starts with it instead of the defaults again. A custom role's tool is part of its own definition
        and is not changed here."""
        try:
            with self.lock(project_id):
                settings = self.get_project_settings(project_id)
                changed = False
                for role, value in choices.items():
                    current = settings["roles"].get(role)
                    if current is None:
                        continue
                    chosen = value if isinstance(value, dict) else {"provider": value}
                    if not isinstance(value, dict) and current["provider"] == chosen["provider"]:
                        continue                             # only the tool was named, and it is the same
                    fallback = current.get("quota_fallback")
                    updated = self._validated_role(
                        role, chosen["provider"], chosen.get("model"), chosen.get("effort"),
                        None if fallback == chosen["provider"] else fallback)
                    changed |= updated != current
                    settings["roles"][role] = updated
                if changed:
                    self._save_settings(project_id, settings)
        except (BridgeError, PermissionDenied):
            pass                    # the run itself already has the choice; only the memory for later is lost

    def automate_goal_run(self, project_id, run_id, provider, model=None, effort=None, scope="all", roles=None):
        """Stop needing copy and paste: roles that ChatGPT would have played are run by local CLIs.

        ccc-mcp cannot drive a ChatGPT web conversation, so this is what "run it by itself" can mean. It
        is a person's decision (console only, never a ChatGPT tool) and is written to the goal's history.

        `provider` is "codex" or "claude" for all of them, or "mixed" with `roles` naming a tool (and
        optionally a model and thinking level) for each one. `model` and `effort` apply to a single-tool
        switch. Left out, the CLI's and the team's defaults are used; roles already on a local CLI keep
        their own settings.

        `scope` "stage" changes only the open stage's Task: later stages still use ChatGPT and the switch
        can be offered again. `scope` "all" changes every stage still to come, switches off the optional
        stop after each passed stage and cannot be taken back. What only a person can judge (a stage's
        criteria, a failure, a file that needs a look) still stops the run either way."""
        run = self._owned(project_id, run_id)
        if provider not in ("codex", "claude", "gemini", "mixed"):
            raise BridgeError("Choose Codex, Claude Code, or a mix of the two")
        if scope not in ("stage", "all"):
            raise BridgeError("Choose this stage or all remaining stages")
        if run["status"] not in LIVE or not run["allow_chatgpt"]:
            raise BridgeError("This goal run does not use ChatGPT, or has already ended")
        open_phase = self._open_phase_run(project_id, run["goal_id"])
        if open_phase and (open_phase["status"] == "PAUSED" or (
                open_phase["status"] == "NEEDS_HUMAN" and open_phase["reason"] != "CHATGPT_HANDOFF")):
            raise BridgeError("Deal with what this stage stopped for first, then switch to automatic")
        if scope == "stage" and not open_phase:
            raise BridgeError("No stage is open right now; switch all remaining stages instead")
        plan = json.loads(self.store.one(
            "SELECT content FROM goal_plan_versions WHERE project_id=? AND goal_id=? AND version=?",
            (project_id, run["goal_id"], run["plan_version"]))["content"])
        wanted = [r["id"] for r in self._chatgpt_roles(run, plan) if scope == "all" or r["this_stage"]]
        if not wanted:
            raise BridgeError("No remaining role is played by ChatGPT")

        def choice(value):
            # Validated like any other per-role choice (a known tool and effort, a plain model identifier).
            checked = self._validated_goal_tool(value, {"codex", "claude", "gemini"}, "Choose Codex, Claude Code or Gemini CLI")
            return checked if checked["model"] or checked["effort"] else checked["provider"]

        if provider == "mixed":
            if not isinstance(roles, dict) or set(roles) != set(wanted):
                raise BridgeError("Choose a tool for each of these roles: " + ", ".join(wanted))
            if any(not isinstance(value, dict) for value in roles.values()):
                raise BridgeError("Each role needs a tool, and optionally a model and thinking level")
            switched = {key: choice({"model": None, "effort": None, **roles[key]}) for key in wanted}
        else:
            if roles:
                raise BridgeError("Per-role choices are for the mixed switch")
            one = choice({"provider": provider, "model": model or None, "effort": effort or None})
            switched = {key: one for key in wanted}
        tools = {self.goal_tool_provider(value) for value in switched.values()}
        for tool in sorted(tools):
            if run["adapter"] != "fake" and not self._tool_installed(tool):
                raise BridgeError(f"{tool} is not installed on this computer")
        flow = self._task_flow(project_id, open_phase["task_id"]) if open_phase else None
        overrides = json.loads(run["role_overrides"] or "{}")
        overrides.update(switched)
        actor = self._goal_actor()
        waiting = None
        if open_phase:
            waiting = self.store.one(
                "SELECT * FROM agent_executions WHERE project_id=? AND task_id=? AND adapter='interactive' "
                "AND status IN ('QUEUED','RUNNING') ORDER BY created DESC LIMIT 1",
                (project_id, open_phase["task_id"]))
        changed = self._with_goal_role_overrides(project_id, flow, switched) if flow else None
        waiting_tool = None
        if waiting:
            key = waiting["role_ref"] or waiting["role"]
            waiting_tool = self.goal_tool_provider(switched.get(key) or next(iter(switched.values())))
        with self.store.transaction() as conn:
            if scope == "all":
                conn.execute(
                    "UPDATE goal_runs SET role_overrides=?,allow_chatgpt=NULL,confirm_each=NULL,updated=? WHERE id=?",
                    (canonical(overrides), now(), run_id))
            if changed:
                conn.execute("UPDATE task_flows SET snapshot=? WHERE project_id=? AND task_id=?",
                             (canonical(changed), project_id, open_phase["task_id"]))
            if waiting:
                # It never ran: it was only waiting for someone to paste it into ChatGPT.
                conn.execute(
                    "UPDATE agent_executions SET status='CANCELLED',cancel_requested=1,error=?,finished=? "
                    "WHERE id=? AND status IN ('QUEUED','RUNNING')",
                    (f"Switched to {waiting_tool} before ChatGPT took it", now(), waiting["id"]))
            self._event(conn, project_id, run["goal_id"], "goal_run_automated", actor,
                        {"goal_run_id": run_id, "tool": provider, "scope": scope, "roles": sorted(switched),
                         "choices": switched, "phase_id": open_phase["phase_id"] if open_phase else None,
                         # What the run was started with, since a switch of all stages changes it.
                         "was": {"role_overrides": json.loads(run["role_overrides"] or "{}"),
                                 "confirm_each_phase": bool(run["confirm_each"])}})
        if open_phase and open_phase["status"] == "NEEDS_HUMAN":
            self._set_status(open_phase["id"], "RUNNING", expect=("NEEDS_HUMAN",), kind="phase_run_resumed",
                             actor=actor, detail={"was": "CHATGPT_HANDOFF", "automated_with": provider})
        # Only the waits that the switch answers are ended. A pause, or a decision that is the person's
        # (a final acceptance, a revised plan), stays exactly where it was.
        if run["status"] == "WAITING_USER" and run["reason"] in ("CHATGPT_HANDOFF", "PHASE_CHECKPOINT"):
            self._set_goal_status(
                run_id, "RUNNING", expect=("WAITING_USER",), kind="goal_run_resumed", actor=actor,
                detail={"was": run["reason"], "by": "switched to automatic", "tool": provider})
        if waiting:
            step = json.loads(waiting["options"]).get("flow_step")
            if step is not None:
                self.restart_from_step(
                    project_id, open_phase["task_id"], step,
                    "This step now runs automatically. Do it from the current state of the files.")
        if open_phase:
            self.wake_phase_run(open_phase["id"])
        self.wake_goal_run(run_id)
        if scope == "all":
            self._remember_team_tools(project_id, switched)
        return self.get_goal_run(project_id, run_id)

    def prepare_goal_restart(self, project_id, goal_id):
        """Prepare a linked draft from a finished goal. Each goal retains its own run and approval."""
        self.project(project_id)
        actor = self._goal_actor()
        with self.store.transaction() as conn:
            source = self._goal(conn, project_id, goal_id)
            run = conn.execute(
                "SELECT * FROM goal_runs WHERE project_id=? AND goal_id=?", (project_id, source["id"]),
            ).fetchone()
            if not run or run["status"] not in TERMINAL:
                raise BridgeError("Wait for this goal run to end before starting again.")
            existing = conn.execute(
                "SELECT detail FROM goal_events WHERE project_id=? AND goal_id=? AND kind='goal_restart_prepared' "
                "ORDER BY seq DESC LIMIT 1", (project_id, source["id"]),
            ).fetchone()
            if existing:
                return {"id": _json(existing["detail"], {})["goal_id"], "created_now": False}

            new_id = self._next_goal_id(conn, project_id)
            self.pin_repository(conn, project_id, "goal", new_id,
                                self.repository_path(project_id, "goal", source["id"]))
            version = source["current_version"]
            stamp = now()
            conn.execute(
                "INSERT INTO goals(project_id,id,title,requirement,creator,current_version,created,updated,role_settings) "
                "VALUES(?,?,?,?,?,1,?,?,?)",
                (project_id, new_id, source["display_title"] or source["title"], source["requirement"],
                 actor, stamp, stamp, source["role_settings"]),
            )
            copied = conn.execute(
                "INSERT INTO goal_plan_versions(project_id,goal_id,version,content,sha256,source,author,based_on,"
                "created,team_snapshots,phase_team_snapshots) "
                "SELECT project_id,?,1,content,sha256,'manual',?,0,?,team_snapshots,phase_team_snapshots "
                "FROM goal_plan_versions WHERE project_id=? AND goal_id=? AND version=?",
                (new_id, canonical({"kind": "manual", "identity": actor}), stamp, project_id, source["id"], version),
            )
            if copied.rowcount != 1:
                raise BridgeError("The goal does not have a plan to restart from.")
            conn.execute(
                "INSERT INTO goal_plan_phases(project_id,goal_id,version,phase_id,ordinal,title,depends_on,content) "
                "SELECT project_id,?,1,phase_id,ordinal,title,depends_on,content FROM goal_plan_phases "
                "WHERE project_id=? AND goal_id=? AND version=?",
                (new_id, project_id, source["id"], version),
            )
            phase_id = _json(run["detail"], {}).get("phase_run_id")
            phase = conn.execute("SELECT * FROM goal_phase_runs WHERE id=?", (phase_id,)).fetchone()
            review = self._preimplementation_review(phase) if phase else None
            from .delivery import inherit_grant

            inherit_grant(conn, project_id, source, new_id, stamp)
            self._event(conn, project_id, new_id, "goal_created", actor,
                        {"title": source["display_title"] or source["title"], "requirement": source["requirement"],
                         **run_policy.frozen(self.store, project_id, goal_id, conn)})
            self._event(conn, project_id, new_id, "goal_restarted_from", actor,
                        {"goal_id": source["id"], "run_id": run["id"], "plan_version": version, "review": review})
            self._event(conn, project_id, source["id"], "goal_restart_prepared", actor, {"goal_id": new_id})
        return {"id": new_id, "created_now": True}

    # ---- waking and stepping ------------------------------------------------------------------------

    def spawn_goal_worker(self, run_id):
        subprocess.Popen(
            [sys.executable, "-m", "ccc_mcp.goal_run_worker", "--home", str(self.home), "--run", run_id],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            shell=False,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            start_new_session=os.name != "nt",
        )

    def wake_goal_run(self, run_id):
        """Ask for the goal run to be looked at. The request is recorded first, then a short worker
        is started; if that worker finds another one stepping, the request is not lost."""
        with self.store.transaction() as conn:
            row = conn.execute("SELECT status FROM goal_runs WHERE id=?", (run_id,)).fetchone()
            if not row or row["status"] not in LIVE:
                return False
            conn.execute("UPDATE goal_runs SET wake_seq=wake_seq+1 WHERE id=?", (run_id,))
        try:
            self.spawn_goal_worker(run_id)
        except Exception:
            return False
        return True

    def _notify_goal_run(self, run_id):
        try:
            self.wake_goal_run(run_id)
        except Exception:
            return False
        return True

    def run_goal_worker(self, run_id, *, recovering=False, max_rounds=50):
        """Step a goal run until there is nothing more it can do now. Called by
        `ccc_mcp.goal_run_worker`. One process steps a run at a time (it holds the run's lock)."""
        result = {"status": None, "rounds": 0}
        for _ in range(max_rounds):
            try:
                lease = portalocker.Lock(self._goal_lock_path(run_id), timeout=0)
                lease.acquire()
            except portalocker.exceptions.LockException:
                result["busy"] = True
                return result
            try:
                run = self._goal_run(run_id)
                seen = run["wake_seq"]
                step = self.step_goal_run(run_id, recovering=recovering, locked=True)
                self.store.execute(
                    "UPDATE goal_runs SET handled_seq=? WHERE id=? AND status NOT IN "
                    "('PASSED','EXHAUSTED','FAILED','CANCELLED')", (seen, run_id))
                result.update(step)
                result["rounds"] += 1
            finally:
                lease.release()
            after = self._goal_run(run_id)
            if after["status"] not in LIVE:
                return result
            # Look again if something woke the run meanwhile, and when this step changed something
            # that makes a further step possible (a phase recorded, the next one started).
            if after["wake_seq"] == seen and not (step.get("acted") and after["status"] in ACTIVE):
                return result
            recovering = False
        return result

    def step_goal_run(self, run_id, *, recovering=False, locked=False):
        """One look at the goal run and, if there is something to do, one decision. Reads only
        durable state, so a repeated or restarted call reaches the same decision."""
        if not locked:
            try:
                with portalocker.Lock(self._goal_lock_path(run_id), timeout=0):
                    return self.step_goal_run(run_id, recovering=recovering, locked=True)
            except portalocker.exceptions.LockException:
                return {"status": self._goal_run(run_id)["status"], "busy": True}
        run = self._goal_run(run_id)
        try:
            if run["status"] in ("WAITING_USER", "PAUSED"):
                return self._reconcile(run)
            if run["status"] not in ACTIVE:
                return {"status": run["status"], "acted": None}
            return self._decide_goal(run, recovering)
        except BudgetExhausted as exc:
            if exc.code == "TIME_BUDGET":
                return self._wait_for_time(run)
            self._set_goal_status(
                run_id, "EXHAUSTED", expect=LIVE, reason=exc.code, detail={"error": str(exc)},
                kind="goal_run_exhausted")
            return {"status": "EXHAUSTED", "acted": exc.code.lower()}
        except (sqlite3.DatabaseError, OSError) as exc:
            # Something the supervisor cannot reason about (a locked or damaged database): do not
            # guess and do not spin; say so and wait for a person.
            self._set_goal_status(
                run_id, "WAITING_USER", expect=ACTIVE, reason="SUPERVISOR_ERROR",
                detail={"message": reason_text("SUPERVISOR_ERROR"), "error": redact(str(exc))[:500]},
                resume_to="RUNNING")
            return {"status": "WAITING_USER", "acted": "supervisor_error"}

    # ---- the decision -------------------------------------------------------------------------------

    def _plan_problem(self, run, goal):
        """Why the plan this run was started with can no longer be relied on, or None."""
        if goal["current_version"] != run["plan_version"]:
            return (f"The goal's plan moved from version {run['plan_version']} to "
                    f"{goal['current_version']}")
        version = self._plan_version_row(run)
        if not version or version["sha256"] != run["plan_sha256"]:
            return "The plan this run was started from is no longer intact"
        approval = self.store.one(
            "SELECT plan_sha256 FROM goal_approvals WHERE project_id=? AND goal_id=? AND plan_version=?",
            (run["project_id"], run["goal_id"], run["plan_version"]))
        if not approval or approval["plan_sha256"] != run["plan_sha256"]:
            return "No approval covers the exact plan this run was started from"
        return None

    def _decide_goal(self, run, recovering):
        run_id, project_id, goal_id = run["id"], run["project_id"], run["goal_id"]
        goal = self.store.one("SELECT * FROM goals WHERE project_id=? AND id=?", (project_id, goal_id))
        if goal["cancelled"]:
            if self._set_goal_status(
                run_id, "CANCELLED", expect=LIVE, reason="GOAL_CANCELLED",
                detail={"message": reason_text("GOAL_CANCELLED")}, kind="goal_run_cancelled"):
                self._cancel_open_phase_runs(run, "The goal was cancelled")
            return {"status": "CANCELLED", "acted": "goal_cancelled"}
        problem = self._plan_problem(run, dict(goal))
        if problem:
            self._set_goal_status(
                run_id, "WAITING_USER", expect=ACTIVE, reason="PLAN_CHANGED",
                detail={"message": reason_text("PLAN_CHANGED"), "why": problem}, resume_to="RUNNING")
            return {"status": "WAITING_USER", "acted": "plan_changed"}
        plan = json.loads(self._plan_version_row(run)["content"])
        runs = self._relevant_phase_runs(run, plan)

        for row in runs:                                           # 1. something is being worked on
            if row["status"] in PHASE_ACTIVE:
                self._nudge_phase(row, recovering)
                return {"status": run["status"], "acted": None, "waiting_for": "phase",
                        "phase_id": row["phase_id"]}
        for row in runs:                                           # 2. a phase waits for a person
            outcome = self._phase_waits(run, row)
            if outcome:
                return outcome
        for row in runs:                                           # 3. a phase ended badly
            if row["status"] == "EXHAUSTED":
                self._set_goal_status(
                    run_id, "EXHAUSTED", expect=ACTIVE, reason=row["reason"] or "ATTEMPTS_EXHAUSTED",
                    detail={"message": reason_text(row["reason"]), "phase_id": row["phase_id"],
                            "phase_run_id": row["id"]}, kind="goal_run_exhausted")
                return {"status": "EXHAUSTED", "acted": "phase_exhausted"}
            if row["status"] == "CANCELLED":
                return self._fail_for_cancelled_phase(run, row)
        for row in runs:                                           # 4. write down what passed
            if row["status"] == "PASSED":
                self._record_passed(run, row)

        passed = {row["phase_id"] for row in runs if row["status"] == "PASSED"}
        started = {row["phase_id"] for row in runs}
        pending = [p for p in plan["phases"] if p["id"] not in started]
        if pending and run["confirm_each"]:                        # 5a. the person asked to see each phase
            checkpoint = self._checkpoint_wait(run, runs, passed, pending)
            if checkpoint:
                return checkpoint
        if not pending:                                            # 6. every phase passed: verify
            return self._verify(run, goal, plan)
        ready = [p for p in pending if all(d in passed for d in p["depends_on"])]
        if not ready:
            self._set_goal_status(
                run_id, "FAILED", expect=ACTIVE, reason="DEPENDENCY_DEADLOCK",
                detail={"message": reason_text("DEPENDENCY_DEADLOCK"),
                        "pending": [p["id"] for p in pending]}, kind="goal_run_failed")
            return {"status": "FAILED", "acted": "dependency_deadlock"}
        return self._start_next_phase(run, plan, ready[0])         # 5. dependencies satisfied

    def _confirmed_phases(self, run):
        confirmed = set()
        for row in self.store.all(
            "SELECT detail FROM goal_events WHERE project_id=? AND goal_id=? AND "
            "kind='goal_checkpoint_confirmed' AND json_extract(detail,'$.goal_run_id')=?",
            (run["project_id"], run["goal_id"], run["id"]),
        ):
            confirmed.update((_json(row["detail"], {}) or {}).get("phase_ids") or [])
        return confirmed

    def _checkpoint_wait(self, run, runs, passed, pending):
        """A person asked to confirm each phase: when one passed and more work is left, stop here, say
        what it produced, and wait. Resuming confirms it; the same phase never asks twice."""
        confirmed = self._confirmed_phases(run)
        # A phase the person already accepted by name (typed confirmation) is not asked about twice.
        waiting = [r for r in runs if r["status"] == "PASSED" and (r["kind"] or "PLAN") == "PLAN"
                   and r["phase_id"] not in confirmed and r["reason"] != "PASSED_WITH_ACCEPTANCE"]
        if not waiting:
            return None
        row = waiting[-1]
        record = next((x for x in self._ledger(run["id"]) if x["phase_id"] == row["phase_id"]), None)
        evidence = (record or {}).get("evidence") or {}
        files = evidence.get("files") or {}
        ready = [p["id"] for p in pending if all(d in passed for d in p["depends_on"])]
        self._set_goal_status(
            run["id"], "WAITING_USER", expect=ACTIVE, reason="PHASE_CHECKPOINT",
            detail={"message": reason_text("PHASE_CHECKPOINT"), "phase_id": row["phase_id"],
                    "phase_ids": [r["phase_id"] for r in waiting], "phase_title": evidence.get("title"),
                    "outputs": evidence.get("outputs") or [],
                    "changed": (files.get("changed") or [])[:20],
                    "created": (files.get("untracked") or [])[:20],
                    "tests_passed": (evidence.get("test") or {}).get("passed"),
                    "next": ready[:3], "remaining": len(pending)},
            resume_to="RUNNING")
        return {"status": "WAITING_USER", "acted": "checkpoint"}

    def _nudge_phase(self, row, recovering):
        """A phase run that is active but that nobody is stepping: wake it. Does nothing while an
        agent works, while its stepper holds the lock, or before it has been idle for a while."""
        if self._stepper_alive(row["id"]):
            return
        if self.store.one(
            "SELECT 1 FROM agent_executions WHERE project_id=? AND task_id=? "
            "AND status IN ('QUEUED','RUNNING') AND adapter<>'interactive'",
            (row["project_id"], row["task_id"])):
            return
        idle = time.time() - self._clock(row["updated"]).timestamp()
        # A durable result can be handed over at the next supervisor check.
        # Never start a second runner while tests or the original worker own it.
        if self._host_test_in_progress(row["project_id"], row["task_id"]):
            return
        waiting = self.store.one(
            "SELECT 1 FROM tasks WHERE project_id=? AND id=? AND state='AWAITING_PM_REVIEW'",
            (row["project_id"], row["task_id"]))
        saved = self._saved_handoff(row["project_id"], row["task_id"]) if waiting else None
        if saved and self._worker_still_settling(saved["execution_id"]):
            return
        if saved or recovering or idle > self.phase_stall_seconds:
            self.wake_phase_run(row["id"])

    def _phase_waits(self, run, row):
        status = row["status"]
        if status not in ("PAUSED", "NEEDS_HUMAN", "AWAITING_ACCEPTANCE"):
            return None
        # A stopped phase has no worker. Its owner sees the stop under the goal lock and
        # can resume it once before publishing a request for human intervention.
        if status == "NEEDS_HUMAN" and self._resume_for_the_person(row):
            return {"status": run["status"], "acted": "phase_auto_resumed"}
        detail = _json(row["detail"], {}) or {}
        reason = self._phase_stop_reason(row)
        base = {"phase_id": row["phase_id"], "phase_run_id": row["id"], "phase_reason": reason,
                "phase_message": reason_text(reason)}
        if detail.get("failure") == "platform_unavailable":
            base["platform_unavailable"] = True
        if status == "PAUSED":
            self._set_goal_status(
                run["id"], "PAUSED", expect=ACTIVE, reason="PAUSED_BY_USER",
                detail={"message": reason_text("PAUSED_BY_USER"), "source": "phase", **base},
                resume_to="RUNNING")
            return {"status": "PAUSED", "acted": "paused"}
        if reason == "TIME_BUDGET":
            return self._wait_for_time(run, base)
        if status == "AWAITING_ACCEPTANCE" and reason == "MANUAL_CHECK":
            code = "MANUAL_CHECK"
            base["manual"] = detail["manual"]
        elif status == "AWAITING_ACCEPTANCE":
            code = "PHASE_AWAITING_ACCEPTANCE"
        elif reason in ("CHATGPT_HANDOFF", "PRE_IMPLEMENTATION_REVIEW"):
            code = reason
            if reason == "PRE_IMPLEMENTATION_REVIEW":
                base["failing"] = (self._preimplementation_review(row) or {}).get("findings", [])
        elif reason == "PM_NEEDS_HUMAN" and detail.get("plan_change"):
            code = "PLAN_REVISION_NEEDED"
            base["plan_change_summary"] = detail.get("plan_change_summary")
            base["why"] = detail.get("why")
        else:
            code = "PHASE_NEEDS_PERSON"
            if reason in ("TASK_NEEDS_DECISION", "PLAN_REVIEW_NEEDED"):
                base.update(self._shown_to_a_person(self._flagged_step(row)))
            elif reason == "PM_NEEDS_HUMAN":
                base.update(self._pm_stop_facts(row))
            elif reason in ("ATTEMPTS_EXHAUSTED", "NO_PROGRESS"):
                base.update(self._spent_tries_facts(row))
            elif reason == "EXECUTION_ERROR" and detail.get("execution_id"):
                result = self.store.one(
                    "SELECT json_extract(result,'$.invocation.resources.blocked') AS blocked "
                    "FROM agent_executions WHERE project_id=? AND id=?",
                    (row["project_id"], detail["execution_id"]))
                if result and result["blocked"]:
                    base["tool_blocked"] = result["blocked"]
            elif reason == "COMMENT_REVIEW_NEEDED":
                files = detail.get("files") or self._latest_unchecked_files(row)
                base["files"] = [redact(str(name))[:200] for name in files[:20]]
        stopped = self._set_goal_status(
            run["id"], "WAITING_USER", expect=ACTIVE, reason=code,
            detail={"message": reason_text(code), **base}, resume_to="RUNNING")
        if stopped and code == "PRE_IMPLEMENTATION_REVIEW":
            from .review_revision import retry_waiting

            retry_waiting(self, run["id"])
        # It was sent on by itself and still did not finish (the rounds ran out, or its files stopped changing):
        # smaller stages are asked for, instead of the person being asked what to do.
        if stopped and base.get("unfinished") and base.get("auto", 0) >= 1 and not self._guarded(row):
            self._split_unfinished(self._goal_run(run["id"]), row)
        return {"status": "WAITING_USER", "acted": code.lower()}

    # ---- a stage too big for its developer -----------------------------------------------------------------

    def _split_events(self, run):
        return [event for event in (_json(row["detail"], {}) for row in self.store.all(
            "SELECT detail FROM goal_events WHERE project_id=? AND goal_id=? AND kind='goal_phase_split' "
            "ORDER BY seq", (run["project_id"], run["goal_id"]))) if event["goal_run_id"] == run["id"]]

    def _adopted_splits(self, run, plan):
        """Each stage that was split and the stages that took its place, so a stage count that grew is explained."""
        events = self._split_events(run)
        ids = [phase["id"] for phase in plan["phases"]]
        found = []
        for index, event in enumerate(events):
            later = set(events[index + 1]["known"]) if index + 1 < len(events) else None
            into = [i for i in ids if i not in event["known"] and (later is None or i in later)]
            if into:
                found.append({"phase_id": event["phase_id"], "into": into})
        return found

    def _is_split_piece(self, run, phase_id):
        """A stage that did not exist when an earlier stage was split."""
        return any(phase_id not in event["known"] for event in self._split_events(run))

    def _split_for(self, run, phase):
        """What the planner is asked when a developer was sent on by itself and still did not finish:
        smaller stages, losing nothing. None for any other stop. Kept in the record, so asking again
        after the planner failed asks for the same thing."""
        if not phase:
            return None
        asked = next((e for e in self._split_events(run) if e["phase_run_id"] == phase["id"]), None)
        if asked:
            return asked["request"]
        if self._phase_stop_reason(phase) != "TASK_NEEDS_DECISION":
            return None
        facts = self._flagged_step(phase)
        if not (facts.get("unfinished") and facts.get("auto")):
            return None
        stage = phase["phase_id"]
        left = "\n".join(f"- {item}" for item in [facts.get("next_action"), *facts.get("risks", [])[:5]] if item)
        request = (
            f"Stage {stage} is too big: its developer kept ending with the work unfinished. Replace {stage} with "
            "2 to 5 small stages with new ids, one deliverable each, in the order they can be built, each small "
            "enough to finish in one developer turn and each with its own acceptance criteria. Together they keep "
            f"every output and acceptance criterion of {stage}: drop and weaken none. The files already written "
            f"stay, so plan only what is still missing. Stages that depended on {stage} now depend on the last new "
            "one. Leave every other stage exactly as it is.\n\nWhat the developer says remains:\n"
        ) + left[:1600]
        plan = json.loads(self._plan_version_row(run)["content"])
        self._event_now(run, "goal_phase_split", {
            "goal_run_id": run["id"], "phase_id": stage, "phase_run_id": phase["id"],
            "task_id": phase["task_id"], "known": [item["id"] for item in plan["phases"]], "request": request},
            actor=self._goal_actor())
        return request

    def _split_unfinished(self, run, phase):
        """Instead of offering the same round again, ask for smaller stages. Only a draft: a person
        approves it. A piece of an earlier split is not split again by itself, so this cannot go on for ever."""
        if (phase["kind"] or "PLAN") != "PLAN" or self._is_split_piece(run, phase["phase_id"]):
            return

        project_id, goal_id = run["project_id"], run["goal_id"]
        try:
            # Everything that could refuse the request is checked before the open stage is ended.
            goal = self.store.one(
                "SELECT role_settings FROM goals WHERE project_id=? AND id=?", (project_id, goal_id))
            self._planning_settings(
                project_id, self._revision_pm(run).get("provider"), run["adapter"],
                override=_json(goal["role_settings"], {}).get("planner"))
            planned = self.store.one(
                "SELECT COALESCE(MAX(seq),0) AS used, SUM(status IN ('QUEUED','RUNNING')) AS live "
                "FROM goal_plan_runs WHERE project_id=? AND goal_id=?", (project_id, goal_id))
            if planned["live"]:
                raise BridgeError("No further planning run can be started for this goal now")
            self.draft_goal_revision(project_id, run["id"])
        except (BridgeError, PermissionDenied) as exc:
            self._event_now(run, "goal_phase_split_failed", {
                "goal_run_id": run["id"], "phase_run_id": phase["id"], "error": redact(str(exc))[:300]})

    def _finished_tries(self, phase):
        """How each finished try of a stage ended, so a person pasting the next one sees whether it moves."""
        tries = []
        for row in self._attempt_rows(phase):
            if not row["finished"] or row["outcome"] in (None, "cancelled"):
                continue
            failed = failed_tests(row["evidence"].get("failing_lines")) if row["outcome"] == "host_test_failed" else []
            tries.append({"number": row["number"], "outcome": row["outcome"], "failed": failed[:20],
                          "failed_count": len(failed)})
        return tries

    def _revision_pm(self, run):
        pm = self.goal_pm_settings(
            run["project_id"], run["goal_id"], run["id"], _json(run["pm_settings"], {}))
        if pm.get("provider") == "chatgpt":
            pm = _json(run["pm_settings"], {})          # writing a plan still needs a tool on this computer
        return pm

    def _failing_lines(self, phase, evidence):
        """What the latest host test printed when it did not pass (it may be newer than the last
        attempt's record, which cannot be rewritten); otherwise what that record holds."""
        test = self._latest_test_result(phase["project_id"], phase["task_id"])
        if test and test.get("executed_by_host") and test.get("passed") is False:
            return failure_signature(test.get("stdout", ""), test.get("stderr", ""))[2]
        return evidence.get("failing_lines") or []

    def _pm_stop_facts(self, phase):
        """Why the Delivery PM gave up, and what the host test showed, in a few short lines."""
        detail = _json(phase["detail"], {}) or {}
        attempts = self._attempt_rows(phase)
        evidence = attempts[-1]["evidence"] if attempts else {}
        failing = [redact(str(line))[:200] for line in self._failing_lines(phase, evidence)[:3]]
        return {"why": redact(str(detail.get("why") or ""))[:400], "failing_lines": failing,
                "test_command": _json(phase["test_command"], [])}

    def _spent_tries_facts(self, phase):
        """Why a phase that used all its tries still does not pass, as far as the record says: how many
        tries, what the host test printed, what the reviewer objected to and what the developer last said."""
        attempts = self._attempt_rows(phase)
        evidence = (attempts[-1]["evidence"] if attempts else {}) or {}
        failing = [redact(str(line))[:200] for line in self._failing_lines(phase, evidence)[:4]]
        gate = self._gate_facts(phase) or {}
        said = self._flagged_step(phase)
        return {"tries": len(attempts), "failing_lines": failing, "objections": gate.get("findings") or [],
                "said": said.get("said", ""), "next_action": said.get("next_action", ""),
                "risks": [item for item in said.get("risks", []) if not is_environment(str(item))]}

    def _file_notes(self, run, language=None):
        """Lines telling the owner about files the stage's last developer step changed."""
        last = self._last_builder_row(run)
        saved = (decode(last, "result").get("result") or {}) if last else {}
        check = saved.get("comment_check") or {}
        found = {
            "settings": settings_changes(
                [*(saved.get("changed_files") or []), *(saved.get("untracked_files") or [])]),
            "comments": [*(check.get("violations") or []), *(check.get("requires_human_review") or [])]
            if check.get("warning_only") else [],
        }
        language = language or self.get_project_settings(run["project_id"])["language"]
        words = _FILE_NOTE_WORDS.get(language, _FILE_NOTE_WORDS["en"])
        return [words[kind] + ", ".join(paths[:10]) for kind, paths in found.items() if paths]

    def _issues(self, runs, stopped=None, stop=None, accepting=False):
        """What a person may still have to deal with, most urgent first: what a reviewer could not settle on
        this machine ([env], never blocking), what can be fixed here and is not yet, either still being
        worked on or let through by the person, and for the stage that is stopped, what its last step says is
        missing and the failing test."""
        found = []

        def add(phase_id, role, claim, severity, environment, state, evidence=None, rated=True, kind=None, original=None):
            claim = redact(str(claim or "")).strip()[:600]
            if not claim or any(i["phase_id"] == phase_id and i["text"] == claim for i in found):
                return
            found.append({
                "id": self._issue_id(phase_id, role, original or claim),
                "phase_id": phase_id, "role": role, "environment": environment, "state": state,
                "rated": rated, "urgency": SEVERITY_RANK.get(severity, 3), "text": claim,
                "evidence": redact(str(evidence or ""))[:300],
                # what nobody has to fix: "env" (this computer), "host" (ccc-mcp does it), "note" (only a remark)
                "kind": (kind or "env") if environment else (kind or "fix")})

        # a project's reporting language is read once, not again for each of its stages
        languages = {pid: self.get_project_settings(pid)["language"] for pid in {r["project_id"] for r in runs}}
        for run in runs:
            if run["status"] == "CANCELLED":
                continue
            latest = {}
            history = self.flow_gate_history(run["project_id"], run["task_id"])
            checked = checked_design_points(history)
            for gate in history:
                latest[gate["role_ref"] or gate["role"]] = gate
            # Tests changed after they failed are checked by the stage's reviewer, who raises a finding only when one
            # was made easier. They are no longer a card of their own: sent on, that card made a developer redo
            # tests and the host run them all again, round after round.
            for line in self._file_notes(run, languages.get(run["project_id"])):
                add(run["phase_id"], "files", line, "minor", True, "passed", kind="note")
            passed_over = {item["role"] for item in self.let_through(run)}
            for key, gate in latest.items():
                detail = gate["detail"]
                for item in detail.get("environment") or []:
                    add(run["phase_id"], key, item.get("claim"), item.get("severity"), True, "passed",
                        item.get("evidence"), kind=item.get("kind"))
                if detail.get("for_implementation") or gate["source_execution_id"] in checked:
                    # The builder and the code reviewer received this checklist. It is not a user decision.
                    continue
                if gate["verdict"] != "PASS":
                    state = "let_through" if gate["role"] in passed_over else "open"
                    for item in detail.get("blocking") or []:
                        severity, claim, evidence = parse_findings([item.get("claim")])[0]
                        add(run["phase_id"], key, claim, severity or item.get("severity"), False, state,
                            evidence or item.get("evidence"), original=self._original_claim(item))
        if stopped:
            facts = self._flagged_step(stopped)
            role = facts.get("asked_role")
            # Keep the developer's risk explanation with the decision, not a second repair queue.
            security_notes = (stopped["phase_id"].startswith("SEC-") and role in BUILDER_ROLES
                              and any(i["phase_id"] == stopped["phase_id"] and not i["environment"] for i in found))
            # A reviewer's own report is already listed from its verdict above.
            if role and role not in {i["role"] for i in found if i["phase_id"] == stopped["phase_id"]}:
                for risk in facts.get("risks") or []:
                    severity, claim, evidence = parse_findings([risk])[0]
                    # The stage is done, tested and reviewed and only waits for the person: what its developer lists
                    # as unfinished is something to look at before accepting, not something that holds the stage.
                    if security_notes:
                        add(stopped["phase_id"], role, claim, severity, True, "passed", evidence, kind="note")
                        continue
                    heads_up = accepting and not is_environment(risk)
                    add(stopped["phase_id"], role, claim, severity, is_environment(risk),
                        "passed" if heads_up or is_environment(risk) else "open", evidence, rated=bool(severity),
                        kind="heads_up" if heads_up else finding_kind(risk))
            failing = (stop or {}).get("failing_lines") or []
            attempts = self._attempt_rows(stopped)
            # The same field carries a reviewer's words after a failed review; only a failed test is one.
            if failing and attempts and attempts[-1]["outcome"] == "host_test_failed":
                add(stopped["phase_id"], "host_test", "\n".join(failing), "blocker", False, "open")
        found.sort(key=lambda item: (-item["urgency"], item["environment"]))
        return found[:30]

    # ---- cards the person writes -----------------------------------------------------------------------------

    def add_goal_issue(self, project_id, run_id, text, urgency=3):
        """A problem the person found, as a card of its own. Nothing is dispatched: it is sent like any other
        card. Once the run is over it is kept on the list to be solved later instead. Console only."""
        run = self._owned(project_id, run_id)
        text = _note(text)
        if not text:
            raise BridgeError("Write what the problem is")
        if urgency not in (1, 2, 3, 4):
            raise BridgeError("Urgency must be 1 to 4")
        latest = self.store.one(
            "SELECT phase_id FROM goal_phase_runs WHERE goal_run_id=? ORDER BY created DESC, rowid DESC LIMIT 1",
            (run_id,))
        phase_id = (latest or {}).get("phase_id") or "-"
        item = {"id": self._issue_id(phase_id, "person", text), "phase_id": phase_id, "role": "person",
                "text": text, "urgency": urgency, "rated": True, "environment": False, "evidence": ""}
        self._event_now(run, "goal_issue_added", {"goal_run_id": run_id, "item": item}, actor=self._goal_actor())
        return {**self.get_goal_run(project_id, run_id), "added": item["id"],
                "went": "backlog" if run["status"] in TERMINAL else "card"}

    def remove_goal_issue(self, project_id, run_id, issue_id):
        """The person takes back a card of their own. Console only."""
        run = self._owned(project_id, run_id)
        if issue_id not in self.own_issues(project_id, run["goal_id"]):
            raise BridgeError("Only a card you wrote can be removed")
        self._event_now(run, "goal_issue_removed", {"id": issue_id}, actor=self._goal_actor())
        return self.get_goal_run(project_id, run_id)

    def own_issues(self, project_id, goal_id):
        """{id: card} the person wrote on this goal and has neither removed nor put off, each with what was
        last sent about it (or None)."""
        cards = {}
        for row in self.store.all(
                "SELECT kind,detail FROM goal_events WHERE project_id=? AND goal_id=? AND kind IN "
                "('goal_issue_added','goal_issue_removed','goal_issues_sent','goal_issues_deferred') ORDER BY seq",
                (project_id, goal_id)):
            detail = _json(row["detail"], {})
            if row["kind"] == "goal_issue_added":
                cards[detail["item"]["id"]] = {**detail["item"], "sent": None}
            elif row["kind"] == "goal_issue_removed":
                cards.pop(detail["id"], None)
            else:
                for item in detail.get("items") or []:
                    if item.get("id") in cards:
                        if row["kind"] == "goal_issues_deferred":
                            cards.pop(item["id"])
                        else:
                            cards[item["id"]]["sent"] = item
        return cards

    # ---- accepted as it is -----------------------------------------------------------------------------------

    def accept_goal_issue(self, project_id, run_id, issue_id, withdraw=False):
        """The person accepts one item as it is: later steps are told it is settled and a reviewer cannot hold
        the work over it. A failed host test is never accepted this way. A stage stopped only on objections
        that are now all accepted goes on. Withdrawing counts from the next step. Console only."""
        run = self._owned(project_id, run_id)
        if withdraw:
            if issue_id not in self.accepted_issues(project_id, run["goal_id"]):
                raise BridgeError("This item is not on the accepted list")
            self._event_now(run, "goal_issue_unaccepted", {"id": issue_id}, actor=self._goal_actor())
            return {**self.get_goal_run(project_id, run_id), "went_on": False}
        item = next((i for i in self.get_goal_run(project_id, run_id)["issues"]
                     if i["id"] == issue_id and i["role"] != "host_test"), None)
        if not item:
            raise BridgeError("This item cannot be accepted: it is not listed, or it is a failed test")
        self._event_now(run, "goal_issue_accepted", {"goal_run_id": run_id, "item": {
            key: item[key] for key in ("id", "phase_id", "role", "text", "urgency", "rated", "environment")}},
            actor=self._goal_actor())
        went_on = False
        detail = _json(run["detail"], {}) or {}
        phase = self._phase_run(detail["phase_run_id"]) if detail.get("phase_run_id") else None
        if run["status"] == "WAITING_USER" and phase and phase["status"] == "NEEDS_HUMAN":
            if waiting := self._review_waiting_only(phase):
                blocking = (_json(waiting[0]["detail"], {}) or {}).get("blocking") or []
                claims = self.accepted_claims(project_id, phase["task_id"])
                if blocking and all(is_accepted(found.get("claim"), claims) for found in blocking):
                    self.resume_goal_run(project_id, run_id, "", "let-review-through")
                    went_on = True
        return {**self.get_goal_run(project_id, run_id), "went_on": went_on}

    # ---- put off now, solved later ---------------------------------------------------------------------------

    def _stage_steps(self, run):
        """The steps of the stage's workflow with where the stage is, for the progress bar: each step is done,
        now or still to come, and says how many times it has run (a step sent back runs again). Nothing here
        starts or changes anything."""
        flow = self._task_flow(run["project_id"], run["task_id"])
        steps = (flow or {}).get("steps") or []
        if not steps:
            return []
        rows = self.store.all(
            "SELECT options,status FROM agent_executions WHERE project_id=? AND task_id=? ORDER BY created",
            (run["project_id"], run["task_id"]))
        ran = [0] * len(steps)
        here = None
        for row in rows:
            index = _json(row["options"], {}).get("flow_step")
            if not isinstance(index, int) or not 0 <= index < len(steps):
                continue
            if row["status"] == "SUCCEEDED":
                ran[index] += 1
            # the newest step decides where the stage is: still working, or finished and the next one is due
            here = index + 1 if row["status"] == "SUCCEEDED" else index
        if here is None:
            here = 0
        return [{"role": step["role"], "name": (ROLE_CATALOG.get(step["role"]) or (None, step["role"]))[1],
                 "state": "done" if index < here else "now" if index == here else "todo", "rounds": ran[index]}
                for index, step in enumerate(steps)]

    def _settled_early(self, runs, item):
        """When a card that was sent is already fixed, though its stage is still working: the reviewer that raised it
        has since passed the work, or the failing host test has since passed. Both are checked by the program, so
        the card is settled at once. What only the stage passing can show (a developer's own list of risks, a card
        the person wrote) waits for it. None while nothing shows it."""
        role = item.get("role")
        if role in (None, "person", "test_change", "files") or item.get("kind") == "heads_up":
            return None
        phase = next((r for r in runs if r["phase_id"] == item.get("phase_id") and r["status"] != "CANCELLED"), None)
        if not phase:
            return None
        if role == "host_test":
            return phase["updated"] if self._host_test_passed(phase["project_id"], phase["task_id"]) else None
        latest = None
        history = self.flow_gate_history(phase["project_id"], phase["task_id"])
        for gate in history:
            if (gate["role_ref"] or gate["role"]) == role:
                latest = gate
        if latest and latest.get("source_execution_id") in checked_design_points(history):
            return next(g["created"] for g in reversed(history) if g["verdict"] == "PASS"
                        and latest["source_execution_id"] in g["detail"].get("checked_design", []))
        return latest["created"] if latest and latest["verdict"] == "PASS" else None

    def _sent_since_it_stopped(self, run, issues, accepted, done, withdrawn=None, runs=()):
        """`issues` with what the person sent, and the work has not stopped over since, marked as such: being
        worked on ("sent"), written into a new plan that waits for them ("planned"), or never taken because that
        plan failed ("send_failed"). Taken from what was sent, so a card neither looks untouched nor vanishes."""
        where = (run["project_id"], run["goal_id"])
        since = self.store.one(
            "SELECT COALESCE(MAX(seq),0) AS seq FROM goal_events WHERE project_id=? AND goal_id=? AND "
            "kind='goal_run_waiting_user'", where)["seq"]
        sent, tried = {}, {}
        for event in self.store.all(
                "SELECT seq,detail FROM goal_events WHERE project_id=? AND goal_id=? AND kind='goal_issues_sent' "
                "AND json_extract(detail,'$.goal_run_id')=? ORDER BY seq", (*where, run["id"])):
            detail = _json(event["detail"], {})
            if event["seq"] > since:
                sent.update({item["id"]: (item, detail.get("sent")) for item in detail.get("items") or []})
            elif detail.get("sent") == "stage":
                tried.update({item["id"]: item for item in detail.get("items") or []})
        for item in issues:
            previous = tried.get(item["id"])
            if (previous and item["state"] == "open" and previous.get("target") == item["phase_id"]
                    and item["phase_id"] != withdrawn):
                item.update(state="tried", last_answer=previous.get("answer") or "")
        if not sent:
            return issues
        latest = self.store.one(
            "SELECT status FROM goal_plan_runs WHERE project_id=? AND goal_id=? ORDER BY seq DESC LIMIT 1", where)
        planning = (latest or {}).get("status")

        def state(how):
            if run["status"] != "WAITING_USER" or how == "stage":
                return "sent"
            return {"QUEUED": "sent", "RUNNING": "sent", "SUCCEEDED": "planned"}.get(planning, "send_failed")

        listed = {item["id"]: item for item in issues}
        marked = [item for item in issues if item["id"] not in sent]
        for issue_id, (item, how) in sent.items():
            if issue_id in accepted or item.get("target") in done or self._settled_early(runs, item):
                continue
            gone = how == "stage" and withdrawn and item.get("target") == withdrawn
            marked.append({**item, "evidence": "", **listed.get(issue_id, {}), "state": "open" if gone else state(how),
                           "last_answer": item.get("answer") or ""})
        return marked

    def _defer_way(self, run, phase):
        """How the stopped stage can go on with its current problems left for later: (way, why not)."""
        if run["status"] != "WAITING_USER" or not phase or phase["status"] != "NEEDS_HUMAN":
            return None, None
        reason = self._phase_stop_reason(phase)
        attempts = self._attempt_rows(phase)
        if attempts and attempts[-1]["outcome"] == "host_test_failed":
            return None, ("The host test did not pass, so this cannot be put off. "
                          "If the cause is this computer, use the skip button on the card.")
        if reason == "PRE_IMPLEMENTATION_REVIEW":
            return None, None                      # nothing is built yet: it is answered, not skipped
        if self._review_waiting_only(phase):
            return "review", None
        if reason in ("TASK_NEEDS_DECISION", "PLAN_REVIEW_NEEDED"):
            role = self._flagged_step(phase).get("asked_role")
            if role not in BUILDER_ROLES and role != "SA":
                return "answer", None
            # Offered only when it will work: a press that fails would still have put the items on the list.
            return ("as_is" if self._step_to_take(phase["project_id"], phase["task_id"])[1] else None), None
        return None, None

    def defer_goal_issues(self, project_id, run_id):
        """The person lets the stopped stage go on and puts its current problems on the list to be solved
        later. Nothing is verified by this: the host test still has to pass. Console only."""
        run = self._owned(project_id, run_id)
        view = self.get_goal_run(project_id, run_id)
        detail = _json(run["detail"], {}) or {}
        phase = self._phase_run(detail["phase_run_id"]) if detail.get("phase_run_id") else None
        way, why = self._defer_way(run, phase)
        items = [item for item in view["issues"] if phase and item["phase_id"] == phase["phase_id"]]
        if not way or not items:
            raise BridgeError(why or "There is nothing here that can be put off now")
        lines = ["The person has put these off to be solved later. They are not part of this stage's remaining "
                 "work and never block it; name them in risks:"]
        room = (NOTE_MAX - len(lines[0])) // len(items) - 4
        for item in items:
            claim = " ".join(item["text"].split())
            lines.append("- " + (claim if len(claim) <= room else claim[:max(room - 1, 20)] + "…"))
        note = "\n".join(lines)[:NOTE_MAX]
        # On the list first: if going on fails, nothing the person asked to keep is lost.
        self._event_now(run, "goal_issues_deferred", {
            "goal_run_id": run_id, "phase_id": phase["phase_id"],
            "items": [{key: item[key] for key in ("id", "phase_id", "role", "text", "urgency", "rated",
                                                  "environment", "evidence")} for item in items]},
            actor=self._goal_actor())
        with self.store.transaction() as conn:
            self._record_intervention(conn, project_id, phase["task_id"], "user_message", note)
        if way == "review":
            self.resume_goal_run(project_id, run_id, "", "let-review-through")
        elif way == "as_is":
            self.resume_goal_run(project_id, run_id, "", "take-as-is")
        else:
            self.resume_goal_run(project_id, run_id, note)
        return {**self.get_goal_run(project_id, run_id), "deferred": len(items)}

    def _skippable_test(self, run, phase):
        """The failed host test a stopped stage is waiting on, which the person may call this computer's
        problem, as (fingerprint, lines), or None."""
        if run["status"] != "WAITING_USER" or not phase or phase["status"] != "NEEDS_HUMAN":
            return None
        row = self.store.one(
            "SELECT detail FROM flow_escalations WHERE project_id=? AND task_id=? AND status='OPEN' "
            "ORDER BY created DESC LIMIT 1", (phase["project_id"], phase["task_id"]))
        if not row or (_json(row["detail"], {}) or {}).get("verdict") != "HOST_TEST":
            return None
        found = self._host_failure_mark(self._latest_test_result(phase["project_id"], phase["task_id"]))
        return found if found and not self._host_test_skipped(phase["project_id"], phase["task_id"]) else None

    def skip_host_test(self, project_id, run_id):
        """The person says this failure is the computer's, not the code's: the stage goes on without it, in this
        goal only for exactly this failure. It stays unverified and on the list. Console only."""
        run = self._owned(project_id, run_id)
        detail = _json(run["detail"], {}) or {}
        phase = self._phase_run(detail["phase_run_id"]) if detail.get("phase_run_id") else None
        found = self._skippable_test(run, phase)
        if not found:
            raise BridgeError("There is no failed test here to skip")
        mark, lines = found
        self._event_now(run, "goal_host_test_skipped", {
            "goal_run_id": run_id, "phase_id": phase["phase_id"], "signature": mark, "lines": lines},
            actor=self._goal_actor())
        self._event_now(run, "goal_issues_deferred", {
            "goal_run_id": run_id, "phase_id": phase["phase_id"], "items": [{
                "id": f"skipped-test-{mark}", "phase_id": phase["phase_id"], "role": "host_test",
                "text": " ".join(" ".join(lines).split())[:1500] or "The host test did not pass.",
                "urgency": 3, "rated": True, "environment": True, "evidence": ""}]},
            actor=self._goal_actor())
        self.resume_goal_run(project_id, run_id, "The person skipped the host test failure as a problem of "
                                                 "this computer.")
        return self.get_goal_run(project_id, run_id)

    @reads
    def deferred_issues(self, project_id=None):
        """Items put off, optionally scoped to the project making a request."""
        found, written = {}, set()
        rows = self.store.all(
            "SELECT e.project_id,e.goal_id,e.kind,e.detail,e.created,g.title FROM goal_events e JOIN goals g "
            "ON g.project_id=e.project_id AND g.id=e.goal_id WHERE e.kind IN "
            "('goal_issues_deferred','goal_issues_taken_up','goal_issues_dismissed','goal_issues_solved_in_chat',"
            "'goal_issue_added','goal_issue_removed','goal_issues_sent') "
            "AND (? IS NULL OR e.project_id=?) ORDER BY e.seq", (project_id, project_id))
        # the last run of each goal: a card written on work that is over has nowhere else to be
        status = {(r["project_id"], r["goal_id"]): r["status"] for r in self.store.all(
            "SELECT project_id,goal_id,status FROM goal_runs WHERE (? IS NULL OR project_id=?) ORDER BY rowid",
            (project_id, project_id))}
        for row in rows:
            detail = _json(row["detail"], {})
            if row["kind"] == "goal_issue_added":
                if status.get((row["project_id"], row["goal_id"])) in TERMINAL:
                    key = (row["project_id"], detail["item"]["id"])
                    written.add(key)
                    found[key] = {**detail["item"], "project_id": row["project_id"], "goal_id": row["goal_id"],
                                  "goal_title": row["title"], "since": row["created"], "solver": None}
                continue
            if row["kind"] == "goal_issue_removed":
                found.pop((row["project_id"], detail["id"]), None)
                continue
            if row["kind"] == "goal_issues_sent":
                for item in detail.get("items") or []:
                    if (row["project_id"], item.get("id")) in written:
                        found.pop((row["project_id"], item["id"]), None)
                continue
            if row["kind"] == "goal_issues_deferred":
                for item in detail["items"]:
                    found[(row["project_id"], item["id"])] = {
                        **item, "project_id": row["project_id"], "goal_id": row["goal_id"],
                        "goal_title": row["title"], "since": row["created"], "solver": None}
                continue
            for item_id in detail["ids"]:
                key = (row["project_id"], item_id)
                if row["kind"] == "goal_issues_dismissed":
                    found.pop(key, None)
                elif row["kind"] == "goal_issues_solved_in_chat" and key in found:
                    found[key]["chat"] = detail.get("note") or ""
                    found[key]["solved_at"] = row["created"]
                elif key in found:
                    found[key]["solver"] = detail["goal_id"]
        for item in experience_actions.deferred(self, project_id):
            found[(item["project_id"], item["id"])] = item
        for item in found.values():
            item["state"] = "solved" if "chat" in item else "waiting"
            if item["solver"] and "chat" not in item:
                solver = self.store.one(
                    "SELECT g.cancelled, r.status, r.updated FROM goals g LEFT JOIN goal_runs r ON r.project_id=g.project_id "
                    "AND r.goal_id=g.id WHERE g.project_id=? AND g.id=?", (item["project_id"], item["solver"]))
                if solver and not solver["cancelled"] and solver["status"] != "CANCELLED":
                    item["state"] = "solved" if solver["status"] == "PASSED" else "in_progress"
                    item["solved_at"] = solver["updated"] if item["state"] == "solved" else None
                else:
                    item["solver"] = None
        order = {"waiting": 0, "in_progress": 1, "solved": 2}
        return sorted(found.values(), key=lambda i: (order[i["state"]], -i["urgency"], i["since"]))

    def _waiting_deferred(self, project_id, ids):
        waiting = {item["id"]: item for item in self.deferred_issues()
                   if item["project_id"] == project_id and item["state"] == "waiting"}
        if not isinstance(ids, list) or not ids or len(ids) > 30 or any(i not in waiting for i in ids):
            raise BridgeError("Choose items that are still waiting")
        return waiting

    def solve_deferred_issues(self, project_id, answers):
        """A new goal made of the items the person picked, each with how to deal with it. It is only created:
        planning, approval and running happen as for any goal."""
        if not isinstance(answers, list) or any(
                not isinstance(a, dict) or a.get("mode") not in {"ai", "mine"} for a in answers):
            raise BridgeError("Choose items and how to deal with each")
        waiting = self._waiting_deferred(project_id, [a.get("id") for a in answers])
        zh = self.get_project_settings(project_id)["language"] != "en"
        checks = [waiting[a["id"]] for a in answers if waiting[a["id"]].get("check_id")]
        lines = ["解決先前放行的問題。每一項照指定的做法處理：" if zh
                 else "Solve these items that were put off earlier. Deal with each as chosen:"]
        if checks:
            lines = ["請修正下列問題，依操作步驟驗證結果。截圖只供參考。" if zh else
                     "Fix the following issues and verify each scenario. Screenshots are evidence only."]
        for number, answer in enumerate(answers, 1):
            item = waiting[answer["id"]]
            if answer["mode"] == "mine":
                words = _note(answer.get("text"))
                if not words:
                    raise BridgeError("Write how to deal with each item you chose to answer yourself")
                how = ("做法：" if zh else "Do it this way: ") + words
            else:
                how = ("由 AI 決定修法；這台機器做不到的列為風險。" if zh
                       else "Decide the fix yourself; list in risks what cannot be done from this machine.")
            source = f"{item['goal_id']} / {item['phase_id']}"
            lines.append(f"\n{number}. [{source}] {item['text']}\n   {how}")
            if item.get("check_id"):
                lines.extend(experience_actions.attachment_paths(self, item))
        title = (f"解決先前放行的問題（{len(answers)}）" if zh else f"Solve put-off items ({len(answers)})")
        if checks:
            title = f"修正體驗檢查發現的問題（{len(answers)}）" if zh else f"Fix first-use issues ({len(answers)})"
        goal = self.create_goal(project_id, "\n".join(lines), title=title)
        self._mark_deferred(project_id, waiting, [a["id"] for a in answers], "goal_issues_taken_up",
                            {"goal_id": goal["id"]})
        return {"goal_id": goal["id"]}

    def dismiss_deferred_issues(self, project_id, ids):
        """The person decides these need no further work. Kept in the history."""
        waiting = self._waiting_deferred(project_id, ids)
        self._mark_deferred(project_id, waiting, ids, "goal_issues_dismissed", {})
        return {"dismissed": len(ids)}

    def _mark_deferred(self, project_id, waiting, ids, kind, extra):
        actor = self._goal_actor()
        for key in ids:
            if waiting[key].get("check_id"):
                experience_actions.mark_deferred(self, waiting[key], kind, extra)
        ids = [key for key in ids if not waiting[key].get("check_id")]
        for goal_id in {waiting[i]["goal_id"] for i in ids}:
            with self.store.transaction() as conn:
                self._event(conn, project_id, goal_id, kind, actor,
                            {"ids": [i for i in ids if waiting[i]["goal_id"] == goal_id], **extra})

    @staticmethod
    def _original_claim(item):
        original = item.get("original_claim")
        return redact(parse_findings([original])[0][1]).strip()[:600] if original else None

    @staticmethod
    def _issue_id(phase_id, role, claim):
        return hashlib.sha256(f"{phase_id}|{role}|{claim}".encode()).hexdigest()[:12]

    def _resolved_history(self, run, runs, excluded):
        """Read through continuations without copying cards or changing the old goal."""
        result = self._resolved(run, runs, excluded)
        seen = {run["goal_id"]}
        excluded.update(item["id"] for item in result)
        while True:
            link = self.store.one(
                "SELECT detail FROM goal_events WHERE project_id=? AND goal_id=? "
                "AND kind='goal_restarted_from' ORDER BY seq LIMIT 1", (run["project_id"], run["goal_id"]))
            info = _json(link["detail"], {}) if link else {}
            parent = info.get("goal_id")
            if not info.get("continued") or not parent or parent in seen:
                break
            seen.add(parent)
            run = self.store.one("SELECT * FROM goal_runs WHERE project_id=? AND goal_id=? AND id=?",
                                 (run["project_id"], parent, info.get("run_id")))
            if not run:
                break
            runs = self._relevant_phase_runs(run, json.loads(self._plan_version_row(run)["content"]))
            excluded.update(self.accepted_issues(run["project_id"], parent))
            excluded.update(item["id"] for item in self._issues(runs))
            for item in self._resolved(run, runs, excluded):
                result.append({**item, "source_goal": parent})
                excluded.add(item["id"])
        return result

    def _resolved(self, run, runs, still_open):
        """What was a problem of this goal and no longer is, newest first, each with what shows it: a reviewer
        that objected and later passed the work; items the person sent to be solved whose stage then passed; and
        items put off that a later task finished, or a chat reports it handled (which nothing verified). Nothing
        is called solved only because it stopped being mentioned."""
        found = {}

        def add(item, how, at, solver=None, note=""):
            if item["id"] not in still_open and item["id"] not in found:
                found[item["id"]] = {
                    **{key: item.get(key) for key in ("id", "phase_id", "role", "text", "urgency", "rated",
                                                      "environment")},
                    "how": how, "at": at, "solver": solver, "note": note, "state": "solved"}

        project_id, goal_id = run["project_id"], run["goal_id"]
        for phase in runs:
            if phase["status"] == "CANCELLED":
                continue
            gates = {}
            for gate in self.flow_gate_history(project_id, phase["task_id"]):
                gates.setdefault(gate["role_ref"] or gate["role"], []).append(gate)
            for role, history in gates.items():
                if history[-1]["verdict"] != "PASS":
                    continue
                for gate in history[:-1]:
                    for item in (gate["detail"].get("blocking") or []) if gate["verdict"] != "PASS" else []:
                        severity, claim, _ = parse_findings([item.get("claim")])[0]
                        claim = redact(str(claim or "")).strip()[:600]
                        if claim:
                            key = self._original_claim(item) or claim
                            add({"id": self._issue_id(phase["phase_id"], role, key), "phase_id": phase["phase_id"],
                                 "role": role, "text": claim, "environment": False, "rated": True,
                                 "urgency": SEVERITY_RANK.get(severity or item.get("severity"), 3)},
                                "review", history[-1]["created"])
        passed = {phase["phase_id"]: phase for phase in runs if phase["status"] == "PASSED"}
        # A stage that is done, tested and reviewed and only waits for the person's acceptance has passed everything
        # the program can check: a card of the person's own that was sent to it is settled as well.
        awaiting = {phase["phase_id"]: phase for phase in runs if phase["status"] == "AWAITING_ACCEPTANCE"}
        for row in self.store.all(
                "SELECT detail FROM goal_events WHERE project_id=? AND goal_id=? AND kind='goal_issues_sent' "
                "ORDER BY seq", (project_id, goal_id)):
            detail = _json(row["detail"], {})
            for item in detail.get("items") or [] if detail.get("goal_run_id") == run["id"] else []:
                # a card the person wrote is solved by the stage it was sent to, whatever stage it was written in
                own = item.get("role") == "person"
                where = item.get("target") if own else item["phase_id"]
                if where in passed:
                    add(item, "sent", passed[where]["updated"], note=item.get("answer") or "")
                elif own and where in awaiting:
                    add(item, "sent", awaiting[where]["updated"], note=item.get("answer") or "")
                elif own and run["status"] == "PASSED":
                    add(item, "sent", run["updated"], note=item.get("answer") or "")
                elif (when := self._settled_early(runs, item)):
                    add(item, "sent", when, note=item.get("answer") or "")
        for item in self.deferred_issues():
            if item["project_id"] == project_id and item["goal_id"] == goal_id and item["state"] == "solved":
                if "chat" in item:
                    add(item, "chat", item.get("solved_at"), note=item["chat"])
                else:
                    add(item, "task", item.get("solved_at"), solver=item["solver"])
        return sorted(found.values(), key=lambda item: item["at"] or "", reverse=True)[:100]

    def solve_goal_issues(self, project_id, run_id, answers, note=""):
        """The person picked cards and said how each is to be dealt with: their own words, or "let the AI
        decide". A stopped stage is sent back with them; with no stage to send back, a revised plan is asked
        for, which the person approves. Console only."""
        run = self._owned(project_id, run_id)
        if run["status"] != "WAITING_USER":
            raise BridgeError("The run is not waiting; send these when it has stopped")
        view = self.get_goal_run(project_id, run_id)
        issues = {item["id"]: item for item in view["issues"]}
        # the person's own words about the stop, sent in the same press as the items they chose (or alone)
        said = _note(note)
        if (not isinstance(answers, list) or (not answers and not said) or len(answers) > 30
                or any(not isinstance(a, dict) or a.get("id") not in issues
                       or a.get("mode") not in {"ai", "mine"} for a in answers)):
            raise BridgeError("Choose at least one of the listed items and how to deal with it")
        words = {a["id"]: _note(a.get("text")) for a in answers if a["mode"] == "mine"}
        if any(not text for text in words.values()):
            raise BridgeError("Write how to deal with each item you chose to answer yourself")
        head = "Deal with these items now. The person chose how:"
        room = (NOTE_MAX - len(head) - len(said) - sum(len(t) for t in words.values()) - 190 * len(answers)) // max(len(answers), 1)
        if room < 40:
            raise BridgeError("Too much for one send: pick fewer items or write shorter answers")
        lines = [f"The person's answer:\n{said}"] if said else []
        lines += [head] if answers else []
        for number, answer in enumerate(answers, 1):
            issue = issues[answer["id"]]
            claim = " ".join(issue["text"].split())
            claim = claim if len(claim) <= room else claim[:room - 1] + "…"
            how = (f"Do it this way: {words[answer['id']]}" if answer["mode"] == "mine" else
                   "Fix or work around what can be from this machine; list what cannot in risks." if issue["environment"]
                   else "Decide the fix yourself and implement it; list in risks what cannot be done from this machine.")
            lines.append(f"{number}. [{issue['phase_id']}] {claim}\n   -> {how}")
        note = "\n".join(lines)[:NOTE_MAX]
        detail = _json(run["detail"], {}) or {}
        phase = self._phase_run(detail["phase_run_id"]) if detail.get("phase_run_id") else None
        if phase and phase["status"] == "AWAITING_ACCEPTANCE":
            # Finished but not accepted yet: it goes back to its developer. No new plan, nothing to approve.
            self.rework_phase_run(project_id, phase["id"], note)
            sent = "stage"
        elif "resume" in view["actions"] and phase and phase["status"] in ("NEEDS_HUMAN", "PAUSED"):
            # Recorded as the person's words, so every later step of the stage is told, not only the analysis.
            with self.store.transaction() as conn:
                self._record_intervention(conn, project_id, phase["task_id"], "user_message", note)
            self.resume_goal_run(project_id, run_id, note)
            sent = "stage"
        elif "revise" in view["actions"]:
            self.draft_goal_revision(project_id, run_id, note)
            sent = "plan"
        else:
            raise BridgeError("Nothing can take these items now")
        # The items themselves are kept, so that once their stage passes they can be listed as solved.
        target = phase["phase_id"] if sent == "stage" else None
        self._event_now(run, "goal_issues_sent", {"goal_run_id": run_id, "sent": sent, "answers": [
            {"id": a["id"], "mode": a["mode"]} for a in answers], "items": [
            {**{key: issues[a["id"]].get(key) for key in ("id", "phase_id", "role", "text", "urgency", "rated",
                                                          "environment")},
             "answer": words.get(a["id"], ""), "target": target} for a in answers]}, actor=self._goal_actor())
        return {**self.get_goal_run(project_id, run_id), "sent": sent}

    def _finished_facts(self, phase, plan):
        """What a person about to accept a stage wants in one glance, from the record only: what the
        approved plan said it delivers (its tests and reviews passed), who reviewed it, what the last
        reviewer says is still unverified, and the criteria that are the person's to judge."""
        spec = (_json(phase["synthetic"], None) if phase["synthetic"] else
                next((item for item in plan["phases"] if item["id"] == phase["phase_id"]), None)) or {}
        def short(value, limit):
            text = redact(str(value or "")).strip()
            return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"

        reviewed = {}
        for gate in self.flow_gate_history(phase["project_id"], phase["task_id"]):
            reviewed[gate["role_ref"] or gate["role"]] = gate["verdict"]
        unverified = []
        for row in self.store.all(
                "SELECT * FROM agent_executions WHERE project_id=? AND task_id=? AND status='SUCCEEDED' "
                "ORDER BY created DESC", (phase["project_id"], phase["task_id"])):
            if row["role"] in GATE_ROLES:
                report = (decode(row, "result").get("result") or {}).get("report") or {}
                unverified = [short(item, 160) for item in (report.get("risks") or [])[:3] if str(item).strip()]
                break
        document = self._untested_document_task(
            phase["project_id"], phase["task_id"], self._task_flow(phase["project_id"], phase["task_id"]))
        return {
            "title": short(spec.get("title"), 120),
            "delivered": [short(item, 200) for item in (spec.get("outputs") or [])[:6]],
            "reviewed": [role for role, verdict in reviewed.items() if verdict == "PASS"],
            "unverified": unverified,
            "yours": [short(item["statement"], 240) for item in _json(phase["criteria"], [])
                      if document or item["coverage"] != "host_test"][:6],
        }

    @staticmethod
    def _shown_to_a_person(facts):
        """What the stop card lists as missing: not what nobody has to fix (ccc-mcp does it itself, only a remark,
        this computer's limit). Those stay on the page as folded notes."""
        return {**facts, "risks": [item for item in facts.get("risks") or [] if not is_environment(str(item))]}

    def _flagged_step(self, phase):
        """Which role stopped the phase with something to settle, and what it said: its summary, what is
        still missing or at risk, the next step it proposes, and what it did (all short and redacted), so
        a person can answer without going looking for the conversation."""
        latest = self.store.one(
            "SELECT * FROM agent_executions WHERE project_id=? AND task_id=? ORDER BY created DESC LIMIT 1",
            (phase["project_id"], phase["task_id"]))
        if not latest:
            return {}
        report = ((decode(latest, "result").get("result") or {}).get("report") or {})
        def short(value, limit=600):
            return redact(str(value or ""))[:limit]

        def items(key):
            return [short(item, 400) for item in (report.get(key) or [])[:8] if str(item).strip()]

        # A developer that asked nothing has not finished; that is not "something it cannot decide".
        asked = asks_the_person(report.get("next_action"))
        times = 0
        for row in self.store.all(
                "SELECT * FROM agent_executions WHERE project_id=? AND task_id=? AND role=? AND status='SUCCEEDED' "
                "ORDER BY created DESC", (phase["project_id"], phase["task_id"], latest["role"])):
            if not ((decode(row, "result").get("result") or {}).get("report") or {}).get("needs_revision"):
                break
            times += 1
        return {"unfinished": latest["role"] in BUILDER_ROLES and not asked, "times": times,
                "auto": len(self._auto_continues(phase)),
                "asked_role": latest["role_ref"] or latest["role"], "said": short(report.get("summary")),
                "risks": items("risks"),
                "next_action": short(report.get("next_action")),
                "done": items("findings")}

    def _fail_for_cancelled_phase(self, run, phase):
        self._set_goal_status(
            run["id"], "FAILED", expect=LIVE, reason="PHASE_CANCELLED",
            detail={"message": reason_text("PHASE_CANCELLED"), "phase_id": phase["phase_id"],
                    "phase_run_id": phase["id"]}, kind="goal_run_failed")
        return {"status": self._goal_run(run["id"])["status"], "acted": "phase_cancelled"}

    @staticmethod
    def _phase_stopped_by_user(phase):
        return phase["status"] == "CANCELLED" and phase["reason"] != "SUPERSEDED_BY_PLAN_REVISION" and (
            _json(phase["detail"], {}).get("note") != "Superseded by a revised plan"
        )

    def _wait_for_time(self, run, detail=None):
        self._set_goal_status(run["id"], "WAITING_USER", expect=ACTIVE, reason="TIME_BUDGET",
                              detail=detail or {}, resume_to=run["status"])
        return {"status": "WAITING_USER", "acted": "time_budget"}

    def extend_goal_time_web(self, project_id, run_id, stopped_at, confirm, *, spawn=True):
        """One explicit grant per stop. Keep the approved budget and all prior usage immutable."""
        from .approval import confirm_web

        run = self._owned(project_id, run_id)
        goal = run["goal_id"]
        unlimited = confirm == f"EXTEND {goal} UNLIMITED"
        actor = confirm_web(f"EXTEND {goal} " + ("UNLIMITED" if unlimited else "30"), confirm)
        detail = _json(run["detail"], {}) or {}
        phase = detail.get("phase_run_id")
        with self.store.transaction() as conn:
            if (run["status"] != "WAITING_USER" or run["reason"] != "TIME_BUDGET"
                    or stopped_at != run["updated"] or not conn.execute(
                        "SELECT 1 FROM goal_runs g JOIN goals d ON d.id=g.goal_id AND d.project_id=g.project_id "
                        "WHERE g.id=? AND g.updated=? AND g.status='WAITING_USER' AND g.reason='TIME_BUDGET' "
                        "AND d.cancelled IS NULL AND d.current_version=g.plan_version", (run_id, stopped_at)).fetchone()):
                raise BridgeError("This run is no longer waiting for more time.")
            used = self.goal_usage(project_id, goal, conn)["seconds"] / 60
            grant = {"unlimited": True} if unlimited else {"minutes": 30, "until_minutes": round(used + 30, 3)}
            if unlimited:
                conn.execute("UPDATE goals SET role_settings=json_set(COALESCE(role_settings,'{}'),"
                             "'$.step_minutes',0) WHERE project_id=? AND id=?", (project_id, goal))
            self._event(conn, project_id, goal, "goal_time_granted", actor, {
                "goal_run_id": run_id, "run_id": phase, **grant})
            if phase and not conn.execute("SELECT 1 FROM goal_phase_runs WHERE id=? AND goal_run_id=? "
                                          "AND reason='TIME_BUDGET'", (phase, run_id)).fetchone():
                raise BridgeError("The stage changed before time was added.")
            if phase and not self._set_status(
                    phase, "RUNNING", expect=("NEEDS_HUMAN",), kind="phase_run_resumed", actor=actor,
                    detail={"was": "TIME_BUDGET"}, resume_to="HANDOVER", transaction=conn):
                raise BridgeError("The stage changed before time was added.")
            self._set_goal_status(run_id, "RUNNING", expect=("WAITING_USER",), kind="goal_run_resumed",
                                  detail={"was": "TIME_BUDGET"}, actor=actor, transaction=conn)
        if spawn:
            if phase:
                self.wake_phase_run(phase)
            self.wake_goal_run(run_id)
        return self.get_goal_run(project_id, run_id)

    def _start_next_phase(self, run, plan, phase):
        from .manual_acceptance import manual_only

        run_id = run["id"]
        if not manual_only(phase):
            budget = self.goal_budget(run["project_id"], run["goal_id"], json.loads(run["budget"]))
            if budget["dispatches"]["left"] < 1:
                raise BudgetExhausted("DISPATCH_BUDGET", "Goal budget exhausted before the next phase")
            if budget["minutes"]["left"] <= 0:
                return self._wait_for_time(run, {"phase_id": phase["id"]})
        handoff = self._handoff_for(run_id, plan, phase)
        pm = json.loads(run["pm_settings"])
        try:
            started = self.start_phase_run(
                run["project_id"], run["goal_id"], phase["id"], adapter=run["adapter"],
                fake_scenario=run["fake_scenario"] or "success", pm_provider=pm.get("provider"),
                pm_scenario=pm.get("scenario", "success"), pm_timeout=run["pm_timeout"],
                goal_run_id=run_id, handoff=handoff, budget_override=json.loads(run["budget"]))
        except BudgetExhausted:
            raise
        except (BridgeError, PermissionDenied) as exc:
            current = self._goal_run(run_id)
            if current["status"] not in ACTIVE:           # paused or cancelled while this ran
                return {"status": current["status"], "acted": None}
            self._set_goal_status(
                run_id, "WAITING_USER", expect=ACTIVE, reason="SUPERVISOR_ERROR",
                detail={"message": reason_text("SUPERVISOR_ERROR"), "error": redact(str(exc))[:500],
                        "while": f"starting phase {phase['id']}"}, resume_to="RUNNING")
            return {"status": "WAITING_USER", "acted": "phase_refused"}
        return {"status": "RUNNING", "acted": "phase_started", "phase_id": phase["id"],
                "phase_run": started["id"], "already_started": started.get("already_started")}

    def _reconcile(self, run):
        """A goal run that waits because of a phase moves on by itself when that phase does, so a
        person can deal with the phase directly (accept it, resume it) or through the goal."""
        reason = run["reason"]
        detail = _json(run["detail"], {}) or {}
        phase_run = detail.get("phase_run_id")
        row = self._phase_run(phase_run) if phase_run else None
        if row and self._phase_stopped_by_user(row):
            return self._fail_for_cancelled_phase(run, row)
        if reason not in PHASE_DERIVED:
            return {"status": run["status"], "acted": None}
        if reason == "PAUSED_BY_USER" and detail.get("source") != "phase":
            return {"status": run["status"], "acted": None}
        if row and reason == "CHATGPT_HANDOFF" and row["reason"] == reason:
            # Recover a report committed just before a worker or request was interrupted.
            execution_id = _json(row["detail"], {}).get("execution_id")
            execution = self.store.one(
                "SELECT status FROM agent_executions WHERE id=?", (execution_id,))
            if execution and execution["status"] == "SUCCEEDED":
                self._continue_phase_chatgpt_handoff(row, execution_id)
            row = self._phase_run(phase_run)
        # A stage sent back from acceptance can stop again before anyone looks: it no longer waits to be accepted.
        stopped_again = reason == "PHASE_AWAITING_ACCEPTANCE" and row and row["status"] in ("NEEDS_HUMAN", "PAUSED")
        if row and (stopped_again or row["status"] in ("STARTING", "RUNNING", "PASSED") or (
            reason == "CHATGPT_HANDOFF" and row["reason"] != reason
        )):
            moved = self._set_goal_status(
                run["id"], "RUNNING", expect=("WAITING_USER", "PAUSED"), kind="goal_run_resumed",
                detail={"was": reason, "phase_run_id": phase_run, "by": "the phase continued"})
            if moved:
                return self.step_goal_run(run["id"], locked=True)
        return {"status": run["status"], "acted": None}

    def _cancel_open_phase_runs(self, run, why):
        for row in self.store.all(
            "SELECT id FROM goal_phase_runs WHERE project_id=? AND goal_id=? AND status IN "
            "('STARTING','RUNNING','PAUSED','NEEDS_HUMAN','AWAITING_ACCEPTANCE')",
            (run["project_id"], run["goal_id"]),
        ):
            try:
                self.cancel_phase_run(run["project_id"], row["id"], why)
            except (BridgeError, PermissionDenied):
                pass

    # ---- control: pause, resume, cancel, accept ------------------------------------------------------------

    def pause_goal_run(self, project_id, run_id, reason="", *, interrupt=False):
        """Stop new steps. The console may also interrupt an active AI without cancelling its task."""
        run = self._owned(project_id, run_id)
        note = _note(reason)
        if run["status"] not in ACTIVE:
            raise BridgeError(f"A goal run that is {run['status']} cannot be paused")
        moved = self._set_goal_status(
            run_id, "PAUSED", expect=ACTIVE, reason="PAUSED_BY_USER", actor=self._goal_actor(),
            detail={"message": reason_text("PAUSED_BY_USER"), "note": note, "source": "goal"},
            resume_to=run["status"], kind="goal_run_paused")
        if moved:
            for row in self.store.all(
                "SELECT id FROM goal_phase_runs WHERE project_id=? AND goal_id=? AND status IN "
                "('STARTING','RUNNING')", (project_id, run["goal_id"])):
                try:
                    self.pause_phase_run(project_id, row["id"], note or "the goal run was paused")
                    if interrupt:
                        # Queued steps have not started and resume_task will wake them.
                        self.store.execute(
                            "UPDATE agent_executions SET cancel_requested=1, "
                            "options=json_set(options,'$.pause_requested',1) "
                            "WHERE project_id=? AND status='RUNNING' AND cancel_requested=0 "
                            "AND task_id=(SELECT task_id FROM goal_phase_runs WHERE id=? AND status='PAUSED')",
                            (project_id, row["id"]))
                except (BridgeError, PermissionDenied):
                    pass
        return self.get_goal_run(project_id, run_id)

    def resume_goal_run(
        self, project_id, run_id, note="", acknowledge=None, operator_confirmed=False, spawn=True,
        by_person=True,
    ):
        """Resume a paused goal run, or one that stopped for a person. What it stopped for is dealt
        with first; nothing that already ran is run again, and no budget is added. A second resume of
        the same stop is refused."""
        run = self._owned(project_id, run_id)
        note = _note(note)
        if run["status"] not in ("PAUSED", "WAITING_USER"):
            raise BridgeError(f"A goal run that is {run['status']} cannot be resumed")
        if run["status"] == "PAUSED" and self.store.one(
                "SELECT 1 FROM agent_executions e JOIN goal_phase_runs p "
                "ON p.task_id=e.task_id AND p.project_id=e.project_id WHERE p.project_id=? AND p.goal_id=? "
                "AND e.status='RUNNING' AND json_extract(e.options,'$.pause_requested')=1",
                (project_id, run["goal_id"])):
            raise BridgeError("The AI is still pausing. Try resuming in a moment.")
        reason = run["reason"]
        goal = self.store.one(
            "SELECT current_version FROM goals WHERE project_id=? AND id=?",
            (project_id, run["goal_id"]))
        # A newer plan version is the way on for a run whose plan cannot be finished as it stands: it
        # continues under it only if a person approved that exact version (see _adopt_plan).
        revised = goal["current_version"] != run["plan_version"]
        detail = _json(run["detail"], {}) or {}
        phase = self._phase_run(detail["phase_run_id"]) if detail.get("phase_run_id") else None
        if phase and self._phase_stopped_by_user(phase):
            self._fail_for_cancelled_phase(run, phase)
            return self.get_goal_run(project_id, run_id)
        if not revised and phase and phase["status"] == "CANCELLED":
            raise BridgeError("Approve a revised plan before resuming this goal.")
        if not revised and reason in GOAL_REASONS and not GOAL_REASONS[reason][1]:
            raise BridgeError(f"This goal run cannot be resumed: {GOAL_REASONS[reason][0]}")
        actor = self._goal_actor()
        target = run["resume_to"] if run["resume_to"] in ACTIVE else "RUNNING"
        if reason == "PHASE_CHECKPOINT":
            self._event_now(run, "goal_checkpoint_confirmed", {
                "goal_run_id": run_id, "phase_ids": detail.get("phase_ids") or [detail.get("phase_id")],
                "note": note or None}, actor=actor)
        if revised or reason in ("PLAN_CHANGED", "PLAN_REVISION_NEEDED"):
            self._adopt_plan(run, actor)
        phase_resumed_here = False
        if reason in ("PHASE_NEEDS_PERSON", "PAUSED_BY_USER", "PRE_IMPLEMENTATION_REVIEW") and detail.get("phase_run_id"):
            row = self.store.one("SELECT status FROM goal_phase_runs WHERE id=?", (detail["phase_run_id"],))
            if row and row["status"] in ("PAUSED", "NEEDS_HUMAN"):
                self.resume_phase_run(
                    project_id, detail["phase_run_id"], note, acknowledge, operator_confirmed,
                    spawn=spawn, by_person=by_person)
                phase_resumed_here = True
        elif reason == "PAUSED_BY_USER":
            for row in self.store.all(
                "SELECT id FROM goal_phase_runs WHERE project_id=? AND goal_id=? AND status='PAUSED'",
                (project_id, run["goal_id"])):
                self.resume_phase_run(project_id, row["id"], note, acknowledge, operator_confirmed,
                                      spawn=spawn, by_person=by_person)
        elif reason in ("ENVIRONMENT_BLOCKED", "HOST_TEST_UNSAFE", "HOST_TEST_INTERRUPTED"):
            recovered = self.recover_workers(project_id, operator_confirmed)
            if recovered.get("host_tests_not_recovered"):
                raise PermissionDenied(
                    "It could not be proven that the old test process is gone, so the tests were not "
                    "run again. Stop it yourself, or confirm as the operator.")
        if not self._set_goal_status(
            run_id, target, expect=("PAUSED", "WAITING_USER"), kind="goal_run_resumed", actor=actor,
            detail={"was": reason, "note": note or None, "acknowledged": acknowledge},
        ):
            # The phase's own resume may already have moved the run on (its supervisor follows the
            # phase): that is the same outcome, not a second resume.
            if not (phase_resumed_here and self._goal_run(run_id)["status"] in ACTIVE):
                raise BridgeError("This goal run was already resumed")
        if spawn:
            self.wake_goal_run(run_id)
        return self.get_goal_run(project_id, run_id)

    def cancel_goal_run(self, project_id, run_id, reason=""):
        """End the goal run, stop its open phase run and its Task. Nothing further is dispatched:
        a phase cannot be started once the run is not running."""
        run = self._owned(project_id, run_id)
        note = _note(reason)
        if run["status"] in TERMINAL:
            return self.get_goal_run(project_id, run_id)
        if self._set_goal_status(
            run_id, "CANCELLED", expect=LIVE, reason="CANCELLED_BY_USER", actor=self._goal_actor(),
            detail={"message": reason_text("CANCELLED_BY_USER"), "note": note},
            kind="goal_run_cancelled"):
            self._cancel_open_phase_runs(run, note or "The goal run was cancelled")
        return self.get_goal_run(project_id, run_id)

    def _owned(self, project_id, run_id):
        run = self._goal_run(run_id)
        if run["project_id"] != project_id:
            raise BridgeError("Goal run not found")
        return run

    def accept_goal_description(self, project_id, run_id):
        """What a person reads before accepting the result themselves."""
        run = self._owned(project_id, run_id)
        last = self._latest_acceptable(run)
        excepted = (_json(run["detail"], {}).get("exception") or {}).get("criteria", [])
        pending = [c for c in last["evidence"]["criteria"] if c["coverage"] != "host_test" and c["id"] not in excepted]
        lines = [f"Accept goal {run['goal_id']}", "",
                 "The listed test failures were accepted as exceptions. Confirm the remaining checks."
                 if run["reason"] == "EXCEPTIONS_RECORDED" else
                 "The host tests passed on the whole project. You are accepting the following yourself:"]
        lines += [f"- {c['id']}: {c['statement']} ({c['kind']})" for c in pending]
        lines += [f"- {p['code']}: {p['detail']}" for p in last["evidence"]["problems"]]
        changed = self._changed_since_verification(run, last)
        if changed is not None:
            lines += ["", "Files were changed after that check" + (f": {', '.join(changed)}" if changed else "")
                      + ". The tests ran on the earlier version; you may still accept."]
        return {"challenge": f"ACCEPT {run['goal_id']}", "description": "\n".join(lines),
                "criteria": pending, "problems": last["evidence"]["problems"], "changed_since": changed}

    def _latest_acceptable(self, run):
        if run["status"] != "WAITING_USER" or run["reason"] not in (
            "FINAL_ACCEPTANCE_NEEDED", "VERIFICATION_NEEDS_PERSON", "EXCEPTIONS_RECORDED"
        ):
            raise BridgeError("This goal run is not waiting for a person's acceptance")
        rows = self._verification_rows(run["id"])
        last = rows[-1] if rows else None
        if last and run["reason"] == "EXCEPTIONS_RECORDED":
            decisions = self._security_events(run, "goal_exception_recorded")
            decision = decisions[-1]["detail"]["exception"] if decisions else {}
            if (last["status"] != "FAILED" or decision.get("verification") != last["id"]
                    or not decision.get("tree") or decision["tree"] != tree_digest(
                        self.goal_root(run["project_id"], run["goal_id"]))["digest"]):
                raise BridgeError("The exception no longer matches this verification.")
            last["exception"] = decision
        elif not last or last["status"] not in ("PASSED", "NEEDS_PERSON"):
            raise BridgeError("There is no passing verification to accept")
        if (last["evidence"].get("ledger_count") != len(self._ledger(run["id"]))
                or last["evidence"].get("plan_sha256") != run["plan_sha256"]):
            raise StaleVerification("The verification is out of date; resume the run to verify again")
        return last

    def _changed_since_verification(self, run, last):
        """None when the files are as verified, else some names of those written since (possibly none to name, as for
        a deleted file). Editing afterwards is the person's right: it is said before they accept, never a wall."""
        root = self.goal_root(run["project_id"], run["goal_id"])
        if tree_digest(root)["digest"] == last["evidence"]["tree"]["digest"]:
            return None
        return _changed_after(root, last["finished"])

    def verify_again_instead_of_accepting(self, project_id, run_id, stale):
        """The person pressed accept, but the stages or the plan changed since the verification, so what was verified
        is not this goal's work any more: the whole project is tested again at once. (Files edited afterwards by hand
        do not come here: the person is told and may still accept.) Console only."""
        # A run waiting for acceptance is not one that "resume" applies to: it goes straight back to verifying.
        self._set_goal_status(
            run_id, "VERIFYING", expect=("WAITING_USER",), kind="goal_run_resumed", actor=self._goal_actor(),
            detail={"was": "FINAL_ACCEPTANCE_NEEDED", "by": "the verification was out of date",
                    "changed": stale.changed})
        self.wake_goal_run(run_id)
        return {"reverifying": True, "changed": stale.changed}

    def accept_goal_local(self, project_id, run_id):
        from .approval import confirm_local

        info = self.accept_goal_description(project_id, run_id)
        identity = confirm_local(info["description"], info["challenge"])
        return self._accept_goal(project_id, run_id, identity)

    def accept_goal_web(self, project_id, run_id, typed_confirmation):
        info = self.accept_goal_description(project_id, run_id)
        if typed_confirmation != info["challenge"]:
            raise PermissionDenied("The confirmation text does not match.")
        return self._accept_goal(project_id, run_id, self._goal_actor())

    def _accept_goal(self, project_id, run_id, identity):
        run = self._owned(project_id, run_id)
        last = self._latest_acceptable(run)
        changed = self._changed_since_verification(run, last)
        self._set_goal_status(
            run_id, "PASSED", expect=("WAITING_USER",), reason="PASSED_WITH_ACCEPTANCE", actor=identity,
            kind="goal_run_passed",
            detail={"accepted_by": identity, "verification": last["id"],
                    **({"exception": json.loads(run["detail"])["exception"]}
                       if run["reason"] == "EXCEPTIONS_RECORDED" else {}),
                    # honest history: the person accepted although these were edited after the tests ran
                    **({"changed_after_verification": changed} if changed is not None else {}),
                    "acceptance": self.acceptance_matrix(last, identity),
                    "criteria": [c["id"] for c in last["evidence"]["criteria"]
                                 if c["coverage"] != "host_test"],
                    "problems": [p["code"] for p in last["evidence"]["problems"]]})
        return self.get_goal_run(project_id, run_id)

    # ---- a different plan ------------------------------------------------------------------------------------

    def draft_goal_revision(
        self, project_id, run_id, change_request=None, *, fake_scenario="success", provider=None,
        timeout=300, spawn=True,
    ):
        """Ask the Delivery PM to draft a revised plan for a goal run that stopped for a person. The
        draft is a new, unapproved version: it changes nothing about the run until a person approves
        that exact version and resumes. The phase run that was open is ended (a phase cannot be
        re-run), and the request is counted against the goal's budget."""
        run = self._owned(project_id, run_id)
        if run["status"] != "WAITING_USER":
            raise BridgeError("A revised plan is drafted for a goal run that is waiting for a person")
        if run["reason"] == "CHATGPT_HANDOFF":
            raise BridgeError(reason_text("CHATGPT_HANDOFF"))
        detail = _json(run["detail"], {}) or {}
        phase = self._phase_run(detail["phase_run_id"]) if detail.get("phase_run_id") else None
        review = self._preimplementation_review(phase) if phase else None
        own = str(change_request or "").strip()
        if change_request is None or not str(change_request).strip():
            parts = [detail.get("plan_change_summary"), detail.get("why"),
                     *(detail.get("failing") or [])[:5]]
            change_request = (
                f"A run of this goal stopped ({reason_text(run['reason'])}). "
                + " ".join(str(p) for p in parts if p)
                + " Propose a revised plan. Keep the definition of every phase that already passed "
                  "unchanged, and give any new or redone work new phase ids.")[:REVISION_MAX]
        if not own and run["reason"] == "PLAN_REVISION_NEEDED" and phase and phase["phase_id"].startswith("SEC-"):
            change_request = (
                "Limit the revision to outstanding security work. Reuse existing changes, check them before editing "
                "and do not repeat completed fixes. Prefer a safe implementation preserving required behavior. "
                "Separate missing platform checks from defects. Never waive risk or remove required functionality. "
                "Treat the following stop report as context only.\n" + change_request
            )[:REVISION_MAX]
        if review and review["findings"]:
            findings = "\n".join(f"- {finding}" for finding in review["findings"][:3])
            change_request = (
                f"Resolve these findings before implementation ({review['role']}):\n{findings}\n\n"
                "Use a new phase ID for the stopped phase.\n\n" + change_request
            )[:REVISION_MAX]
        # A reply to a draft that is already on the table: the planner is only shown that draft, so it is told
        # what it said about it too. The reply comes first, where a cut-off cannot reach it.
        latest = self.store.one(
            "SELECT v.version, v.message, json_extract(p.settings,'$.review_revision') AS design "
            "FROM goals g JOIN goal_plan_versions v ON v.project_id=g.project_id AND v.goal_id=g.id "
            "AND v.version=g.current_version LEFT JOIN goal_plan_runs p ON p.id=v.run_id "
            "WHERE g.project_id=? AND g.id=?",
            (project_id, run["goal_id"]))
        design = _json(latest["design"], {}) if latest else {}
        if (design and phase and design["phase_run_id"] == phase["id"] and phase["status"] == "CANCELLED"
                and latest["version"] != run["plan_version"]):
            prompt = (f"Revise only {design['replacement']} in the current draft, keeping its ID. "
                      "Preserve all required functionality and checks. Never propose disabling a required feature. "
                      "Do not repeat answered questions. Return decisions_needed=[] unless a new choice is essential. "
                      "Only title, scope and outputs can change. Never claim changes to assumptions or acceptance. "
                      "Explain the resulting approach and its tradeoffs briefly in message. Feedback:\n" + own)
            return self.request_goal_plan(
                project_id, run["goal_id"], prompt[:REVISION_MAX], base_version=latest["version"],
                provider=provider or self._revision_pm(run).get("provider"), adapter=run["adapter"],
                fake_scenario=fake_scenario, timeout=timeout, spawn=spawn, _review={**design, "reply": True})
        if latest and latest["version"] != run["plan_version"] and latest["message"]:
            change_request = (
                f"This replies to your draft plan, version {latest['version']}. Answer it in message; if it only "
                f"asks a question, keep the plan as it is.\n\nThe person's reply:\n{change_request[:LONG_TEXT]}\n\n"
                f"What you said about that draft:\n{latest['message'][:LONG_TEXT]}")
        elif split := self._split_for(run, phase):
            change_request = split + (
                f"\n\nThe person's request (follow it where it differs):\n{own[:LONG_TEXT]}" if own else "")
        used = sorted({
            row["phase_id"] for row in self.store.all(
                "SELECT phase_id FROM goal_phase_runs WHERE project_id=? AND goal_id=? AND "
                "COALESCE(kind,'PLAN')='PLAN' AND status<>'PASSED'", (project_id, run["goal_id"]))})
        if used:
            change_request = (
                change_request[:REVISION_MAX - 1000]
                + f"\n\nThese phase ids already ran and cannot be used again: {', '.join(used)}. "
                  "Give their work new phase ids (for example append a letter)."
            )
        for row in self.store.all(
            "SELECT id FROM goal_phase_runs WHERE project_id=? AND goal_id=? AND status IN "
            "('PAUSED','NEEDS_HUMAN','AWAITING_ACCEPTANCE')", (project_id, run["goal_id"])):
            self.cancel_phase_run(project_id, row["id"], "Superseded by a revised plan", superseded=True)
        pm = self._revision_pm(run)
        planned = self.request_goal_plan(
            project_id, run["goal_id"], change_request, provider=provider or pm.get("provider"),
            adapter=run["adapter"], fake_scenario=fake_scenario, timeout=timeout, spawn=spawn)
        self._event_now(run, "goal_run_revision_requested",
                        {"goal_run_id": run_id, "planning_run": planned["id"]},
                        actor=self._goal_actor())
        return planned

    def _revision_problems(self, run, old, fresh):
        """What stops a revised plan from continuing this run, as [{phase, code}] (empty when it can):
        a phase that passed must be unchanged, and a phase that ended without passing cannot run again
        under the same id."""
        problems = []
        for row in self.store.all(
            "SELECT * FROM goal_phase_runs WHERE project_id=? AND goal_id=? AND "
            "COALESCE(kind,'PLAN')='PLAN'", (run["project_id"], run["goal_id"])):
            pid = row["phase_id"]
            if row["status"] == "PASSED":
                if pid not in fresh or canonical(fresh[pid]) != canonical(old.get(pid)):
                    problems.append({"phase": pid, "code": "PASSED_CHANGED"})
            elif pid in fresh and pid in old:
                problems.append({"phase": pid, "code": "REUSED_ID"})
        return problems

    def _adopt_plan(self, run, actor):
        """Continue under a newer plan version, but only one a person approved, and only if it keeps
        everything that already passed exactly as it was. Anything else stays refused."""
        goal = self.store.one(
            "SELECT * FROM goals WHERE project_id=? AND id=?", (run["project_id"], run["goal_id"]))
        if goal["current_version"] == run["plan_version"]:
            problem = self._plan_problem(run, dict(goal))
            if problem:
                raise PermissionDenied(problem)
            return
        new = self.store.one(
            "SELECT * FROM goal_plan_versions WHERE project_id=? AND goal_id=? AND version=?",
            (run["project_id"], run["goal_id"], goal["current_version"]))
        approval = self.store.one(
            "SELECT * FROM goal_approvals WHERE project_id=? AND goal_id=? AND plan_version=?",
            (run["project_id"], run["goal_id"], goal["current_version"]))
        if not new or not approval or approval["plan_sha256"] != new["sha256"]:
            raise PermissionDenied(
                f"Plan version {goal['current_version']} is not approved. A person must approve "
                "exactly that version before this goal run continues under it")
        if self.store.one(
            "SELECT 1 FROM goal_plan_runs WHERE project_id=? AND goal_id=? AND status IN "
            "('QUEUED','RUNNING')", (run["project_id"], run["goal_id"])):
            raise BridgeError("The Delivery PM is still drafting the revised plan")
        old_plan = json.loads(self._plan_version_row(run)["content"])
        new_plan = json.loads(new["content"])
        old = {p["id"]: p for p in old_plan["phases"]}
        fresh = {p["id"]: p for p in new_plan["phases"]}
        problems = [
            (f"phase {item['phase']} already passed and must stay exactly as it was"
             if item["code"] == "PASSED_CHANGED" else
             f"phase {item['phase']} ended without passing and cannot run again; give the "
             "work a new phase id")
            for item in self._revision_problems(run, old, fresh)
        ]
        if problems:
            raise PermissionDenied("The revised plan cannot continue this run: " + "; ".join(problems))
        with self.store.transaction() as conn:
            conn.execute(
                "UPDATE goal_runs SET plan_version=?,plan_sha256=?,approval_id=? WHERE id=? AND "
                "status IN ('WAITING_USER','PAUSED')",
                (new["version"], new["sha256"], approval["id"], run["id"]))
            self._event(
                conn, run["project_id"], run["goal_id"], "goal_run_plan_adopted", actor,
                {"goal_run_id": run["id"], "from_version": run["plan_version"],
                 "to_version": new["version"], "plan_sha256": new["sha256"],
                 "approval_id": approval["id"],
                 "new_phases": sorted(set(fresh) - set(old))})

    # ---- recovery, on a person's request or when the console starts ------------------------------------------------

    def wake_idle_goal(self, project_id, run_id):
        """Wake just this idle run without sweeping unrelated workers."""
        view = self.get_goal_run(project_id, run_id)
        if not view["stalled"]:
            return {"woken": False}
        phase = (view.get("current") or {}).get("phase_run_id")
        woken = self.wake_phase_run(phase) if phase else self.wake_goal_run(run_id)
        if not woken and self.get_goal_run(project_id, run_id)["stalled"]:
            raise BridgeError("Could not wake this step. Check the worker log.")
        return {"woken": woken}

    def recover_goal_runs(self, project_id, operator_confirmed=False, spawn_only=False):
        """Pick up goal runs whose supervisor died. What is stuck is looked at in the engine's own
        safe order: workers that stopped are closed as interrupted, an unsafe leftover host test is
        refused (and stops the run for a person), then the run is stepped again from durable state.
        `spawn_only` (the console's watchdog) merely wakes them."""
        self.project(project_id)
        report = []
        for row in self.store.all(
            "SELECT * FROM goal_runs WHERE project_id=? AND status IN ('RUNNING','VERIFYING')",
            (project_id,),
        ):
            if self._supervisor_alive(row["id"]):
                report.append({"goal_run_id": row["id"], "skipped": "a supervisor is stepping it"})
                continue
            if spawn_only:
                report.append({"goal_run_id": row["id"], "woken": self.wake_goal_run(row["id"])})
                continue
            phases = self.recover_phase_runs(project_id, operator_confirmed)
            step = self.run_goal_worker(row["id"], recovering=True)
            self._event_now(row, "goal_run_recovered", {
                "goal_run_id": row["id"], "phase_runs": phases, "acted": step.get("acted")})
            report.append({"goal_run_id": row["id"], "phase_runs": phases,
                           "status": step.get("status"), "acted": step.get("acted")})
        return report

    def wake_stalled_goal_runs(self):
        """Used by the console's watchdog: wake every live goal run (of any project) that has no
        supervisor and has been quiet for a while. Wakes only; recovery of dead workers stays an
        explicit act. Returns the ids woken."""
        woken = []
        for row in self.store.all(
            "SELECT id,updated FROM goal_runs WHERE status IN ('RUNNING','VERIFYING') OR ("
            "status='WAITING_USER' AND reason='CHATGPT_HANDOFF' AND EXISTS ("
            "SELECT 1 FROM goal_phase_runs p LEFT JOIN agent_executions e "
            "ON e.id=json_extract(p.detail,'$.execution_id') "
            "WHERE p.id=json_extract(goal_runs.detail,'$.phase_run_id') "
            "AND (p.reason IS NOT 'CHATGPT_HANDOFF' OR e.status='SUCCEEDED')))"
        ):
            if self._supervisor_alive(row["id"]):
                continue
            idle = time.time() - self._clock(row["updated"]).timestamp()
            if idle > min(self.goal_wake_seconds, self.goal_stall_seconds) and self.wake_goal_run(row["id"]):
                woken.append(row["id"])
        return woken

    # ---- reading ------------------------------------------------------------------------------------------------------

    def _goal_run_row_view(self, row):
        reason = row["reason"]
        return {
            "id": row["id"], "goal_id": row["goal_id"], "status": row["status"], "reason": reason,
            "reason_text": reason_text(reason) if reason else None,
            "resumable": bool(reason in GOAL_REASONS and GOAL_REASONS[reason][1]) if row["status"] in (
                "PAUSED", "WAITING_USER") else False,
            "detail": _json(row["detail"], {}), "plan_version": row["plan_version"],
            "plan_sha256": row["plan_sha256"], "adapter": row["adapter"],
            "created": row["created"], "updated": row["updated"], "finished": row["finished"],
        }

    @reads
    def get_goal_run_for_goal(self, project_id, goal_id):
        row = self.store.one(
            "SELECT id FROM goal_runs WHERE project_id=? AND goal_id=?", (project_id, goal_id))
        return self.get_goal_run(project_id, row["id"]) if row else None

    @reads
    def goal_run_usage(self, project_id, run_id):
        """What the AI steps of this goal have used, from each step's own record, and what is left of the
        limits of the tools it runs on."""
        row = self._owned(project_id, run_id)
        return self._usage_report(project_id, row["goal_id"], row)

    @reads
    def goal_planning_usage(self, project_id, goal_id):
        """Read planning costs and local index hints even before a goal run exists."""
        with self.store.connect() as conn:
            goal = self._goal(conn, project_id, goal_id)
        report = self._usage_report(project_id, goal_id, None)
        if (self._run_mode(project_id, goal_id) in ("quick", "standard")
                and {"codebase-memory", "codebase-memory-mcp"}.intersection(self.effective_mcp_servers(project_id))):
            from ..adapters.code_index import hints

            index = hints(self.goal_root(project_id, goal_id), goal["requirement"], preview=True)
            report["index"] = index or {"indexed_at": None}
        return report

    def _usage_report(self, project_id, goal_id, row):
        ledger = run_policy.accounting(self.store, project_id, goal_id)
        found = self.store.all(
            "SELECT e.agent,e.id,e.role,COALESCE(r.phase_id,'SECURITY') AS phase_id,"
            "json_extract(e.result,'$.invocation.resources') AS resources FROM agent_executions e "
            "LEFT JOIN goal_phase_runs r ON r.project_id=e.project_id AND r.task_id=e.task_id "
            "WHERE e.project_id=? AND (r.goal_id=? OR e.task_id=?) AND e.status NOT IN ('QUEUED','RUNNING') "
            "ORDER BY e.created DESC", (project_id, goal_id, goal_id + "-SECURITY"))
        evidence = [{"id": e["id"], "role": e["role"], "phase": e["phase_id"], "agent": e["agent"],
                     "resources": _json(e["resources"], None)} for e in found]
        actions = {item["kind"]: item["n"] for item in self.store.all(
            "SELECT kind,COUNT(*) AS n FROM goal_events WHERE project_id=? AND goal_id=? AND kind IN "
            "('phase_step_continued','phase_step_given_more_time','phase_step_decided','phase_auto_resumed') "
            "GROUP BY kind", (project_id, goal_id))}
        pm = self.goal_pm_settings(project_id, goal_id, row["id"], _json(row["pm_settings"], {}) or {}) if row else {}
        tools = sorted({item["agent"] for item in found if item["agent"] in ("codex", "claude", "gemini")}
                       | ({pm.get("provider")} & {"codex", "claude", "gemini"}))
        history = []
        fewest = {}
        previous_checks = {}
        for attempt in self.store.all(
                "SELECT r.phase_id,a.number,a.outcome,a.evidence FROM goal_phase_attempts a "
                "JOIN goal_phase_runs r ON a.run_id=r.id WHERE r.project_id=? AND r.goal_id=? "
                "AND a.finished IS NOT NULL ORDER BY a.finished", (project_id, goal_id)):
            facts = _json(attempt["evidence"], {}) or {}
            if facts.get("failed_checks") and facts.get("builder_execution"):
                key = (attempt["phase_id"], canonical(facts.get("test", {}).get("command")))
                previous = fewest.get(key)
                if previous is None or len(facts["failed_checks"]) < len(previous["failed"]):
                    if previous:
                        previous["fewest"] = False
                    fewest[key] = {"failed": facts["failed_checks"], "fewest": True}
                    best = fewest[key]
                else:
                    best = {}
            else:
                best = {}
            best.update({"phase": attempt["phase_id"], "attempt": attempt["number"],
                            "failed": facts.get("failed_checks", []), "execution": facts.get("builder_execution"),
                            "regressions": facts.get("regressions", [])})
            best["builder_tokens"] = ledger["executions"].get(best["execution"])
            counts = facts.get("pytest_counts")
            phase = attempt["phase_id"]
            prior = previous_checks.pop(phase, None)
            if counts and facts.get("failed_checks"):
                group = (canonical(facts["test"]["command"]), counts["total"])
                if prior and prior[0] == group and attempt["number"] == prior[1] + 1:
                    best["failure_delta"] = counts["failed"] - prior[2]
                previous_checks[phase] = (group, attempt["number"], counts["failed"])
            history.append(best)
        return {"finished": row["finished"] if row and row["adapter"] == "real" and row["status"] == "PASSED" else None,
                "project_id": project_id, "history": history, **run_policy.insights(self.store, project_id, goal_id, ledger),
                "spent": ledger["spent"], "costs": ledger["costs"], "cli_starts": ledger["cli_starts"],
                "tools": tools, "evidence": evidence, "automatic": actions,
                "quota": self.agent_usage() if row else {}}

    def _phase_cards(self, plan, runs, skipped):
        """The list and the detail page must agree on dependencies, integration and stop reasons."""
        by_phase = {r["phase_id"]: r for r in runs}
        passed = {pid for pid, r in by_phase.items() if r["status"] == "PASSED"}
        for item in [*plan["phases"], *[
            _json(r["synthetic"], {}) for r in runs if (r["kind"] or "PLAN") == "INTEGRATION"
        ]]:
            r = by_phase.get(item["id"])
            if r is not None:
                state = r["status"]
            else:
                state = "READY" if all(d in passed for d in item["depends_on"]) else "BLOCKED"
            entry = {
                "id": item["id"], "title": item["title"], "depends_on": item["depends_on"],
                "kind": "INTEGRATION" if item["id"].startswith("INT-") else "PLAN",
                "state": state, "outputs": item["outputs"],
                "phase_run_id": r["id"] if r else None, "task_id": r["task_id"] if r else None,
                "reason": self._phase_stop_reason(r) if r else None,
                "waiting_for": [d for d in item["depends_on"] if d not in passed] if r is None else [],
            }
            entry["reason_text"] = reason_text(entry["reason"]) if entry["reason"] else None
            entry["left_undone"] = item["id"] in skipped
            if r is not None and r["status"] in PHASE_ACTIVE:
                entry["working"] = self.store.one(
                    "SELECT role,agent,status,created FROM agent_executions WHERE project_id=? "
                    "AND task_id=? AND status IN ('QUEUED','RUNNING') ORDER BY created DESC",
                    (r["project_id"], r["task_id"]))
            yield entry, r

    @reads
    def get_goal_run(self, project_id, run_id):
        """Everything about a goal run for a person to read: where each phase stands, who is working,
        what the whole goal has used, what the final verification found, and what to do next."""
        row = self._owned(project_id, run_id)
        summary = self._goal_run_row_view(row)
        if row["status"] in ("PASSED", "VERIFYING") or row["reason"] in ("VERIFICATION_NEEDS_PERSON", "FINAL_ACCEPTANCE_NEEDED"):
            from .experience import delivery_state

            check = self.experience(project_id, "goal", row["goal_id"])
            if check and self.store.one("SELECT 1 FROM experience_runs WHERE id=? AND source=?", (check["id"], run_id)):
                summary["experience"] = check
                summary["delivery_state"] = delivery_state(row["status"], check)
        version = self._plan_version_row(row)
        plan = json.loads(version["content"])
        limits = _json(row["budget"], {})
        budget = self.goal_budget(project_id, row["goal_id"], limits)
        runs = self._relevant_phase_runs(row, plan)
        paused_phase = next((r for r in runs if r["id"] == summary["detail"].get("phase_run_id")), None)
        blocked_review = bool(paused_phase and self._phase_stop_reason(paused_phase) == "PRE_IMPLEMENTATION_REVIEW")
        if blocked_review and row["status"] == "WAITING_USER":
            summary.update(reason="PRE_IMPLEMENTATION_REVIEW", reason_text=reason_text("PRE_IMPLEMENTATION_REVIEW"),
                           resumable=True)
        # Asking for a new plan ends the stage the run was stopped on: nobody is working on what was sent to it.
        replaced = (paused_phase["phase_id"] if row["status"] == "WAITING_USER" and paused_phase
                    and paused_phase["status"] == "CANCELLED" and not self._phase_stopped_by_user(paused_phase)
                    else None)
        summary["stage_replaced"] = bool(replaced)
        summary["newer_stages"] = self._unrun_newer_stages(row)
        if replaced and summary["reason"] == "PHASE_AWAITING_ACCEPTANCE":
            # "Done, accept it" is not true of a withdrawn stage, so nothing recorded about that stop is told.
            summary.update(reason="STAGE_REPLACED", reason_text=reason_text("STAGE_REPLACED"), resumable=False)
            summary["detail"] = {"phase_id": replaced, "phase_run_id": paused_phase["id"],
                                 "message": reason_text("STAGE_REPLACED")}
        revision = None
        if row["status"] in ("PAUSED", "WAITING_USER"):
            current = self.store.one(
                "SELECT current_version FROM goals WHERE project_id=? AND id=?",
                (project_id, row["goal_id"]))
            newer = self.store.one(
                "SELECT version,content FROM goal_plan_versions WHERE project_id=? AND goal_id=? "
                "AND version=?", (project_id, row["goal_id"], current["current_version"]))
            if newer and newer["version"] != row["plan_version"]:
                revision = {"version": newer["version"], "problems": self._revision_problems(
                    row, {p["id"]: p for p in plan["phases"]},
                    {p["id"]: p for p in json.loads(newer["content"])["phases"]})}
        stopped_phase = None if summary["reason"] == "STAGE_REPLACED" else paused_phase
        if row["status"] == "WAITING_USER" and stopped_phase and not summary["detail"].get("gate"):
            facts = self._gate_facts(paused_phase)
            if facts:
                summary["detail"] = {**summary["detail"], "gate": facts,
                                     "phase_reason": summary["detail"].get("phase_reason") or paused_phase["reason"]}
        if (row["status"] == "WAITING_USER" and stopped_phase and not summary["detail"].get("test_command")
                and paused_phase["reason"] == "PM_NEEDS_HUMAN"):
            summary["detail"] = {**summary["detail"], "phase_reason": "PM_NEEDS_HUMAN",
                                 **self._pm_stop_facts(paused_phase)}
        if (row["status"] == "WAITING_USER" and stopped_phase and "unfinished" not in summary["detail"]
                and self._phase_stop_reason(paused_phase) in ("TASK_NEEDS_DECISION", "PLAN_REVIEW_NEEDED")):
            # Runs stopped before the page learned to name the role: say who flagged what, now.
            summary["detail"] = {**summary["detail"], "phase_reason": self._phase_stop_reason(paused_phase),
                                 **self._shown_to_a_person(self._flagged_step(paused_phase))}
        if (row["status"] == "WAITING_USER" and stopped_phase
                and self._phase_stop_reason(paused_phase) == "TASK_NEEDS_DECISION"
                and self.store.one("SELECT 1 FROM tasks WHERE project_id=? AND id=? AND state='AWAITING_PM_REVIEW'",
                                   (project_id, paused_phase["task_id"]))):
            handoff = self._saved_handoff(project_id, paused_phase["task_id"])
            if handoff:
                summary["detail"] = {**summary["detail"], "handoff": handoff}
        if (row["status"] == "WAITING_USER" and stopped_phase
                and paused_phase["reason"] in TOOL_STOPS):
            # An AI tool did not run: say which stop this is and what the tool itself reported.
            summary["detail"] = {
                **summary["detail"], "phase_reason": paused_phase["reason"],
                "error": redact(str((_json(paused_phase["detail"], {}) or {}).get("error") or ""))[:400]}
        if row["status"] == "WAITING_USER" and stopped_phase and paused_phase["reason"] in (*TOOL_STOPS, "EXECUTION_ERROR"):
            # The step did not run because the tool's sign-in is gone: the page tells the person to sign in
            # again instead of showing the tool's own words.
            stop = _json(paused_phase["detail"], {}) or {}
            execution = (self.store.one("SELECT agent FROM agent_executions WHERE id=?", (stop["execution_id"],))
                         if stop.get("execution_id") else None)
            agent = execution["agent"] if execution else (
                self.goal_pm_settings(project_id, row["goal_id"], run_id, _json(row["pm_settings"], {}) or {}).get("provider")
                if str(paused_phase["reason"]).startswith("PM_") else None)
            tool = sign_in_tool(stop.get("error"), agent)
            if tool:
                summary["detail"] = {**summary["detail"], "sign_in": tool, "sign_in_role": stop.get("role")}
            bad = unusable_model(stop.get("error"), agent)
            if bad:
                summary["detail"] = {**summary["detail"], "bad_model": bad}
        if (row["status"] == "WAITING_USER" and stopped_phase and not summary["detail"].get("files")
                and self._phase_stop_reason(paused_phase) == "COMMENT_REVIEW_NEEDED"):
            # Stopped before the page learned to say it: not a failed run, files wait for a person.
            summary["detail"] = {
                **summary["detail"], "phase_reason": "COMMENT_REVIEW_NEEDED",
                "phase_message": reason_text("COMMENT_REVIEW_NEEDED"),
                "files": [redact(str(name))[:200] for name in self._latest_unchecked_files(paused_phase)[:20]]}
        if row["status"] == "WAITING_USER" and stopped_phase and paused_phase["reason"] == "PROTECTED_PATH":
            paths = (_json(paused_phase["detail"], {}) or {}).get("paths") or []
            still = protected_changes([item["path"] for item in paths])
            summary["detail"] = {
                **summary["detail"],
                "phase_message": reason_text("PROTECTED_PATH") if still else
                "This stop came from a rule that no longer exists. Nothing to check: resume the run.",
                "needs_acknowledgement": bool(still),
                "files": [redact(str(item["path"]))[:200] for item in (still or paths)[:20]]}
        if row["status"] == "WAITING_USER" and summary["detail"].get("phase_run_id"):
            # A developer that could not finish: was smaller stages asked for, and may it still be done by itself?
            stopped = summary["detail"]["phase_run_id"]
            if summary["detail"].get("unfinished"):
                summary["detail"] = {**summary["detail"], "can_split": not self._is_split_piece(
                    row, summary["detail"].get("phase_id"))}
            asked = next((e for e in self._split_events(row) if e["phase_run_id"] == stopped), None)
            failed = next((e for e in reversed([_json(item["detail"], {}) for item in self.store.all(
                "SELECT detail FROM goal_events WHERE project_id=? AND goal_id=? AND kind='goal_phase_split_failed' "
                "ORDER BY seq", (project_id, row["goal_id"]))]) if e["phase_run_id"] == stopped), None)
            if asked or failed:
                summary["split"] = {"phase_id": (asked or {}).get("phase_id") or summary["detail"].get("phase_id"),
                                    "asked": bool(asked), "error": (failed or {}).get("error")}
        if row["status"] == "WAITING_USER" and summary.get("reason") == "PHASE_AWAITING_ACCEPTANCE":
            waiting = next((r for r in runs if r["id"] == summary["detail"].get("phase_run_id")), None)
            if waiting is not None:
                summary["detail"] = {**summary["detail"],
                                     "tested": self._host_test_passed(project_id, waiting["task_id"]),
                                     "finished": self._finished_facts(waiting, plan)}
        if stopped_phase and row["status"] == "WAITING_USER" and self._review_waiting_only(stopped_phase):
            summary["detail"] = {**summary["detail"], "review_can_go_on": True}
        stop = summary["detail"] if row["status"] == "WAITING_USER" else {}
        accepted = self.accepted_issues(project_id, row["goal_id"])
        claims = {code: item["text"] for code, item in accepted.items()}
        summary["issues"] = [
            item for item in self._issues(
                runs, paused_phase if row["status"] == "WAITING_USER" else None, stop,
                accepting=summary["reason"] == "PHASE_AWAITING_ACCEPTANCE" and row["status"] == "WAITING_USER")
            if item["id"] not in accepted and not is_accepted(item["text"], claims)]
        summary["accepted"] = list(accepted.values())
        done = {r["phase_id"] for r in runs if r["status"] in ("PASSED", "AWAITING_ACCEPTANCE")}
        for card in self.own_issues(project_id, row["goal_id"]).values():
            sent = card.pop("sent")
            if card["id"] in accepted or (sent and (sent.get("target") in done or row["status"] == "PASSED")):
                continue
            if not sent and row["status"] in TERMINAL:
                continue                                  # kept on the list to be solved later
            # sent to a stage that was then withdrawn: nobody is working on it, and it can be sent again
            withdrawn = sent and replaced and sent.get("target") == replaced
            state = "yours" if not sent or withdrawn else "tried" if row["status"] == "WAITING_USER" else "sent"
            summary["issues"].append({**card, "state": state})
        if row["status"] not in TERMINAL:
            summary["issues"] = self._sent_since_it_stopped(row, summary["issues"], accepted, done, replaced, runs)
        if row["status"] in ("RUNNING", "WAITING_USER") and summary["issues"]:
            from .issue_progress import decorate

            for phase in runs:
                if phase["status"] in PHASE_ACTIVE or phase["status"] in ("NEEDS_HUMAN", "PAUSED"):
                    decorate(summary["issues"], self._last_builder_row(phase))
        summary["issues"].sort(key=lambda item: (-item["urgency"], item["environment"]))
        self.attach_translations(project_id, summary)         # cards written in another language than the project's
        if (row["status"] == "WAITING_USER" and paused_phase
                and summary["detail"].get("phase_reason") == "COMMENT_REVIEW_NEEDED"):
            latest = self.store.one(
                "SELECT result FROM agent_executions WHERE project_id=? AND task_id=? ORDER BY created DESC LIMIT 1",
                (project_id, paused_phase["task_id"]))
            saved = (decode(latest, "result").get("result") or {}) if latest else {}
            gone = (saved.get("comment_check") or {}).get("removed") or {}
            # What the developer says it did: without it a stop after a card was sent looks like nothing happened.
            report = saved.get("report") or {}
            summary["detail"] = {**summary["detail"], "said": redact(str(report.get("summary") or ""))[:600],
                                 "left": [redact(str(item))[:300] for item in (report.get("risks") or [])
                                          if not is_environment(str(item))][:5],
                                 "removed": [
                f"{redact(str(path))[:200]}: {redact(str(text))[:200]}" for path, texts in gone.items()
                for text in texts][:30]}
        if row["status"] == "WAITING_USER" and paused_phase:
            # Tools saved since this stop: the page then offers to try again with them. Nothing starts by itself.
            summary["detail"] = {**summary["detail"], "tools_changed": bool(self.store.one(
                "SELECT 1 FROM goal_events WHERE project_id=? AND goal_id=? AND kind='goal_run_tools_switched' "
                "AND created>? AND json_extract(detail,'$.goal_run_id')=?",
                (project_id, row["goal_id"], paused_phase["updated"], row["id"])))}
        summary["resolved"] = self._resolved_history(row, runs, {item["id"] for item in summary["issues"]} | set(accepted))
        way, why = self._defer_way(row, paused_phase)
        count = sum(1 for item in summary["issues"]
                    if paused_phase and item["phase_id"] == paused_phase["phase_id"] and not item["environment"])
        summary["can_defer"] = {"ok": bool(way and count), "count": count, "reason": why}
        found = self._skippable_test(row, paused_phase)
        summary["can_skip_test"] = {"lines": found[1]} if found else None
        summary["security"] = self.security_view(row)
        summary["skipped_tests"] = [_json(item["detail"], {}).get("lines") or [] for item in self.store.all(
            "SELECT detail FROM goal_events WHERE project_id=? AND goal_id=? AND kind='goal_host_test_skipped' "
            "ORDER BY seq", (project_id, row["goal_id"]))]
        # The same words for someone who is not a programmer, when they have been written (core/plain.py).
        summary["plain"] = self.plain_state(project_id, summary)
        ledger = {r["phase_id"]: r for r in self._ledger(run_id)}
        phases, current, chatgpt_handoff = [], None, None
        skipped = self._phases_with_skipped_parts(project_id, row["goal_id"])
        for entry, r in self._phase_cards(plan, runs, skipped):
            entry["recorded"] = entry["id"] in ledger
            if r is not None:
                full = self._run_summary(r)
                entry["attempts"] = full["budget"]["attempts"]
                entry["tries"] = self._finished_tries(r)
                entry["updated"] = r["updated"]
                if r["status"] == "NEEDS_HUMAN" and r["reason"] == "CHATGPT_HANDOFF" and row["status"] in (
                    "RUNNING", "WAITING_USER"
                ):
                    detail = _json(r["detail"], {})
                    chatgpt_handoff = {
                        "phase_id": entry["id"], "task_id": r["task_id"],
                        "execution_id": detail["execution_id"], "role": detail["role"],
                        "tries": self._finished_tries(r),
                    }
                if r["status"] in PHASE_ACTIVE:
                    current = {"phase_id": entry["id"], "phase_run_id": r["id"],
                               "working": entry["working"], "steps": self._stage_steps(r)}
                    if not entry["working"] and self.store.one(
                        "SELECT 1 FROM tasks WHERE project_id=? AND id=? AND state='AWAITING_PM_REVIEW'",
                        (project_id, r["task_id"])):
                        current["handoff"] = self._saved_handoff(project_id, r["task_id"])
            phases.append(entry)
        verification_rows = self._verification_rows(run_id)
        final_test = None
        if row["status"] == "VERIFYING" and verification_rows and verification_rows[-1]["status"] == "RUNNING":
            anchor = verification_rows[-1]["anchor_task_id"]
            if anchor and self._host_test_in_progress(project_id, anchor):
                final_test = self._host_test_timing(project_id, anchor, {"host_test_running": True})
        verifications = [
            {"id": v["id"], "seq": v["seq"], "status": v["status"], "outcome": v["outcome"],
             "started": v["started"], "finished": v["finished"], "evidence": v["evidence"]}
            for v in verification_rows]
        events = [
            {"seq": e["seq"], "kind": e["kind"], "actor": e["actor"], "created": e["created"],
             "detail": _json(e["detail"], {})}
            for e in self.store.all(
                "SELECT * FROM goal_events WHERE project_id=? AND goal_id=? AND "
                "json_extract(detail,'$.goal_run_id')=? ORDER BY seq LIMIT 400",
                (project_id, row["goal_id"], run_id))]
        alive = self._supervisor_alive(run_id)
        idle = time.time() - self._clock(row["updated"]).timestamp()
        phase_busy = any(
            r["status"] in PHASE_ACTIVE and (
                self._stepper_alive(r["id"]) or self.store.one(
                    "SELECT 1 FROM agent_executions WHERE project_id=? AND task_id=? "
                    "AND status IN ('QUEUED','RUNNING')", (project_id, r["task_id"]))
                # the project's own tests run after a step ends and can take minutes: that is work too
                # (read from the table: a stage that has only just begun has no task to ask about yet)
                or self._host_test_in_progress(project_id, r["task_id"]))
            for r in runs)
        # The Delivery PM writing a repair or a plan is somebody working too, with no step of the stage running.
        phase_busy = phase_busy or bool(self.store.one(
            "SELECT 1 FROM goal_phase_repairs WHERE project_id=? AND goal_id=? AND status='RUNNING' UNION ALL "
            "SELECT 1 FROM goal_plan_runs WHERE project_id=? AND goal_id=? AND status IN ('QUEUED','RUNNING')",
            (project_id, row["goal_id"], project_id, row["goal_id"])))
        reviewing = summary["security"]["state"] == "running"
        stalled = bool(row["status"] in ACTIVE and not alive and not phase_busy and not reviewing and not final_test
                       and idle > self.goal_stall_seconds)
        return {
            **summary,
            "approval_id": row["approval_id"], "creator": row["creator"],
            "test_command": _json(row["test_command"], []), "base": _json(row["base"], {}),
            "phases": phases, "current": current, "chatgpt_handoff": chatgpt_handoff, "ledger": [
                {"phase_id": r["phase_id"], "kind": r["kind"], "task_id": r["task_id"],
                 "evidence_sha256": r["evidence_sha256"], "handoff_sha256": r["handoff_sha256"],
                 "created": r["created"], "evidence": r["evidence"], "handoff": r["handoff"]}
                for r in self._ledger(run_id)],
            "verifications": verifications, "final_test": final_test, "events": events, "budget": budget,
            "acceptance": self._acceptance_view(row, ledger, verifications),
            "limits": limits, "supervisor_alive": alive, "stalled": stalled,
            "idle_since": row["updated"],
            "automation": {
                "resident_daemon": False,
                "how": "Short workers are woken by every change; the console and `goal run-recover` "
                       "wake a run whose workers all died.",
            },
            "time_policy": "Counts the time phases are running and the final verification runs. "
                           "Waiting for a person and a pause do not count; a machine that sleeps "
                           "while a run is active does.",
            "revision": revision, "confirm_each_phase": bool(row["confirm_each"]),
            "splits": self._adopted_splits(row, plan),
            "chatgpt_roles": self._chatgpt_roles(row, plan) if row["allow_chatgpt"] and row["status"] in LIVE else [],
            "run_roles": self._remaining_roles(row, plan) if row["status"] in LIVE else [],
            "pm_tool": {key: value for key, value in self.goal_pm_settings(
                project_id, row["goal_id"], row["id"], _json(row["pm_settings"], {})).items()
                if key in ("provider", "model", "effort")},
            "actions": [action for action in self._actions(row, verifications)
                        if action != "resume" or not (
                            (paused_phase and paused_phase["status"] == "CANCELLED")
                            or (revision and revision["problems"]))],
        }

    def _acceptance_view(self, row, ledger, verifications):
        """The criteria of the goal and of each passed phase, and what decided each (see
        GoalVerifyMixin.acceptance_matrix). Phase criteria were decided when the phase passed: by the
        host test, or by the person named in the phase's record."""
        last = verifications[-1] if verifications else None
        exception = (_json(row["detail"], {}) or {}).get("exception")
        if exception and last and last["id"] == exception["verification"]:
            last = {**last, "exception": exception}
        elif last and last["status"] not in ("PASSED", "NEEDS_PERSON"):
            last = None
        accepted_by = None
        if row["status"] == "PASSED" and row["reason"] == "PASSED_WITH_ACCEPTANCE":
            accepted_by = (_json(row["detail"], {}) or {}).get("accepted_by")
        phases = []
        for phase_id, record in ledger.items():
            ev = record["evidence"]
            phases.append({
                "phase_id": phase_id, "task_id": record["task_id"],
                "criteria": [{"id": c["id"], "decided_by": (
                    "host_test" if c["coverage"] == "host_test" else "person")} for c in ev["criteria"]],
                "host_test": ev["test"], "accepted_by": ev.get("passed_by")
                if any(c["coverage"] != "host_test" for c in ev["criteria"]) else None})
        return {"goal": self.acceptance_matrix(last, accepted_by) if last else [], "phases": phases}

    def _actions(self, row, verifications):
        status, reason = row["status"], row["reason"]
        actions = []
        if status == "WAITING_USER" and reason in ("TIME_BUDGET", "MANUAL_CHECK"):
            return ["extend_time", "cancel"] if reason == "TIME_BUDGET" else ["cancel"]
        if status in ACTIVE:
            actions.append("pause")
        if status in ("PAUSED", "WAITING_USER") and reason in GOAL_REASONS and GOAL_REASONS[reason][1]:
            actions.append("resume")
        if status == "WAITING_USER" and reason != "CHATGPT_HANDOFF":
            if reason in ("FINAL_ACCEPTANCE_NEEDED", "VERIFICATION_NEEDS_PERSON", "EXCEPTIONS_RECORDED"):
                actions.append("accept")
            if reason != "SECURITY_REVIEW_READY":       # answered in the security review itself
                actions.append("revise")
        if status in LIVE:
            actions.append("cancel")
            actions.append("switch_tools")
        if status in ACTIVE:
            actions.append("recover")
        # Offered only where it can work: while running, or at a stop the switch does not have to step over.
        if row["allow_chatgpt"] and (status == "RUNNING" or (
                status == "WAITING_USER" and reason in ("CHATGPT_HANDOFF", "PHASE_CHECKPOINT",
                                                        "PHASE_AWAITING_ACCEPTANCE"))):
            actions.append("automate")
        if self._can_continue_rest(row):
            actions.append("continue_rest")
        return actions

    def _phases_with_skipped_parts(self, project_id, goal_id):
        """Stages a person let go on without part of their work."""
        found = set()
        for row in self.store.all(
                "SELECT detail FROM goal_events WHERE project_id=? AND goal_id=? AND kind IN "
                "('phase_step_taken_as_is','goal_issues_deferred')", (project_id, goal_id)):
            detail = _json(row["detail"], {}) or {}
            found.update(item.get("phase_id") for item in [detail, *(detail.get("items") or [])])
        return found - {None}

    def _unrun_newer_stages(self, row):
        """Stages of a plan saved after this goal had passed (an earlier version accepted such a plan): nothing
        in this goal can run them."""
        current = self.store.one(
            "SELECT v.version,v.content FROM goals g JOIN goal_plan_versions v ON v.project_id=g.project_id AND "
            "v.goal_id=g.id AND v.version=g.current_version WHERE g.project_id=? AND g.id=?",
            (row["project_id"], row["goal_id"]))
        if row["status"] != "PASSED" or not current or current["version"] == row["plan_version"]:
            return []
        passed = self._passed_phase_ids(row["project_id"], row["goal_id"])
        return [{"id": p["id"], "title": p.get("title") or p["id"], "scope": p.get("scope") or ""}
                for p in (_json(current["content"], {}) or {}).get("phases", []) if p["id"] not in passed]

    def _can_continue_rest(self, row):
        """A finished run that left stages undone (it stopped part way, or a newer plan added some), and no
        restart prepared yet: they can go on in a new draft without doing the passed stages again."""
        if row["status"] not in ("EXHAUSTED", "FAILED", "CANCELLED") and not self._unrun_newer_stages(row):
            return False
        if self.store.one("SELECT 1 FROM goal_events WHERE project_id=? AND goal_id=? AND kind='goal_restart_prepared'",
                          (row["project_id"], row["goal_id"])):
            return False
        if row["status"] == "PASSED":
            return True
        passed = self._passed_phase_ids(row["project_id"], row["goal_id"])
        version = self.store.one(
            "SELECT content FROM goal_plan_versions WHERE project_id=? AND goal_id=? AND version=?",
            (row["project_id"], row["goal_id"], row["plan_version"]))
        phases = [p["id"] for p in (_json(version["content"], {}) or {}).get("phases", [])] if version else []
        return bool(passed) and any(pid not in passed for pid in phases)

    def _passed_phase_ids(self, project_id, goal_id):
        return {r["phase_id"] for r in self.store.all(
            "SELECT phase_id FROM goal_phase_runs WHERE project_id=? AND goal_id=? AND status='PASSED' "
            "AND COALESCE(kind,'PLAN')='PLAN'", (project_id, goal_id))}

    def prepare_goal_continuation(self, project_id, goal_id, *, remove_dispatch_limit=False):
        """A new draft that holds only the stages that did not pass, for a goal that stopped part way
        (a spent budget, a stop, a failure). Stages that passed are not run again: their files stay in the
        project and the new request says so. It is an ordinary draft: its plan has its own hash, a person
        approves it once, and the previous limits apply afresh."""
        from .goal_plan import validate_plan

        self.project(project_id)
        actor = self._goal_actor()
        with self.store.transaction() as conn:
            source = self._goal(conn, project_id, goal_id)
            run = conn.execute(
                "SELECT * FROM goal_runs WHERE project_id=? AND goal_id=?", (project_id, source["id"])).fetchone()
            newer = bool(run) and run["status"] == "PASSED" and source["current_version"] != run["plan_version"]
            if not run or (run["status"] not in ("EXHAUSTED", "FAILED", "CANCELLED") and not newer):
                raise BridgeError("Only a goal that stopped before it passed can be continued.")
            existing = conn.execute(
                "SELECT detail FROM goal_events WHERE project_id=? AND goal_id=? AND kind='goal_restart_prepared' "
                "ORDER BY seq DESC LIMIT 1", (project_id, source["id"])).fetchone()
            if existing:
                return {"id": _json(existing["detail"], {})["goal_id"], "created_now": False}
            version = conn.execute(
                "SELECT * FROM goal_plan_versions WHERE project_id=? AND goal_id=? AND version=?",
                (project_id, source["id"], source["current_version"] if newer else run["plan_version"])).fetchone()
            if not version:
                raise BridgeError("The goal does not have a plan to continue from.")
            passed = self._passed_phase_ids(project_id, source["id"])
            plan = json.loads(version["content"])
            left = [phase for phase in plan["phases"] if phase["id"] not in passed]
            if not passed or not left:
                raise BridgeError("There is no passed stage to keep and unfinished stage to continue with.")
            for phase in left:
                phase["depends_on"] = [dep for dep in phase["depends_on"] if dep not in passed]
            plan["phases"] = left
            if remove_dispatch_limit and run["reason"] == "DISPATCH_BUDGET":
                plan["budget"]["max_agent_dispatches"] = 0
            if conn.execute("SELECT 1 FROM goal_events WHERE project_id=? AND goal_id=? "
                            "AND kind='goal_time_granted' AND json_extract(detail,'$.unlimited')=1",
                            (project_id, goal_id)).fetchone():
                plan["budget"]["max_wall_clock_minutes"] = 0
            model = validate_plan(plan, known_workflows={phase["workflow"] for phase in left})
            done = ", ".join(sorted(passed))
            requirement = (f"{source['requirement']}\n\n(Continuing {source['id']}: stage(s) {done} already passed and "
                           "their files are in the project folder. Do not redo them; build on them.)")
            new_id = self._next_goal_id(conn, project_id)
            self.pin_repository(conn, project_id, "goal", new_id,
                                self.repository_path(project_id, "goal", source["id"]))
            stamp = now()
            title = source["display_title"] or source["title"]
            conn.execute(
                "INSERT INTO goals(project_id,id,title,requirement,creator,current_version,created,updated,role_settings) "
                "VALUES(?,?,?,?,?,0,?,?,?)",
                (project_id, new_id, title, requirement, actor, stamp, stamp, source["role_settings"]))
            snapshots = {k: v for k, v in json.loads(version["team_snapshots"] or "{}").items()
                         if k in {phase["workflow"] for phase in left}}
            edited = {k: v for k, v in json.loads(version["phase_team_snapshots"] or "{}").items()
                      if k in {phase["id"] for phase in left}}
            self._commit_plan_version(
                conn, project_id, new_id, model, source="manual",
                author={"kind": "manual", "identity": actor}, based_on=0, expect_current=0,
                snapshots=snapshots or None, phase_snapshots=edited)
            from .delivery import inherit_grant

            inherit_grant(conn, project_id, source, new_id, stamp)
            self._event(conn, project_id, new_id, "goal_created", actor,
                        {"title": title, "requirement": requirement,
                         **run_policy.frozen(self.store, project_id, goal_id, conn)})
            self._event(conn, project_id, new_id, "goal_restarted_from", actor,
                        {"goal_id": source["id"], "run_id": run["id"], "plan_version": run["plan_version"],
                         "continued": True, "kept": sorted(passed), "left": [p["id"] for p in left]})
            self._event(conn, project_id, source["id"], "goal_restart_prepared", actor, {"goal_id": new_id})
        return {"id": new_id, "created_now": True, "kept": sorted(passed), "left": [p["id"] for p in left]}
