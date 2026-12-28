"""Phase runs (Stage B): one approved phase of one goal, run to a verified end through the existing
Task engine, with the Delivery PM repairing failed attempts.

What this is: a supervisor. It creates one Task for the phase (a fixed ID, never reused), lets the
existing Task/Workflow engine run it (Agent Studio roles and providers, the project's authorization,
Context, Review Gate and Host Test all unchanged), and acts only at the points where that engine
would otherwise wait for a person: the Task's SA report needs a reviewed plan, or a step failed. It
does not run agents itself and it is not a second engine.

What it will not do, however it is asked or whatever a model answers:

* run a phase that is not in an approved plan version (the run stores the version and hash it was
  started from) or whose dependencies have not passed, or start two phases at once;
* run any command from the plan. The only thing the host runs is the project's own, operator
  configured test command; a plan's `host_test` criterion counts as verified only when it is that
  command, and every other criterion needs a person to accept it;
* change the requirement, the acceptance criteria, the test command, a role, a provider or a
  permission. The repair spec has no field for any of them and the developer is told so;
* mark a phase PASSED unless the Task finished through its own Review Gate *and* the host observed
  the tests pass, no change touched git's or MemoWagon's own folders, and every criterion is accounted for;
* go on when it cannot tell what is safe. Budget exhausted, no progress, an unreachable provider,
  an unsafe leftover host test: it stops, says why, and waits for a person.

Counting units (all derived from durable rows, so a crash cannot make the counters drift):

* **Attempt**: one developer (RD or SD/RD) dispatch of the phase's Task. The first is attempt 1;
  every repair the Delivery PM asked for is the next. A quota fallback re-dispatch of the same role
  is not a new attempt. Limits are optional.
* **Agent dispatch**: one provider run attributable to the goal: every execution of its phase
  Tasks (whatever role, fallbacks included) plus every Delivery PM analysis. No default limit.
* **Wall clock**: the time a phase run was RUNNING (waiting for a person does not count), summed
  over the goal. No default limit.
* **Retry vs new Task**: a retry is a new attempt inside the same Task, started with the existing
  `restart_from_step`. A phase never gets a second Task.

Stage B stops after one phase. It does not start the next one, runs no resident process (each wake
is a short process that takes a lock, acts and exits) and never commits, pushes or releases.
"""

import hashlib
import json
import os
import platform
import re
import sqlite3
import subprocess
import sys
import time
import uuid
from contextlib import nullcontext
from datetime import UTC, datetime

import portalocker

from ..adapters.storage import decode, event, now
from ..infra.config import LONG_TEXT
from ..infra.errors import BridgeError, PermissionDenied
from ..infra.security import canonical, redact, reject_secrets
from . import run_policy
from .context import identifier
from .design_review import can_handoff, implementation_only
from .environment_doctor import EnvironmentDoctorMixin
from .flows import BUILDER_ROLES, GATE_ROLES, SKIPPED_TEST_NOTE, goal_blocker, is_document_flow
from .goal_plan import DEFAULT_BUDGET
from .goal_repair import TEST_RULE, coverage, protected_changes
from .host_test_run import HostTestBusy
from .phase_repair import PhaseRepairMixin, _json

ACTIVE = ("STARTING", "RUNNING")
LIVE = ("STARTING", "RUNNING", "PAUSED", "NEEDS_HUMAN", "AWAITING_ACCEPTANCE")
TERMINAL = ("PASSED", "EXHAUSTED", "CANCELLED")
PM_TIMEOUT_DEFAULT = 300
STALL_SECONDS = 60
UNLIMITED = 10**9      # what "left" reads when a limit is not set
NOTE_MAX = LONG_TEXT

# reason code -> (what a person reads, can a person resume it)
REASONS = {
    "CHATGPT_HANDOFF": ("A role is waiting for a ChatGPT handoff.", False),
    "MANUAL_CRITERIA": ("The tests passed. Some acceptance criteria can only be judged by a person.", False),
    "PAUSED_BY_USER": ("Paused by a person.", True),
    "HOST_TEST_TIMEOUT": ("The test runner reached its deadline. No test failure was confirmed. "
                          "Check the command timeout before resuming.", True),
    "ATTEMPTS_EXHAUSTED": ("Every try was used and the phase still does not pass. Say what to do, or let it try again.",
                           True),
    "DISPATCH_BUDGET": ("The goal's agent-dispatch budget is used up.", False),
    "TOKEN_BUDGET": ("The reported token limit has been reached.", False),
    "MANUAL_CHECK": ("Waiting for the actual manual check results. No AI is running.", False),
    "TIME_BUDGET": ("The goal's time budget is used up.", False),
    "NO_PROGRESS": ("The last repair changed nothing that matters: the same failure came back.", True),
    "PM_NEEDS_HUMAN": ("The Delivery PM could not establish a safe repair and asked for a person.", True),
    "PM_INVALID_OUTPUT": ("The Delivery PM's answer was not a valid repair spec, so nothing was acted on.", True),
    "PM_TIMEOUT": ("The Delivery PM did not answer in time.", True),
    "PM_UNAVAILABLE": ("The Delivery PM's provider is unavailable.", True),
    "PM_QUOTA": ("The Delivery PM's provider reports its quota is exhausted.", True),
    "QUOTA_EXHAUSTED": ("A provider reports its quota is exhausted.", True),
    "PROVIDER_UNAVAILABLE": ("A provider could not be started.", True),
    "PROVIDER_TIMEOUT": ("A provider run timed out.", True),
    "INTERRUPTED": ("A worker was interrupted. Its changes need a look before anything runs again.", True),
    "EXECUTION_ERROR": ("An agent run failed.", True),
    "COMMENT_REVIEW_NEEDED": ("The developer finished, but changed existing files whose comments MemoWagon cannot check. "
                              "A person has to look at them.", True),
    "HOST_TEST_UNSAFE": ("A host test may still be running; it was not run again.", True),
    "HOST_TEST_INTERRUPTED": ("The host test was interrupted, so nothing is verified.", True),
    "ENVIRONMENT_BLOCKED": ("The test environment is blocked; a code change cannot fix it.", True),
    "PROTECTED_PATH": ("A change touched git's or MemoWagon's own files.", True),
    "TASK_NEEDS_DECISION": ("The task is waiting for a decision that is not the runner's to make.", True),
    "PLAN_REVIEW_NEEDED": ("The analyst asked for a decision instead of giving a plan.", True),
    "REVIEW_NOT_PASSED": ("A reviewer asked for changes. The team can fix it: resume.", True),
    "PRE_IMPLEMENTATION_REVIEW": ("Review requested changes before implementation could start.", True),
    "SUPERSEDED_BY_PLAN_REVISION": ("This phase was stopped to revise the plan.", False),
    "TASK_STOPPED": ("The task was stopped outside the runner.", False),
    "EVIDENCE_MISSING": ("The task finished but the host test evidence does not support passing.", True),
}


# What a role is told when a person resumes without writing anything.
ASSUMPTIONS_MESSAGE = (
    "Do not stop for missing information. Settle each open point with the most reasonable assumption, "
    "list every assumption plainly in your report, and finish the work."
)


# How much of what a person already said in a phase is repeated to each later step.
DECISIONS_MAX = 2 * LONG_TEXT
# An unfinished developer continues while the files show progress.
CONTINUE_PREFIX = "CONTINUE (automatic"
# A stage that stopped for a reason that only needs "try again" is resumed by MemoWagon itself, this many times per stage
# (all reasons together), with the person's usual blanket instruction. Reasons that belong to the person stay stops:
# a ChatGPT hand-over, criteria only a person can judge, the budgets, a blocked environment, protected files, a tool
# that is out of usage, a paused run. So does a stage that has used all its tries: the limit is the person's.
AUTO_RESUME_MAX = 2
AUTO_RESUME = {          # stop reason -> the `acknowledge` a person would give, if any
    "EXECUTION_ERROR": None, "PROVIDER_TIMEOUT": None,
    "REVIEW_NOT_PASSED": None,
}
RESUME_MESSAGE = (
    "RESUMED BY MEMOWAGON (automatic {number} of {limit}): the person is not available and leaves every decision to you. "
    "Do not ask and do not stop. Take a different approach from the one that stopped, settle each open point with "
    "the simplest safe choice, state your choices as assumptions in your report, and finish.")

# A developer or analyst that stops to ask the person something is answered by MemoWagon itself: it is told to settle each
# point with its own choice. Twice at most; after that a developer's work goes on to the host test and the review, which
# decide whether it is good. A person is never asked what a first-time user could not answer.
AUTO_DECIDE_MAX = 2
DECIDE_MESSAGE = (
    "DECIDED BY MEMOWAGON (automatic {number} of {limit}): the person is not available to answer and leaves every "
    "decision to you. Do not ask and do not stop. For each open question choose the simplest option that is safe and "
    "works, state each choice plainly in your report as an assumption, and finish all the work of this step in this "
    "turn. If a choice needs something this machine cannot provide, build the safest version that works here and name "
    "the limit in risks.")


# The person's decision, as the later steps read it, when they take unfinished work on to test and review.
TAKEN_AS_IS_MESSAGE = {
    "zh-TW": ("就用開發者目前交付的成果往下做主機測試與審查。還沒做完的部分先延後，不算未完成，也不要因此擋下審查，"
              "請列在 risks；已經寫好的程式有錯仍要指出。"),
    "ch": ("就用开发者目前交付的成果往下做主机测试与审查。还没做完的部分先延后，不算未完成，也不要因此挡下审查，"
           "请列在 risks；已经写好的代码有错仍要指出。"),
    "en": ("Take what the developer has delivered on to the host test and the review. What is not done yet is put off: "
           "it is not unfinished work and not a reason to block the review, name it in risks. Faults in the code that "
           "was written are still findings."),
}


# The same for the analyst's questions: the person goes on without answering them.
UNANSWERED_MESSAGE = {
    "zh-TW": ("分析師問的事我先不回答：照已核准的階段範圍往下做。缺少核准資料的部分保持阻擋，不可自行編造；"
              "不算未完成，也不要因此擋下審查，請列在 risks。"),
    "ch": ("分析师问的事我先不回答：照已核准的阶段范围往下做。缺少核准数据的部分保持阻挡，不可自行编造；"
           "不算未完成，也不要因此挡下审查，请列在 risks。"),
    "en": ("I am not answering the analyst's questions now: carry on with the approved scope of the phase. What lacks "
           "approved information stays blocked and is never made up; it is not unfinished work and not a reason to "
           "block the review, name it in risks."),
}


class BudgetExhausted(PermissionDenied):
    """A dispatch the goal's declared budget does not allow."""

    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def asks_the_person(next_action):
    """Whether a role's next step is a question for the person. Roles are told to number their questions."""
    text = str(next_action or "")
    numbered = r"\s*(?:1\s*[.、)）:：]|\(1\)|（1）|Q1\b)"
    if re.search(r"請(?:您|你)?(?:先)?(?:回覆|回答|決定|選擇|確認是否)", text) and re.search(r"[?？]|[:：]\s*1[.、)]", text):
        return True
    return bool(re.match(numbered, text) or (
        re.search(r"(?m)^" + numbered, text) and re.search(r"[?？]|請.*回覆|please answer", text, re.I)))


def ask_before_deciding():
    """Set `CCC_MCP_ASK_BEFORE_DECIDING=1` to have a step that asks a question wait for the person, as it did before
    MemoWagon began answering such questions itself."""
    return os.environ.get("CCC_MCP_ASK_BEFORE_DECIDING") == "1"


def _clean_note(value):
    if value is None or not str(value).strip():
        return ""
    text = str(value).replace("\r\n", "\n").strip()
    if len(text) > NOTE_MAX:
        raise BridgeError(f"Note must be at most {NOTE_MAX} characters")
    reject_secrets(text)
    return text


def phase_task_id(goal_id, phase_id):
    """The Task a phase runs as. Fixed by the goal and phase, so it cannot collide with TASK-NNNN
    and the same phase can never map to two Tasks."""
    return identifier(f"{goal_id}-{phase_id}")


def phase_requirement(goal, phase, handoff=None, *, reader=False):
    """The Task's requirement text. `handoff` is the context package of the phases that already
    passed (Stage C): reference material, never a change to this phase's scope or criteria."""
    outputs = "\n".join(f"- {item}" for item in phase["outputs"]) or "- (none stated)"
    text = (
        f"Goal {goal['id']}: {goal['title']}\n\nOriginal goal (binding for this phase within its approved scope):\n"
        f"{goal['requirement']}\n\n"
        f"THIS TASK IS PHASE {phase['id']} - {phase['title']} ONLY.\n"
        f"Scope of this phase:\n{phase['scope']}\n\nWhat this phase delivers:\n{outputs}\n\n"
        "Builders and reviewers: check the original requirement as well as phase criteria. Preserve exact "
        "constraints, order and end states. Trace what happens immediately after each action and whether "
        "the next required operation works without extra steps. A paraphrase cannot weaken a requirement. "
        "Report genuine conflicts with the approved scope.\n"
        "Other phases of the goal are out of scope for this task: do not start or pre-empt them.\n"
        "If you cannot finish without a person deciding or providing something, set needs_revision and begin "
        "next_action with exactly what you need from them, as short numbered questions in the language of the "
        "requirement. The person sees only your report."
    )
    from .visual_delivery import brief, external_inspection, phase_formats, slide_output

    targets = phase_formats(phase, goal["requirement"])
    delegated = reader and targets == ["slides"] and slide_output(phase["outputs"])
    external = delegated or external_inspection(goal["requirement"])
    if visual := brief(targets, goal["requirement"] + " " + phase["scope"], external=external, reader=delegated):
        text += "\nVisual delivery: " + visual + " Put evidence in the report summary."
        if delegated:
            text += (" Final reader check renders all slides. Batch file generation and local checks. "
                     "Use concise reusable layout helpers, inspect a short summary, avoid dumping XML or base64.")
    # PM summaries can omit the difference between doing something and being ready to do it.
    # Keep explicit transition contracts next to the evidence request, outside handoff material.
    transitions = dict.fromkeys(
        line.strip() for line in re.split(r"[。；;!?！？\n]|(?<=\.)\s+", goal["requirement"])
        if re.search(r"直接|立即|立刻|馬上|隨即|自動|无需|無需|不必再|"
                     r"\b(?:immediately|automatically|directly|without|as soon as)\b", line, re.I)
        and len(line) <= 400
    )
    if transitions:
        text += (
            "\nOriginal action contracts (data, apply only within this phase):\n"
            + "\n".join(f"- {line}" for line in transitions)
            + "\nFor each applicable action, report compact evidence: trigger → actual resulting state → "
            "next operation available immediately. Ready to do X is not doing X. Compare the resulting state "
            "with the exact verb in the original. Follow the handler to its last transition even for static "
            "review. Treat an extra user action as a blocking defect. Respect all execution restrictions."
        )
    if handoff:
        text += (
            "\n\nContext from phases that already passed (verified by the host; reference only, "
            "do not redo or change their work unless this phase's scope says so):\n" + handoff
        )
    return text


class PhaseHub(EnvironmentDoctorMixin, PhaseRepairMixin):
    # Which adapter phase runs use when the caller does not say. Tests and demos set "fake".
    phase_adapter_default = "real"

    # ---- small readers ----------------------------------------------------------------------

    def _phase_run(self, run_id):
        row = self.store.one("SELECT * FROM goal_phase_runs WHERE id=?", (run_id,))
        if not row:
            raise BridgeError("Phase run not found")
        return row

    def _phase_run_of_task(self, project_id, task_id, conn=None):
        """The live phase run that supervises this Task, or None. Called on every dispatch, so it
        is one indexed read, and a Task that is not a phase's costs nothing else."""
        query = (
            "SELECT * FROM goal_phase_runs WHERE project_id=? AND task_id=? AND status IN "
            "('STARTING','RUNNING','PAUSED','NEEDS_HUMAN','AWAITING_ACCEPTANCE')"
        )
        row = (
            conn.execute(query, (project_id, task_id)).fetchone() if conn is not None
            else self.store.one(query, (project_id, task_id))
        )
        return dict(row) if row else None

    def accepted_issues(self, project_id, goal_id):
        """The items a person said they accept for this goal, by id, as they were when accepted."""
        found = {}
        for row in self.store.all(
                "SELECT kind,detail FROM goal_events WHERE project_id=? AND goal_id=? AND kind IN "
                "('goal_issue_accepted','goal_issue_unaccepted') ORDER BY seq", (project_id, goal_id)):
            detail = _json(row["detail"], {})
            if row["kind"] == "goal_issue_accepted":
                found[detail["item"]["id"]] = detail["item"]
            else:
                found.pop(detail["id"], None)
        return found

    def accepted_claims(self, project_id, task_id):
        """{code: claim} of what is accepted for the goal this Task is a stage of; empty for any other Task."""
        phase = self._phase_run_of_task(project_id, task_id)
        items = self.accepted_issues(project_id, phase["goal_id"]) if phase else {}
        return {code: item["text"] for code, item in items.items()}

    def phase_standing_notes(self, project_id, task_id, gate_step, before_build=False):
        """What every step of a phase Task is told on top of its instruction, or "" for any other Task.

        Without it a role is only handed the person's newest reply, so an earlier decision is forgotten
        and asked again, and a criterion only a person can check (another operating system, real
        hardware) reads as unfinished work that no turn can ever finish."""
        phase = self._phase_run_of_task(project_id, task_id)
        if not phase:
            return ""
        from .security_exceptions import guidance

        parts = []
        if note := guidance(self, project_id, phase["goal_id"]):
            parts.append(note)
        if not gate_step:
            parts.append(
                "Do all the work of your step in this one turn: do not stop after one part and report that more "
                "remains. Report needs_revision only when you cannot continue without the person, and then begin "
                "next_action with exactly what you need from them, as numbered questions.")
        # The person works on one machine. Another platform in the requirement must not hold everything up.
        machine = {"Darwin": "macOS"}.get(platform.system(), platform.system())
        parts.append(
            f"This work is done on a {machine} machine, and that machine is the reference: build and verify for it "
            "first. What can only be run or checked on another operating system or environment is never a reason "
            "for needs_revision, a blocking finding or leaving code unwritten, even when the requirement targets "
            "that system. Write what can be written, say in risks that it is unverified there, and never claim it "
            "works there. Do not retry the same unavailable platform command. Use relevant portable checks once, "
            "state the remaining native check as [env], and separate it from any concrete defect."
)
        if gate_step and self.store.one(
                "SELECT 1 FROM goal_events WHERE project_id=? AND goal_id=? AND kind='phase_step_taken_as_is' "
                "AND json_extract(detail,'$.run_id')=? AND json_extract(detail,'$.by_system')=1",
                (project_id, phase["goal_id"], phase["id"])):
            parts.append("An unfinished step went to verification automatically. Check every original requirement. "
                         "Nobody waived any missing work. Report unimplemented requirements as blocking.")
        if gate_step:
            # Only goal stages: the fixed report format every role is sent stays as released.
            parts.append(
                "When something cannot be fixed or checked by changing files in this project on this machine "
                "(another operating system or machine, a company network or service, an account, a permission, a "
                "tool that cannot be installed), write it as `[severity] [env] <claim> | evidence: ...`, the "
                "severity saying how urgent it is. It never blocks, so do not set needs_revision for it; the person "
                "is shown it. Whatever can be fixed here is not [env]. Two more tags mean nobody has anything to fix: "
                "`[host]` for what MemoWagon itself does after your step (it installs the project's packages and runs "
                "the tests, so never report that you could not install or run them as a problem) and `[note]` for a "
                "remark or a limit of a check that changes nothing in the project.")
        if before_build:
            # A reviewer in front of the developer was sending the work back for the code, the routes and the tests
            # the developer has not written yet, round after round: nothing a designer can answer.
            parts.append(
                "This review comes BEFORE the developer's step. No code, screens or tests of this stage have been "
                "written yet, and you are not shown them for review: the developer builds them in a later step. "
                "Review the analysis and the design only: does it cover every requirement and acceptance "
                "criterion, is it consistent and secure, and can it be built and tested as written? Never block "
                "because routes, screens, tests or other files of this stage do not exist yet. If the design leaves "
                "out something the requirement needs, say what the design must add. If you must flag a missing "
                "implementation artifact alone, prefix its claim with [implementation] after the severity. "
                "Never use this tag for a design omission, security concern or contradiction.")
        if accepted := self.accepted_claims(project_id, task_id):
            parts.append(
                "The person has ACCEPTED the items below for this goal. They are settled: spend no work on them, "
                "do not list them as open risks or as something missing, and never set needs_revision or report a "
                "blocking finding because of them. If you have to mention one, write it as "
                "`[severity] [accepted <code>] <claim>`:\n"
                + "\n".join(f"- {code}: {claim[:300]}" for code, claim in list(accepted.items())[-20:]))
        # What a person reads as cards beside the stage.
        parts.append(
            "Write each item of risks as `[blocker|major|minor] <what is missing or unverified>`, the tag saying how "
            "urgent it is, and add `[env]` right after it when it cannot be fixed or checked from this machine. "
            "Do not list what MemoWagon does after your step (installing packages, running tests) or a plain remark "
            "that changes nothing as a risk of its own; if you must mention it, tag it `[host]` or `[note]`.")
        # The person reading those cards may not be a programmer.
        parts.append(
            "A person who may not be a programmer reads your summary, next_action, risks and findings. Write them in "
            "everyday words and short sentences. Say first what it means for them, then, only if it helps, the "
            "technical name in parentheses. For each risk say what can be done about it, and by whom (the AI, or "
            "the person). In next_action say the one thing that should happen next.")
        theirs = [item["statement"] for item in json.loads(phase["criteria"]) if item["coverage"] == "needs_person"]
        if theirs:
            parts.append(
                "The person checks these acceptance criteria themselves, after this phase and on their own "
                "machines:\n" + "\n".join(f"- {item}" for item in theirs) + "\n"
                "Not having that operating system, environment or evidence here is never a reason for "
                "needs_revision, a blocking finding or leaving code unwritten. Write what can be written and list "
                "what stays unverified in risks.")
        # Once something did not pass, every later step (the reviewers too) knows what a test may become.
        if self.store.one("SELECT 1 FROM goal_phase_repairs WHERE run_id=?", (phase["id"],)):
            parts.append(TEST_RULE)
        # A test changed after it failed may have been made easier. The reviewer looks, here, while it reviews: the
        # person is only shown it when it really was, and nobody runs the tests again for it.
        changed = self._changed_test_files(phase) if gate_step else []
        if changed:
            parts.append(
                "These test files changed after the host test first failed in this stage: "
                + ", ".join(f"{item['path']} ({item['change']})" for item in changed[:30])
                + ". Read those changes. If one makes a test check less than before (an assertion removed or "
                "loosened, a case skipped or deleted, an expected value changed to fit wrong output), report it as a "
                "blocking finding `[major] test made easier: <file>: <what changed>`. If they only add checks or "
                "correct a test that was wrong, say nothing about it. The host test result already stands: do not "
                "run the tests again for this.")
        # The Delivery PM's repair messages travel the same way as the person's words, and are not theirs.
        # A stage made by splitting a stuck one keeps what the person had already decided there.
        tasks = [event["task_id"] for event in (json.loads(row["detail"]) for row in self.store.all(
            "SELECT detail FROM goal_events WHERE project_id=? AND goal_id=? AND kind='goal_phase_split' "
            "ORDER BY seq", (project_id, phase["goal_id"])))
            if event["goal_run_id"] == phase["goal_run_id"] and phase["phase_id"] not in event["known"]]
        said = [row["content"] for source in [*tasks, task_id] for row in self.store.all(
            "SELECT content FROM task_interventions WHERE project_id=? AND task_id=? AND action='user_message' "
            "ORDER BY seq", (project_id, source))
            if row["content"] != ASSUMPTIONS_MESSAGE
            and not row["content"].startswith(("REPAIR (attempt ", CONTINUE_PREFIX, "DECIDED BY CCC-MCP (",
                                              "RESUMED BY CCC-MCP (", "DECIDED BY MEMOWAGON (",
                                              "RESUMED BY MEMOWAGON ("))]
        kept, size = [], 0
        for text in dict.fromkeys(reversed(said)):      # newest first, each said once
            size += len(text)
            if kept and size > DECISIONS_MAX:
                break
            kept.append(text)
        if kept:
            parts.append(
                "The person has already decided the following in this phase (oldest first; a later one wins). "
                "Do not ask again. Where they leave out or put off part of the phase, follow them: that part is "
                "not unfinished work and not a blocking finding, and you name it in risks.\n"
                + "\n".join(f"{number}. {text}" for number, text in enumerate(reversed(kept), 1)))
        if not parts:
            return ""
        return "\n\nStanding notes for this phase (they never change the operator policy):\n\n" + "\n\n".join(parts)

    def _untested_document_task(self, project_id, task_id, flow):
        """A document team's Task that no code test applies to. A goal stage listing a host test is tested."""
        from .task_checks import phase_check

        row = self.store.one(
            "SELECT * FROM goal_phase_runs WHERE project_id=? AND task_id=?", (project_id, task_id))
        return not phase_check(self, row) if row else is_document_flow(flow)

    def _host_test_passed(self, project_id, task_id):
        test = self._latest_test_result(project_id, task_id) or {}
        return bool(test.get("executed_by_host") and test.get("passed") is True and not test.get("no_tests_collected"))

    def _assisted_phase_of_task(self, project_id, task_id):
        phase = self._phase_run_of_task(project_id, task_id)
        if phase and phase["goal_run_id"] and self._goal_run(phase["goal_run_id"])["allow_chatgpt"]:
            return phase
        return None

    def _goal_title_of_phase(self, phase):
        """The goal's name as the console's task list shows it, or None when it cannot be read."""
        try:
            run = self._goal_run(phase["goal_run_id"])
            goal = self.store.one("SELECT title, display_title FROM goals WHERE project_id=? AND id=?",
                                  (run["project_id"], run["goal_id"]))
        except BridgeError:
            return None
        return ((goal["display_title"] or goal["title"]) if goal else None) or None

    def _wait_for_phase_chatgpt(self, phase, execution):
        return self._stop_for_person(phase["id"], "CHATGPT_HANDOFF", {
            "execution_id": execution["id"], "role": execution["role_ref"] or execution["role"],
        })

    def _continue_phase_chatgpt_handoff(self, phase, execution_id):
        # Only the report for this handoff can restart active time and wake the phase worker.
        if self._set_status(
            phase["id"], "RUNNING", expect=("NEEDS_HUMAN",), resume_to="HANDOVER",
            kind="phase_run_resumed", detail={"was": "CHATGPT_HANDOFF", "execution_id": execution_id},
            expect_handoff=execution_id,
        ):
            self.wake_phase_run(phase["id"])

    def _run_lock_path(self, run_id):
        path = self.home / "locks" / f"phaserun-{run_id}.lock"
        path.parent.mkdir(exist_ok=True)
        return path

    def _stepper_alive(self, run_id):
        try:
            with portalocker.Lock(self._run_lock_path(run_id), timeout=0):
                return False
        except portalocker.exceptions.LockException:
            return True

    @staticmethod
    def _clock(value):
        return datetime.fromisoformat(value.replace("Z", "+00:00"))

    # ---- budget -----------------------------------------------------------------------------

    def goal_usage(self, project_id, goal_id, conn=None):
        """What the goal has used so far, over all of its phases. Derived from durable rows, so it
        is right after any crash. Counting policy, in one place:

        * `executions`: every provider run of a Task a phase run of this goal supervises (any role,
          fallbacks, interrupted and failed ones included), counted when the run is created;
        * `analyses`: every Delivery PM failure analysis, counted when it is recorded;
        * `plans`: every Delivery PM planning run asked for after the goal run began (a revised plan);
          planning done before the goal run started is outside the run's budget;
        * `seconds`: time a phase run was STARTING/RUNNING plus time the goal run was verifying.
          Waiting for a person, a pause and a stopped run do not count. A machine that sleeps while
          a run is active does count: it is wall-clock time.
        Provider-reported token counts are separately aggregated in goal_run_usage."""
        def one(query, args):
            row = (conn.execute(query, args).fetchone() if conn is not None
                   else self.store.one(query, args))
            return row["n"]

        def many(query, args):
            return conn.execute(query, args).fetchall() if conn is not None else self.store.all(query, args)

        executions = one(
            "SELECT COUNT(*) AS n FROM agent_executions e JOIN goal_phase_runs r "
            "ON r.project_id=e.project_id AND r.task_id=e.task_id WHERE r.project_id=? AND r.goal_id=?",
            (project_id, goal_id))
        analyses = one(
            "SELECT COUNT(*) AS n FROM goal_phase_repairs WHERE project_id=? AND goal_id=?",
            (project_id, goal_id))
        plans = one(
            "SELECT COUNT(*) AS n FROM goal_plan_runs p JOIN goal_runs g ON g.project_id=p.project_id "
            "AND g.goal_id=p.goal_id WHERE p.project_id=? AND p.goal_id=? AND p.created>=g.created",
            (project_id, goal_id))
        seconds = 0.0
        for table in ("goal_phase_runs", "goal_runs"):
            for row in many(
                f"SELECT active_seconds,active_since FROM {table} WHERE project_id=? AND goal_id=?",
                (project_id, goal_id),
            ):
                seconds += row["active_seconds"] or 0
                if row["active_since"]:
                    seconds += max(
                        0.0, (datetime.now(UTC) - self._clock(row["active_since"])).total_seconds())
        return {"executions": executions, "analyses": analyses, "plans": plans, "seconds": seconds}

    def goal_budget(self, project_id, goal_id, limits, conn=None):
        usage = self.goal_usage(project_id, goal_id, conn)
        used = usage["executions"] + usage["analyses"] + usage["plans"]
        minutes = usage["seconds"] / 60
        runs_max, minutes_max = limits["max_agent_dispatches"], limits["max_wall_clock_minutes"]
        if minutes_max:
            query = ("SELECT MAX(json_extract(detail,'$.until_minutes')) AS cap, "
                     "MAX(json_extract(detail,'$.unlimited')) AS unlimited FROM goal_events "
                     "WHERE project_id=? AND goal_id=? AND kind='goal_time_granted'")
            args = (project_id, goal_id)
            grant = conn.execute(query, args).fetchone() if conn is not None else self.store.one(query, args)
            minutes_max = 0 if grant["unlimited"] else max(minutes_max, grant["cap"] or 0)
        return {
            # A maximum of 0 is "no limit": there is always something left.
            "dispatches": {"used": used, "max": runs_max, "unlimited": runs_max == 0,
                           "left": UNLIMITED if runs_max == 0 else max(0, runs_max - used),
                           "executions": usage["executions"], "analyses": usage["analyses"],
                           "plans": usage["plans"]},
            "minutes": {"used": round(minutes, 1), "max": minutes_max, "unlimited": minutes_max == 0,
                        "left": UNLIMITED if minutes_max == 0 else round(max(0.0, minutes_max - minutes), 1)},
            "tokens": {"available": False, "reason": "See goal_run_usage for reported counts. Some steps have no usage data."},
            "enforced": True,
        }

    def retry_check(self, project_id, goal_id):
        return lambda pending: self.check_token_limit(project_id, goal_id, pending=pending)

    def check_token_limit(self, project_id, goal_id, conn=None, *, pending=0):
        usage = run_policy.token_status(self.store, project_id, goal_id, conn)
        if usage and pending >= usage["left"]:
            raise BudgetExhausted("TOKEN_BUDGET", "The reported token limit has been reached.")

    def reserve_dispatch(self, conn, project_id, goal_id, limits, what):
        """Check the goal's budget and, in the same transaction, let the caller record the dispatch
        it is about to make. Because the transaction is `BEGIN IMMEDIATE`, two runners cannot both
        take the last unit: the second sees the first one's row and is refused."""
        self.check_token_limit(project_id, goal_id, conn)
        budget = self.goal_budget(project_id, goal_id, limits, conn)
        if budget["dispatches"]["left"] < 1:
            raise BudgetExhausted(
                "DISPATCH_BUDGET",
                f"Goal budget exhausted: {budget['dispatches']['used']} of "
                f"{budget['dispatches']['max']} agent dispatches used ({what})")
        if budget["minutes"]["left"] <= 0:
            raise BudgetExhausted(
                "TIME_BUDGET", f"Goal budget exhausted: {budget['minutes']['max']} minutes used")
        return budget

    def phase_budget(self, run):
        """What the goal has used of its declared budget, and what is left (attempts are per phase;
        the rest is for the whole goal, however many phases there are)."""
        limits = json.loads(run["budget"])
        project_id = run["project_id"]
        builders = self.store.one(
            "SELECT COUNT(*) AS n FROM agent_executions WHERE project_id=? AND task_id=? "
            "AND role IN ('RD','SD/RD') AND COALESCE(json_extract(options,'$.report_schema'),"
            "'agent_report')='agent_report' AND COALESCE(json_extract(options,'$.read_only'),0)=0 "
            "AND json_extract(options,'$.fallback_from') IS NULL "
            # A ChatGPT step handed to a local tool before anyone took it never was an attempt.
            "AND NOT (status='CANCELLED' AND COALESCE(error,'') LIKE 'Switched to %') "
            # Neither was one whose process died before it reported anything.
            "AND NOT (status='FAILED' AND COALESCE(error,'') LIKE 'Interrupted worker:%')",
            (project_id, run["task_id"]),
        )["n"]
        # The limit bounds what happens unattended. A person who answers or resumes a phase that has
        # used it up is given more (see _grant_attempts); each grant is its own entry in the history.
        allowed = limits["max_attempts_per_phase"] + self.store.one(
            "SELECT COALESCE(SUM(json_extract(detail,'$.extra')),0) AS n FROM goal_events WHERE project_id=? "
            "AND goal_id=? AND kind='phase_attempts_granted' AND json_extract(detail,'$.run_id')=?",
            (project_id, run["goal_id"], run["id"]))["n"]
        # A developer sent on to finish its own work is still on the same try, not a new one.
        # Charge each continuation according to its original execution, never today's permission.
        discount = self.store.one(
            "SELECT COUNT(*) AS n FROM goal_events g LEFT JOIN agent_executions e "
            "ON e.id=json_extract(g.detail,'$.execution_id') WHERE g.project_id=? AND g.goal_id=? "
            "AND g.kind IN ('phase_step_continued','phase_step_given_more_time','phase_step_decided') "
            "AND json_extract(g.detail,'$.run_id')=? AND json_extract(e.result,'$.delivery') IS NULL",
            (project_id, run["goal_id"], run["id"]))["n"]
        if not limits["max_attempts_per_phase"]:
            allowed = 0
        builders = max(0, builders - discount)
        return {
            "attempts": {"used": builders, "max": allowed,
                         "left": max(0, allowed - builders) if allowed else UNLIMITED},
            **self.goal_budget(project_id, run["goal_id"], limits),
        }

    def _grant_attempts(self, run, why, by_person=True):
        """A person is putting a phase that has used all its tries back to work: give it a fresh set.
        Only a person can renew the entire set. A first review may earn one follow-up before a stop. An assistant asking
        for a resume (the ChatGPT tool) is refused rather than given more."""
        budget = self.phase_budget(run)["attempts"]
        if budget["left"] > 0:
            return False
        if not by_person:
            raise PermissionDenied(
                "This stage has used all its tries. Only the person can give it more, from the console: "
                "tell them to open the goal and answer the card at the top.")
        per_phase = json.loads(run["budget"])["max_attempts_per_phase"]
        actor = self._goal_actor()
        with self.store.transaction() as conn:
            self._event(conn, run["project_id"], run["goal_id"], "phase_attempts_granted", actor,
                        {"run_id": run["id"], "phase_id": run["phase_id"], "why": why,
                         "extra": budget["used"] + per_phase - budget["max"]})
        return True

    def _unheeded_refusal(self, run):
        """The newest refused dispatch that no later grant of tries answered."""
        return self.store.one(
            "SELECT detail FROM goal_events e WHERE project_id=? AND goal_id=? "
            "AND kind='phase_dispatch_refused' AND json_extract(detail,'$.run_id')=? "
            "AND NOT EXISTS (SELECT 1 FROM goal_events g WHERE g.project_id=e.project_id AND g.goal_id=e.goal_id "
            "AND (g.kind='phase_attempts_granted' OR (g.kind='goal_time_granted' AND "
            "json_extract(e.detail,'$.code')='TIME_BUDGET')) AND json_extract(g.detail,'$.run_id')=? AND g.seq>e.seq) "
            "ORDER BY seq DESC LIMIT 1", (run["project_id"], run["goal_id"], run["id"], run["id"]))

    def _phase_dispatch_gate(self, project_id, task_id, role, report_schema, read_only, fallback_from):
        """Called by dispatch_agent for every dispatch. Refuses one the goal's budget does not
        allow, whoever asks (the engine's own chain, a repair, a person), so the limit holds in
        code and not in a prompt."""
        run = self._phase_run_of_task(project_id, task_id)
        if not run:
            return
        if run["reason"] == "MANUAL_CHECK":
            raise PermissionDenied("This stage only accepts results from a person.")
        budget = self.phase_budget(run)
        builder = (
            role in BUILDER_ROLES and report_schema == "agent_report" and not read_only
            and not fallback_from
        )
        refusal = None
        try:
            self.check_token_limit(project_id, run["goal_id"])
        except BudgetExhausted as exc:
            refusal = exc
        if budget["dispatches"]["left"] < 1:
            refusal = BudgetExhausted(
                "DISPATCH_BUDGET",
                f"Goal budget exhausted: {budget['dispatches']['used']} of "
                f"{budget['dispatches']['max']} agent dispatches used",
            )
        elif budget["minutes"]["left"] <= 0:
            refusal = BudgetExhausted(
                "TIME_BUDGET", f"Goal budget exhausted: {budget['minutes']['max']} minutes used")
        elif builder and budget["attempts"]["left"] < 1:
            refusal = BudgetExhausted(
                "ATTEMPTS_EXHAUSTED",
                f"Phase budget exhausted: {budget['attempts']['used']} of "
                f"{budget['attempts']['max']} attempts used",
            )
        if refusal:
            # The refusal can happen inside a worker whose caller swallows it. Leave a durable record
            # so the run's next look ends it as EXHAUSTED instead of waiting for a dispatch that will
            # never come.
            with self.store.transaction() as conn:
                self._event(conn, run["project_id"], run["goal_id"], "phase_dispatch_refused",
                            "system", {"run_id": run["id"], "code": refusal.code,
                                       "role": role, "message": str(refusal)})
            raise refusal

    # ---- state changes ----------------------------------------------------------------------

    def _set_status(
        self, run_id, new, *, expect=None, reason=None, detail=None, resume_to=None,
        kind=None, actor="system", extra=None, expect_handoff=None, transaction=None,
    ):
        """Move a run to `new` if it is still in one of the `expect` statuses; the one place a
        status changes. Wall-clock time is accounted for here: it runs while the run is STARTING
        or RUNNING and stops the moment it is not. Returns True when it moved."""
        stamp = now()
        with (nullcontext(transaction) if transaction is not None else self.store.transaction()) as conn:
            row = conn.execute("SELECT * FROM goal_phase_runs WHERE id=?", (run_id,)).fetchone()
            if not row:
                raise BridgeError("Phase run not found")
            if row["status"] == new or (expect and row["status"] not in expect):
                return False
            if row["status"] in TERMINAL:
                return False
            if expect_handoff and (row["reason"] != "CHATGPT_HANDOFF" or
                                   json.loads(row["detail"])["execution_id"] != expect_handoff):
                return False
            seconds, since = row["active_seconds"] or 0.0, row["active_since"]
            if row["status"] in ACTIVE and since:
                seconds += max(0.0, (datetime.now(UTC) - self._clock(since)).total_seconds())
                since = None
            if new in ACTIVE:
                since = since or stamp
            else:
                since = None
            conn.execute(
                "UPDATE goal_phase_runs SET status=?,reason=?,detail=?,resume_to=?,active_seconds=?,"
                "active_since=?,updated=?,finished=? WHERE id=?",
                (new, reason, canonical(detail) if detail is not None else None, resume_to, seconds,
                 since, stamp, stamp if new in TERMINAL else None, run_id),
            )
            self._event(
                conn, row["project_id"], row["goal_id"], kind or f"phase_run_{new.lower()}", actor,
                {"run_id": run_id, "phase_id": row["phase_id"], "from": row["status"], "to": new,
                 "reason": reason, "detail": detail, **(extra or {})},
            )
            owner = row["goal_run_id"]
        # A goal run supervises this phase: tell it that something changed (after the commit, so
        # what it reads is what was just written). Never raises.
        if transaction is None and owner and (new not in ACTIVE or row["status"] in ("PAUSED", "NEEDS_HUMAN", "AWAITING_ACCEPTANCE")):
            self._notify_goal_run(owner)
        return True

    def _stop_for_person(self, run_id, reason, detail=None, resume_to="RUNNING", status="NEEDS_HUMAN"):
        """The safe default: whenever the runner cannot tell what is safe, it stops here."""
        return self._set_status(
            run_id, status, expect=ACTIVE, reason=reason,
            detail={"message": REASONS[reason][0], **(detail or {})}, resume_to=resume_to,
            kind="phase_run_needs_human" if status == "NEEDS_HUMAN" else None,
        )

    def _exhaust(self, run_id, reason, detail=None):
        """A timed-out goal keeps the current attempt. Other exhausted budgets stop the task."""
        run = self._phase_run(run_id)
        if reason == "TIME_BUDGET" and run["goal_run_id"]:
            return self._set_status(run_id, "NEEDS_HUMAN", expect=ACTIVE, reason=reason,
                                    detail=detail, resume_to="HANDOVER", kind="phase_run_needs_human")
        moved = self._set_status(
            run_id, "EXHAUSTED", expect=ACTIVE + ("PAUSED", "NEEDS_HUMAN"), reason=reason,
            detail={"message": REASONS[reason][0], **(detail or {})}, kind="phase_run_exhausted",
        )
        if moved:
            self._close_open_attempt(run, "FAILED", f"stopped: {reason}")
            try:
                self.cancel_task(run["project_id"], run["task_id"], f"Phase budget: {reason}")
            except BridgeError:
                pass
        return moved

    # ---- starting a phase ---------------------------------------------------------------------

    def _approved_phase(self, project_id, goal_id, phase_id, synthetic=None):
        """The phase as approved: (goal row, plan version row, phase dict, plan dict, approval row).
        Raises unless the goal's current plan version is the approved one. `synthetic` is an
        integration fix the goal run composed (never a phase of the plan)."""
        with self.store.connect() as conn:
            conn.execute("BEGIN")
            goal = self._goal(conn, project_id, goal_id)
            if goal["cancelled"]:
                raise BridgeError("The goal was cancelled")
            if not goal["current_version"]:
                raise BridgeError("This goal has no plan")
            if conn.execute(
                "SELECT 1 FROM goal_plan_runs WHERE project_id=? AND goal_id=? AND status IN "
                "('QUEUED','RUNNING')", (project_id, goal["id"]),
            ).fetchone():
                raise BridgeError("The Delivery PM is still planning this goal")
            version = conn.execute(
                "SELECT * FROM goal_plan_versions WHERE project_id=? AND goal_id=? AND version=?",
                (project_id, goal["id"], goal["current_version"]),
            ).fetchone()
            approval = conn.execute(
                "SELECT * FROM goal_approvals WHERE project_id=? AND goal_id=? AND plan_version=?",
                (project_id, goal["id"], goal["current_version"]),
            ).fetchone()
        if not approval or approval["plan_sha256"] != version["sha256"]:
            raise PermissionDenied(
                "The current plan version is not approved. A person must approve exactly this "
                "version before any phase can run"
            )
        plan = json.loads(version["content"])
        settings = json.loads(goal["role_settings"] or "{}")
        if settings.get("delivery_override"):
            from .delivery import pending_teams

            version = {**dict(version), "phase_team_snapshots": canonical(
                pending_teams(version, plan["phases"], settings))}
        if synthetic is not None:
            return dict(goal), dict(version), synthetic, plan, dict(approval)
        phase = next((item for item in plan["phases"] if item["id"] == phase_id), None)
        if phase is None:
            raise BridgeError(f"The approved plan has no phase {phase_id!r}")
        return dict(goal), dict(version), phase, plan, dict(approval)

    def _bound_phase(self, run):
        """The phase exactly as it was approved when the run started: (goal, version row, phase,
        plan). Read from the plan version the run is bound to, and its hash is checked again, so a
        run never acts on anything but what a person approved."""
        with self.store.connect() as conn:
            goal = self._goal(conn, run["project_id"], run["goal_id"])
            version = conn.execute(
                "SELECT * FROM goal_plan_versions WHERE project_id=? AND goal_id=? AND version=?",
                (run["project_id"], run["goal_id"], run["plan_version"]),
            ).fetchone()
        if not version or version["sha256"] != run["plan_sha256"]:
            raise BridgeError("The plan this run was started from is no longer intact")
        plan = json.loads(version["content"])
        if run["synthetic"]:
            return dict(goal), dict(version), json.loads(run["synthetic"]), plan
        phase = next(item for item in plan["phases"] if item["id"] == run["phase_id"])
        return dict(goal), dict(version), phase, plan

    def _with_goal_role_overrides(self, project_id, flow, overrides):
        if not overrides:
            return flow
        steps = []
        for step in flow["steps"]:
            override = overrides.get(step.get("role_ref") or step["role"])
            if override:
                _, runtime = self.goal_step_runtime(project_id, step)
                step = {**step, "runtime_override": self.goal_tool_runtime(runtime, override)}
            steps.append(step)
        return {**flow, "steps": steps}

    def phase_workflow_checked(self, project_id, phase, version=None):
        """The workflow a phase will run on, or a BridgeError saying why it cannot run a goal phase.
        Shared by the real start and by the console's pre-flight, so both say the same thing."""
        flow_id = phase["workflow"]
        flow = self.goal_plan_workflow(version or {}, flow_id, phase.get("workflow_phase_id", phase["id"]))
        if flow is None:
            catalog = {entry["id"]: entry for entry in self.workflow_catalog(project_id)["workflows"]}
            flow = catalog.get(flow_id)
            if flow is None:
                raise BridgeError(f"Workflow {flow_id} no longer exists; revise the goal plan")
        blocker = goal_blocker(flow)
        if blocker:
            raise BridgeError(blocker)
        if flow.get("legacy"):
            raise BridgeError(
                "Phase runs need a step workflow (for example Standard). This project runs the "
                "Classic workflow, which cannot hand a failed step back to the Delivery PM"
            )
        for step in flow["steps"]:
            if step.get("snapshot_id"):
                self.require_role_snapshot_trusted(project_id, step["snapshot_id"])
        return flow

    def check_phase_runnable(
        self, project_id, goal, phase, adapter, requirement=None, *, version=None, role_overrides=None,
        allow_chatgpt=False,
    ):
        """Everything that must be true for a phase to run, without creating anything: the project is
        authorized, a test command is configured, the workflow is a step workflow with a developer
        step, and browser roles require an assisted goal run. Returns (access, test_command, flow id,
        workflow choice, workflow catalog entry). Shared by a phase start and by a goal run's
        pre-flight, so the goal run refuses at the start, not half way through."""
        access = self.get_project_access(project_id)
        if access["mode"] != "read-write":
            raise PermissionDenied(
                "The project is not authorized for writes. Approving a goal does not authorize "
                f"work on the project; run `memowagon project authorize {project_id}` locally first"
            )
        settings = self.work_settings(project_id, goal_id=goal["id"])
        test_command = settings.get("test_command")
        requirement = requirement or phase_requirement(goal, phase)
        flow_id = phase["workflow"]
        choice = (flow_id, "goal_plan", "Selected in the goal plan")
        flow = self.phase_workflow_checked(project_id, phase, version)
        from .task_checks import select_check

        test_command = select_check(phase["acceptance"], test_command)
        if adapter == "real":
            if not allow_chatgpt:
                self._require_unattended(
                    project_id, self._with_goal_role_overrides(project_id, flow, role_overrides)
                )
            if not self.goal_has_git_baseline(project_id, goal["id"]):
                raise BridgeError("Create an initial Git commit in the project folder before starting a goal.")
        return access, test_command, flow_id, choice, flow

    def start_phase_run(
        self, project_id, goal_id, phase_id, *, adapter=None, fake_scenario="success",
        pm_provider=None, pm_scenario="success", pm_timeout=PM_TIMEOUT_DEFAULT,
        goal_run_id=None, handoff=None, synthetic=None, budget_override=None,
    ):
        """Start one phase of an approved plan, on purpose. Returns the run; starting the same
        phase again returns the same run and creates nothing. A goal run (Stage C) starts phases
        through here too, passing `goal_run_id`, the context package of the phases before it, and
        the goal's frozen budget; a person cannot start a phase by hand while a goal run is live."""
        self.project(project_id)
        goal_id, phase_id = identifier(goal_id), identifier(phase_id)
        adapter = adapter or self.phase_adapter_default
        if adapter not in {"real", "fake"}:
            raise BridgeError("Unsupported adapter")
        if not isinstance(pm_timeout, int) or isinstance(pm_timeout, bool) or not 5 <= pm_timeout <= 900:
            raise BridgeError("pm_timeout must be 5 to 900 seconds")
        existing = self.store.one(
            "SELECT * FROM goal_phase_runs WHERE project_id=? AND goal_id=? AND phase_id=?",
            (project_id, goal_id, phase_id),
        )
        if existing:
            if existing["status"] == "STARTING":
                self._finish_start(existing["id"])
            return {**self.get_phase_run(project_id, existing["id"]), "already_started": True}
        if goal_run_id is None:
            controlled = self.store.one(
                "SELECT id,status FROM goal_runs WHERE project_id=? AND goal_id=? AND status IN "
                "('RUNNING','WAITING_USER','PAUSED','VERIFYING')", (project_id, goal_id))
            if controlled:
                raise BridgeError(
                    f"Goal run {controlled['id']} is {controlled['status'].lower().replace('_', ' ')} "
                    "and starts this goal's phases itself; a phase cannot be started by hand")

        goal, version, phase, plan, approval = self._approved_phase(
            project_id, goal_id, phase_id, synthetic)
        saved = json.loads(goal["role_settings"] or "{}")
        owner = self._goal_run(goal_run_id) if goal_run_id else None
        if owner and (owner["project_id"], owner["goal_id"]) != (project_id, goal_id):
            raise BridgeError("The phase does not belong to this goal run")
        overrides = (
            json.loads(owner["role_overrides"] or "{}") if owner else saved.get("roles", {})
        )
        requirement = phase_requirement(goal, phase, handoff, reader=bool(owner))
        access, test_command, flow_id, choice, _ = self.check_phase_runnable(
            project_id, goal, phase, adapter, requirement, version=version, role_overrides=overrides,
            allow_chatgpt=bool(owner and owner["allow_chatgpt"]))
        if synthetic is None:
            for dependency in phase["depends_on"]:
                done = self.store.one(
                    "SELECT status FROM goal_phase_runs WHERE project_id=? AND goal_id=? AND phase_id=?",
                    (project_id, goal_id, dependency),
                )
                if not done or done["status"] != "PASSED":
                    raise BridgeError(f"Phase {phase_id} depends on {dependency}, which has not passed")
        busy = self.store.one(
            "SELECT goal_id,phase_id FROM goal_phase_runs WHERE project_id=? AND status IN "
            "('STARTING','RUNNING','PAUSED','NEEDS_HUMAN','AWAITING_ACCEPTANCE')", (project_id,),
        )
        if busy:
            raise BridgeError(
                f"Phase {busy['phase_id']} of {busy['goal_id']} is still open; finish or cancel it first"
            )
        if owner:
            pm = json.loads(owner["pm_settings"])
        else:
            pm = self._planning_settings(project_id, pm_provider, adapter, override=saved.get("planner"), allow_chatgpt=True)
        if adapter == "fake":
            pm = {**pm, "scenario": pm_scenario}
        if budget_override is not None:
            budget = dict(budget_override)
        else:
            budget = {**DEFAULT_BUDGET, **{
                key: plan.get("budget", {}).get(key, DEFAULT_BUDGET[key]) for key in DEFAULT_BUDGET}}
        criteria = [
            {"id": item["id"], "statement": item["statement"], "kind": item["verify"]["kind"],
             "command": item["verify"].get("command"),
             "description": item["verify"].get("description"),
             "coverage": coverage(item, test_command)}
            for item in phase["acceptance"]
        ]
        acceptance = [item["statement"] for item in criteria]
        reject_secrets([requirement, acceptance])
        task_id = phase_task_id(goal["id"], phase_id)
        run_id = "PRUN-" + uuid.uuid4().hex[:16]
        actor = self._goal_actor()
        stamp = now()
        try:
            self._record_run(
                project_id, goal, phase, phase_id, version, approval, task_id, flow_id, requirement,
                acceptance, adapter, fake_scenario, pm, pm_timeout, budget, criteria, test_command,
                actor, stamp, run_id, access, choice, goal_run_id, handoff, synthetic, overrides)
        except sqlite3.IntegrityError:
            # Another caller recorded this phase a moment ago: there is one run, and it is theirs.
            winner = self.store.one(
                "SELECT id FROM goal_phase_runs WHERE project_id=? AND goal_id=? AND phase_id=?",
                (project_id, goal["id"], phase_id))
            if not winner:
                raise
            return {**self.get_phase_run(project_id, winner["id"]), "already_started": True}
        self._finish_start(run_id, requirement=requirement, acceptance=acceptance)
        return {**self.get_phase_run(project_id, run_id), "already_started": False}

    def _record_run(
        self, project_id, goal, phase, phase_id, version, approval, task_id, flow_id, requirement,
        acceptance, adapter, fake_scenario, pm, pm_timeout, budget, criteria, test_command, actor,
        stamp, run_id, access, choice, goal_run_id, handoff, synthetic, overrides,
    ):
        with self.store.transaction() as conn:
            # The goal's plan cannot move under a run, and the approval is checked again here, in
            # the transaction that records the run, so a plan edited a moment ago cannot slip by.
            current = conn.execute(
                "SELECT current_version,role_settings FROM goals WHERE project_id=? AND id=?",
                (project_id, goal["id"]),
            ).fetchone()
            if current["current_version"] != version["version"]:
                raise BridgeError("The plan changed while the phase was being started; try again")
            if not goal_run_id and current["role_settings"] != goal["role_settings"]:
                raise BridgeError("The plan or goal role settings changed. Review them and try again.")
            if conn.execute(
                "SELECT 1 FROM tasks WHERE project_id=? AND id=?", (project_id, task_id)
            ).fetchone():
                raise BridgeError(f"Task {task_id} already exists and is not this phase's run")
            if goal_run_id:
                owner = conn.execute(
                    "SELECT status FROM goal_runs WHERE id=?", (goal_run_id,)).fetchone()
                if not owner or owner["status"] not in ("RUNNING", "VERIFYING"):
                    raise BridgeError("The goal run is not running, so it starts no phase")
            snapshot = None
            if overrides or json.loads(goal["role_settings"] or "{}").get("delivery_override"):
                flow = self.goal_plan_workflow(version, flow_id, phase.get("workflow_phase_id", phase_id))
                if flow is None:
                    flow = self.freeze_workflow(conn, project_id, choice)
                snapshot = canonical(self._with_goal_role_overrides(project_id, flow, overrides))
            conn.execute(
                "INSERT INTO goal_phase_runs(id,project_id,goal_id,phase_id,plan_version,plan_sha256,"
                "approval_id,task_id,workflow_id,requirement_sha256,adapter,fake_scenario,pm_settings,"
                "pm_timeout,budget,criteria,test_command,status,creator,created,updated,kind,"
                "synthetic,handoff,goal_run_id,team_snapshot) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'STARTING',?,?,?,?,?,?,?,?)",
                (run_id, project_id, goal["id"], phase_id, version["version"], version["sha256"],
                 approval["id"], task_id, flow_id,
                 hashlib.sha256(canonical([requirement, acceptance]).encode()).hexdigest(),
                 adapter, fake_scenario if adapter == "fake" else None, canonical(pm), pm_timeout,
                 canonical(budget), canonical(criteria), canonical(list(test_command or [])), actor,
                 stamp, stamp, "INTEGRATION" if synthetic else "PLAN",
                 canonical(synthetic) if synthetic else None, handoff, goal_run_id, snapshot),
            )
            self._event(
                conn, project_id, goal["id"], "phase_run_started", actor,
                {"run_id": run_id, "phase_id": phase_id, "task_id": task_id,
                 "plan_version": version["version"], "plan_sha256": version["sha256"],
                 "approval_id": approval["id"], "workflow": flow_id, "budget": budget,
                 "project_authorization": access["authorization_id"],
                 "goal_run_id": goal_run_id, "kind": "INTEGRATION" if synthetic else "PLAN",
                 "handoff_sha256": hashlib.sha256(handoff.encode()).hexdigest() if handoff else None,
                 "coverage": {item["id"]: item["coverage"] for item in criteria}},
            )

    def _require_unattended(self, project_id, flow):
        """A role played by ChatGPT in a browser cannot run without a person, so a flow that
        contains one cannot be run by this."""
        for step in flow["steps"]:
            runtime = step.get("runtime_override") or self.goal_step_runtime(project_id, step)[1]
            provider = runtime["provider"]
            if provider == "chatgpt":
                raise BridgeError(
                    f"Role {step['role']} in the {flow['name']} workflow is played by ChatGPT in a "
                    "browser, which cannot run unattended. Choose Codex or Claude Code for it in "
                    "this goal's role settings"
                )

    def _finish_start(self, run_id, requirement=None, acceptance=None):
        """The steps after the run is recorded, each safe to repeat: create the Task if it is
        not there, dispatch its first step if nothing has run, open attempt 1, go RUNNING."""
        run = self._phase_run(run_id)
        if run["status"] != "STARTING":
            return
        project_id, task_id = run["project_id"], run["task_id"]
        if not self.store.one("SELECT 1 FROM tasks WHERE project_id=? AND id=?", (project_id, task_id)):
            goal, version, phase, _ = self._bound_phase(run)
            frozen = (
                json.loads(run["team_snapshot"]) if run["team_snapshot"]
                else self.goal_plan_workflow(version, run["workflow_id"], phase.get("workflow_phase_id", phase["id"]))
            )
            if phase.get("from_builder"):
                # A fix chosen at the end (the security review's): the developer and the steps after it, with
                # no analysis or design again.
                if frozen is None:
                    with self.store.transaction() as conn:
                        frozen = self.freeze_workflow(conn, project_id, (run["workflow_id"], "goal_plan", "fix"))
                steps = frozen["steps"]
                first = next((i for i, step in enumerate(steps) if step["role"] in BUILDER_ROLES), 0)
                frozen = {**frozen, "steps": steps[first:]}
            if requirement is None:
                requirement = phase_requirement(goal, phase, run["handoff"], reader=bool(run["goal_run_id"]))
                acceptance = [item["statement"] for item in json.loads(run["criteria"])]
            try:
                created = self.create_task(
                    project_id, requirement, acceptance, task_id=task_id,
                    workflow=run["workflow_id"], frozen_workflow=frozen, phase_workflow=True, goal_id=run["goal_id"],
                )
            except BridgeError as exc:
                if "already exists" not in str(exc):
                    raise
                created = self.task(project_id, task_id)       # another caller created it first
            if hashlib.sha256(canonical([created["requirement"], acceptance]).encode()).hexdigest() != (
                run["requirement_sha256"]
            ):
                self._stop_for_person(run_id, "EVIDENCE_MISSING", {"why": "task requirement differs"})
                return
        task = self.task(project_id, task_id)
        started = self.store.one(
            "SELECT COUNT(*) AS n FROM agent_executions WHERE project_id=? AND task_id=?",
            (project_id, task_id),
        )["n"]
        if task["state"] == "CREATED" and not started:
            from .manual_acceptance import instructions, manual_only

            if all(item["kind"] == "manual" for item in json.loads(run["criteria"])):
                spec = self._bound_phase(run)[2]
                if manual_only(spec):
                    self._set_status(run_id, "AWAITING_ACCEPTANCE", expect=("STARTING",), reason="MANUAL_CHECK",
                                     detail={"manual": instructions(spec)}, kind="phase_manual_check")
                    return
            self._open_attempt(run, "INITIAL", None)
            self._set_status(run_id, "RUNNING", expect=("STARTING",), kind="phase_run_running")
            try:
                self._flow_start(project_id, task, run["adapter"], run["fake_scenario"] or "success")
            except BudgetExhausted as exc:
                self._exhaust(run_id, exc.code, {"error": str(exc)})
            except (BridgeError, PermissionDenied) as exc:
                self._stop_for_person(run_id, "PROVIDER_UNAVAILABLE", {"error": str(exc)[:500]})
            return
        self._open_attempt(run, "INITIAL", None)
        self._set_status(run_id, "RUNNING", expect=("STARTING",), kind="phase_run_running")

    # ---- attempts ------------------------------------------------------------------------------

    def _open_attempt(self, run, kind, repair_id):
        """Record that attempt `n` begins. Safe to repeat: a number is recorded once."""
        with self.store.transaction() as conn:
            number = conn.execute(
                "SELECT COALESCE(MAX(number),0) FROM goal_phase_attempts WHERE run_id=?", (run["id"],)
            ).fetchone()[0]
            if kind == "INITIAL" and number:
                return number
            if number and conn.execute(
                "SELECT 1 FROM goal_phase_attempts WHERE run_id=? AND number=? AND repair_id IS ? "
                "AND status='RUNNING'", (run["id"], number, repair_id),
            ).fetchone() and repair_id is not None:
                return number
            number += 1
            conn.execute(
                "INSERT INTO goal_phase_attempts(id,run_id,project_id,goal_id,phase_id,number,kind,"
                "repair_id,status,started) VALUES(?,?,?,?,?,?,?,?,'RUNNING',?)",
                ("PATT-" + uuid.uuid4().hex[:16], run["id"], run["project_id"], run["goal_id"],
                 run["phase_id"], number, kind, repair_id, now()),
            )
            self._event(
                conn, run["project_id"], run["goal_id"], "phase_attempt_started", "system",
                {"run_id": run["id"], "phase_id": run["phase_id"], "attempt": number, "kind": kind,
                 "repair_id": repair_id},
            )
        return number

    def _carry_on_after_review(self, run, outcome):
        """The last attempt was closed only because a person had to look at files, and they did. A closed
        attempt is history and cannot be rewritten, so the work carries on in a new one, which ends as the
        tests and review decide. No developer runs for it, so it costs none of the tries."""
        row = self.store.one(
            "SELECT number,status,outcome FROM goal_phase_attempts WHERE run_id=? ORDER BY number DESC LIMIT 1",
            (run["id"],))
        if row and row["status"] != "RUNNING" and row["outcome"] == outcome:
            self._open_attempt(run, "REPAIR", None)

    def _close_open_attempt(self, run, status, outcome, evidence=None):
        with self.store.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM goal_phase_attempts WHERE run_id=? AND status='RUNNING' "
                "ORDER BY number DESC LIMIT 1", (run["id"],),
            ).fetchone()
            if not row:
                return None
            conn.execute(
                "UPDATE goal_phase_attempts SET status=?,outcome=?,evidence=?,finished=? WHERE id=?",
                (status, outcome, canonical(evidence) if evidence is not None else None, now(),
                 row["id"]),
            )
            self._event(
                conn, run["project_id"], run["goal_id"], "phase_attempt_finished", "system",
                {"run_id": run["id"], "phase_id": run["phase_id"], "attempt": row["number"],
                 "status": status, "outcome": outcome,
                 "signature": (evidence or {}).get("signature")},
            )
            return row["number"]

    # ---- control: pause, resume, cancel, accept ---------------------------------------------------

    def pause_phase_run(self, project_id, run_id, reason=""):
        """Stop new work from starting. A step already running finishes; nothing after it begins
        until a person resumes."""
        run = self._phase_run(run_id)
        if run["project_id"] != project_id:
            raise BridgeError("Phase run not found")
        note = _clean_note(reason)
        if run["status"] not in ("STARTING", "RUNNING"):
            raise BridgeError(f"A run that is {run['status']} cannot be paused")
        actor = self._goal_actor()
        if self._set_status(
            run_id, "PAUSED", expect=ACTIVE, reason="PAUSED_BY_USER", resume_to="RUNNING",
            detail={"message": REASONS["PAUSED_BY_USER"][0], "note": note}, actor=actor,
            kind="phase_run_paused",
        ):
            try:
                self.pause_task(project_id, run["task_id"])
            except PermissionDenied:
                pass
        return self.get_phase_run(project_id, run_id)

    def resume_phase_run(
        self, project_id, run_id, note="", acknowledge=None, operator_confirmed=False, spawn=True,
        by_person=True,
    ):
        """Resume a paused run, or one that stopped for a person. What was stopped for is dealt
        with first (an unsafe host test stays refused unless the operator confirms), nothing that
        already ran is run again, and no budget is added: whatever is left is all there is."""
        run = self._phase_run(run_id)
        if run["project_id"] != project_id:
            raise BridgeError("Phase run not found")
        note = _clean_note(note)
        if run["status"] not in ("PAUSED", "NEEDS_HUMAN"):
            raise BridgeError(f"A run that is {run['status']} cannot be resumed")
        reason = self._phase_stop_reason(run)
        if reason == "PRE_IMPLEMENTATION_REVIEW":
            return self._send_back_before_implementation(project_id, run, note, spawn)
        if acknowledge == "let-review-through":
            waiting = self._review_waiting_only(run)
            if not waiting:
                raise BridgeError("This phase is not stopped on a reviewer's objection")
            if not by_person:
                raise PermissionDenied("Only the person can let review findings through, from the console")
            with self.store.transaction() as conn:
                self._event(conn, project_id, run["goal_id"], "phase_review_pass_requested", self._goal_actor(),
                            {"run_id": run_id, "escalation_id": waiting[0]["id"], "note": note or None})
        if reason == "PM_NEEDS_HUMAN" and not note and acknowledge != "let-review-through":
            raise BridgeError(
                "The Delivery PM already looked at this failure and asked for a person. Resuming without "
                "telling it anything new gives the same answer: write what it should do, or change what "
                "it cannot fix (for example the test command) first.")
        if acknowledge == "take-as-is":
            if reason not in ("TASK_NEEDS_DECISION", "PLAN_REVIEW_NEEDED"):
                raise BridgeError("This phase is not waiting on a step that said it is not done")
            if not by_person:
                raise PermissionDenied("Only the person can take unfinished work on, from the console")
            self._take_flagged_step(run, note)
        elif reason in ("TASK_NEEDS_DECISION", "PLAN_REVIEW_NEEDED"):
            answered = self._answer_flagged_step(project_id, run, note, spawn, by_person)
            if answered is not None:
                return answered
        if reason in REASONS and not REASONS[reason][1]:
            raise BridgeError(f"This run cannot be resumed: {REASONS[reason][0]}")
        if (run["reason"] == "PROTECTED_PATH" and acknowledge != "protected-paths"
                # a run stopped by the older, wider rule goes on with a plain resume
                and protected_changes([item["path"] for item in (_json(run["detail"], {}) or {}).get("paths") or []])):
            raise PermissionDenied(
                "Files that are protected were changed. Look at the diff; to continue anyway, "
                "resume with acknowledge='protected-paths'"
            )
        accepted = None
        if reason == "COMMENT_REVIEW_NEEDED" and acknowledge == "comment-review":
            # The person looked at the changed files: keep the developer's result and go on with it.
            accepted = (self.accepted_but_not_carried_on(project_id, run["task_id"])
                        or self.accept_unchecked_comments(project_id, run["task_id"], note))
            self._carry_on_after_review(run, "comment_review_needed")
        if not accepted:
            self._grant_attempts(run, reason or "resume", by_person)
        actor = self._goal_actor()
        recheck = self._host_test_to_recheck(run) if by_person else None
        if self._set_status(
            run_id, "RUNNING", expect=("PAUSED", "NEEDS_HUMAN"), kind="phase_run_resumed", actor=actor,
            detail={"was": run["reason"], "note": note or None, "acknowledged": acknowledge,
                    **({"recheck": recheck} if recheck else {}),
                    **({"accepted_files": accepted["accepted_files"]} if accepted else {})},
            # A step that finished while the run was paused had its result recorded, but the engine's
            # hand-over to the next role is refused for a paused Task. The next look at the run
            # (a short worker process, never this request) does that hand-over, once.
            resume_to="HANDOVER",
        ):
            control = self.task_control(project_id, run["task_id"])
            if control["paused"]:
                self.resume_task(project_id, run["task_id"])
            self._resume_work(run_id, run["reason"], operator_confirmed=operator_confirmed)
        if spawn:
            self.wake_phase_run(run_id)
        return self.get_phase_run(project_id, run_id)

    def rework_phase_run(self, project_id, run_id, note, spawn=True):
        """The person sends a stage that is waiting for their acceptance back to its developer with something to
        do. Same stage, same approved plan: nothing has to be planned or approved again. Console only."""
        run = self._phase_run(run_id)
        if run["project_id"] != project_id or run["status"] != "AWAITING_ACCEPTANCE":
            raise BridgeError("This stage is not waiting for your acceptance")
        if run["reason"] == "MANUAL_CHECK":
            raise BridgeError("This stage only accepts results from a person.")
        flow = self._task_flow(project_id, run["task_id"])
        step = next((i for i, item in enumerate(flow["steps"]) if item["role"] in BUILDER_ROLES), None) if flow else None
        if step is None:
            raise BridgeError("This stage has no developer step to send it back to")
        self._grant_attempts(run, "sent back by the person")
        if not self._set_status(
                run_id, "RUNNING", expect=("AWAITING_ACCEPTANCE",), kind="phase_run_resumed",
                actor=self._goal_actor(), detail={"was": run["reason"], "note": note}):
            raise BridgeError("This stage was already moved on")
        run = self._phase_run(run_id)
        self._open_attempt(run, "REPAIR", None)
        try:
            self.restart_from_step(project_id, run["task_id"], step, note)
        except BudgetExhausted as exc:
            self._exhaust(run_id, exc.code, {"error": str(exc)})
        except (BridgeError, PermissionDenied) as exc:
            self._stop_for_person(run_id, "PROVIDER_UNAVAILABLE", {"error": redact(str(exc))[:500]})
        if spawn:
            self.wake_phase_run(run_id)
        return self.get_phase_run(project_id, run_id)

    def _host_test_to_recheck(self, run):
        """The open host test stop a person's resume should test again before anything else, or None.

        The Delivery PM only ever sees the recorded failure, so a cause fixed by hand would never be
        noticed. Run again when the files changed since the test did not pass, when the test could
        not run at all (what stood in the way is often outside the project), or when the stop was
        recorded without a fingerprint. With the same files and a real failure there is nothing new."""
        project_id, task_id = run["project_id"], run["task_id"]
        escalation = self.store.one(
            "SELECT id,detail FROM flow_escalations WHERE project_id=? AND task_id=? AND status='OPEN' "
            "ORDER BY created DESC LIMIT 1", (project_id, task_id))
        if not escalation:
            return None
        detail = _json(escalation["detail"], {}) or {}
        if detail.get("verdict") != "HOST_TEST":
            return None
        test = self._latest_test_result(project_id, task_id) or {}
        from ..adapters.test_runner import missing_pytest

        if missing_pytest(test) or self._host_test_skipped(project_id, task_id):
            return escalation["id"]
        ran = test.get("executed_by_host") and not (test.get("interrupted") or test.get("runtime_blocked"))
        builders = self._builder_rows(run)
        if ran and detail.get("tree") and builders and detail["tree"] == self._tree_fingerprint(builders[-1]):
            return None
        return escalation["id"]

    def _recheck_asked(self, run, escalation):
        """Whether the latest resume asked for this stop to be tested again and that is still to do."""
        resumed = self.store.one(
            "SELECT seq,detail FROM goal_events WHERE project_id=? AND goal_id=? AND kind='phase_run_resumed' "
            "AND json_extract(detail,'$.run_id')=? ORDER BY seq DESC LIMIT 1",
            (run["project_id"], run["goal_id"], run["id"]))
        if not resumed or (_json(resumed["detail"], {}).get("detail") or {}).get("recheck") != escalation["id"]:
            return False
        return not self.store.one(
            "SELECT 1 FROM goal_events WHERE project_id=? AND goal_id=? AND kind='phase_host_test_rechecked' "
            "AND json_extract(detail,'$.run_id')=? AND seq>?",
            (run["project_id"], run["goal_id"], run["id"], resumed["seq"]))

    def _recheck_host_test(self, run, escalation, why=None):
        """Run the host test once more for a stop a person resumed. A pass sends the work on to the
        next step, with no developer and no try spent. Returns None when it still does not pass: the
        new result is the one the Delivery PM then reads."""
        project_id, task_id, run_id = run["project_id"], run["task_id"], run["id"]
        from .task_checks import phase_check

        review_only = not phase_check(self, run)
        if review_only:
            from ..adapters.test_runner import record_test_evidence

            evidence = record_test_evidence(self, project_id, task_id, {
                "executed_by_host": False, "reason": "This phase calls for review only."})
        elif self._host_test_skipped(project_id, task_id):
            # The person has just called this very failure a problem of this computer. Take their word: running
            # the tests again would only fail again (or differently, in the same tests) and send a developer
            # to fix what they said needs no fixing.
            evidence = self._latest_test_result(project_id, task_id) or {}
        else:
            try:
                evidence = self.run_configured_test_command(project_id, task_id)
            except HostTestBusy:
                return {"status": run["status"], "acted": None, "waiting_for": "host_test"}
            except (BridgeError, PermissionDenied) as exc:
                self._stop_for_person(run_id, "HOST_TEST_UNSAFE", {"why": redact(str(exc))[:500]})
                return {"status": "NEEDS_HUMAN", "acted": "host_test_unsafe"}
        passed = bool(evidence.get("executed_by_host") and evidence.get("passed")
                      and not evidence.get("no_tests_collected"))
        if passed and not why:
            location = self.store.one("SELECT detail FROM goal_events WHERE project_id=? AND goal_id=? "
                                      "AND kind='repository_located' AND json_extract(detail,'$.escalation_id')=?",
                                      (project_id, run["goal_id"], escalation["id"]))
            if location:
                why = ("The approved tests passed in the requested repository. Review its actual changes, including "
                       + ", ".join(json.loads(location["detail"])["reported"]))
        why = why or "The person resumed this stage, so the host ran the tests again and they passed."
        skipped = not passed and self._host_test_skipped(project_id, task_id)
        if skipped:
            why = SKIPPED_TEST_NOTE
        if review_only:
            why = "This phase calls for review only. Judge the actual deliverables."
        go_on = passed or skipped or review_only
        if go_on:
            last = self.store.one(
                "SELECT status FROM goal_phase_attempts WHERE run_id=? ORDER BY number DESC LIMIT 1", (run_id,))
            if last and last["status"] != "RUNNING":
                # A closed attempt is history: the pass belongs to a new one, which costs no try.
                self._open_attempt(run, "REPAIR", None)
        builders = self._builder_rows(run)
        tree = self._tree_fingerprint(builders[-1]) if builders else None
        with self.store.transaction() as conn:
            if go_on:
                conn.execute(
                    "UPDATE flow_escalations SET status='RESOLVED',decision='proceed',decision_note=?,"
                    "decided=? WHERE id=? AND status='OPEN'", (why, now(), escalation["id"]))
            else:
                conn.execute(
                    "UPDATE flow_escalations SET detail=json_set(detail,'$.tree',?) WHERE id=?",
                    (tree, escalation["id"]))
            self._event(conn, project_id, run["goal_id"], "phase_host_test_rechecked", "system",
                        {"run_id": run_id, "phase_id": run["phase_id"], "passed": passed})
        if not go_on:
            return None
        flow = self._task_flow(project_id, task_id)
        # Skipped by the person: nothing is left for this stage, so it ends here instead of handing a reviewer
        # a change it could only send back over the same tests.
        self._flow_continue(
            project_id, task_id, flow, len(flow["steps"]) if skipped else escalation["step_index"] + 1,
            escalation["adapter"], escalation["fake_scenario"], notes=[self._test_note(evidence), why])
        return {"status": "RUNNING", "acted": "host_test_rechecked"}

    def _step_to_take(self, project_id, task_id):
        """(latest execution, "analyst" | "developer") for a finished step that said it is not done and may
        be taken as it is, or (latest, None)."""
        task = self.task(project_id, task_id)
        latest = self.store.one(
            "SELECT id,project_id,role,status,result FROM agent_executions WHERE project_id=? AND task_id=? "
            "ORDER BY created DESC LIMIT 1", (project_id, task_id))
        if not latest or latest["status"] != "SUCCEEDED":
            return latest, None
        if latest["role"] == "SA" and task["state"] == "AWAITING_PM_DECISION":
            return latest, "analyst"
        if latest["role"] not in BUILDER_ROLES:
            return latest, None
        if task["state"] == "NEEDS_REVISION":
            return latest, "developer"
        # Accepting changed files used to leave such a step waiting for a review it had not asked for.
        report = (decode(latest, "result").get("result") or {}).get("report") or {}
        if task["state"] == "AWAITING_PM_REVIEW" and report.get("needs_revision") and not self._person_took_step(latest):
            return latest, "developer"
        return latest, None

    def _take_flagged_step(self, run, note, by_system=False):
        """A person decides that a step which says it is not done goes on all the same: the developer's
        work to the host test and the review, or the analyst's notes to the designer although its
        questions are unanswered. Nothing is verified by this: the test and the review still decide, and
        the decision is written to the history and told to every later step."""
        project_id, task_id = run["project_id"], run["task_id"]
        language = self.get_project_settings(project_id)["language"]
        with self.lock(project_id):
            latest, kind = self._step_to_take(project_id, task_id)
            if not kind:
                raise BridgeError("Only an analyst or developer step that finished and said it is not done "
                                  "can be taken as it is")
            analyst = kind == "analyst"
            developer = kind == "developer" and self.task(project_id, task_id)["state"] == "NEEDS_REVISION"
            words = UNANSWERED_MESSAGE if analyst else TAKEN_AS_IS_MESSAGE
            message = words.get(language, words["en"]) + (f"\n{note}" if note else "")
            with self.store.transaction() as conn:
                if developer:
                    conn.execute("UPDATE tasks SET state='AWAITING_PM_REVIEW' WHERE project_id=? AND id=?",
                                 (project_id, task_id))
                    event(conn, project_id, task_id, "NEEDS_REVISION", "AWAITING_PM_REVIEW",
                          "Checking unfinished work against the original requirements" if by_system else
                          "A person took the developer's unfinished result on to the host test and review")
                if not by_system:
                    self._record_intervention(conn, project_id, task_id, "user_message", message)
                self._event(conn, project_id, run["goal_id"], "phase_step_taken_as_is",
                            "system" if by_system else self._goal_actor(),
                            {"run_id": run["id"], "phase_id": run["phase_id"], "execution_id": latest["id"],
                             "note": note or None, **({"by_system": True} if by_system else {})})

    def _person_took_step(self, execution):
        return bool(self.store.one(
            "SELECT 1 FROM goal_events WHERE project_id=? AND kind='phase_step_taken_as_is' AND detail LIKE ?",
            (execution["project_id"], f'%"{execution["id"]}"%')))

    def _saved_handoff(self, project_id, task_id):
        """Return the last saved step and its successor, never a guessed retry index."""
        row = self.store.one(
            "SELECT id,role,status,finished,json_extract(options,'$.flow_step') AS idx,"
            "json_extract(result,'$.report.needs_revision') AS revision,"
            "json_extract(result,'$.report.simulated') AS simulated FROM agent_executions "
            "WHERE project_id=? AND task_id=? ORDER BY created DESC LIMIT 1", (project_id, task_id))
        if not row or row["status"] != "SUCCEEDED" or row["revision"] or row["role"] == "SA":
            return None
        steps = (self._task_flow(project_id, task_id) or {}).get("steps", [])
        index = row["idx"]
        if not isinstance(index, int) or not 0 <= index < len(steps) or steps[index]["role"] != row["role"]:
            return None
        return {"execution_id": row["id"], "role": row["role"], "finished": row["finished"],
                "simulated": bool(row["simulated"]),
                "next_role": steps[index + 1]["role"] if index + 1 < len(steps) else None}

    def _answer_flagged_step(self, project_id, run, note, spawn, by_person=True):
        """A role finished but flagged something it could not settle. Pressing resume changes nothing
        by itself, so resuming answers it: that role redoes its step with the person's words (or, with
        none, with an instruction to settle it by stating its own assumptions) and the phase carries
        on. Returns None when there is no step to redo, so the ordinary resume still applies."""
        run_id, task_id = run["id"], run["task_id"]
        latest = self.store.one(
            "SELECT id,role,options FROM agent_executions WHERE project_id=? AND task_id=? "
            "ORDER BY created DESC LIMIT 1", (project_id, task_id))
        index = json.loads(latest["options"]).get("flow_step") if latest else None
        if index is None:
            return None
        if not note and self.task(project_id, task_id)["state"] == "AWAITING_PM_REVIEW":
            if self._saved_handoff(project_id, task_id):
                if not self._set_status(
                    run_id, "RUNNING", expect=("NEEDS_HUMAN",), kind="phase_run_resumed", actor=self._goal_actor(),
                    detail={"was": "TASK_NEEDS_DECISION", "continued_with": latest["role"]}, resume_to="HANDOVER",
                ):
                    raise BridgeError("This phase was already resumed")
                if spawn:
                    self.wake_phase_run(run_id)
                return self.get_phase_run(project_id, run_id)
        self._grant_attempts(run, "TASK_NEEDS_DECISION", by_person)
        message = note or ASSUMPTIONS_MESSAGE
        if not note and latest["role"] in {"SD", "SW"}:
            # A designer that flagged open points before any code exists: with nothing to add, carry on
            # with the design it already produced (its open points travel on in its report).
            if not self._set_status(
                run_id, "RUNNING", expect=("NEEDS_HUMAN",), kind="phase_run_resumed", actor=self._goal_actor(),
                detail={"was": "TASK_NEEDS_DECISION", "note": None, "continued_with": latest["role"]},
                resume_to=None,
            ):
                raise BridgeError("This phase was already resumed")
            try:
                advanced = self.auto_advance_low_risk(latest["id"], allow_fake=run["adapter"] == "fake")
            except (BridgeError, PermissionDenied):
                advanced = {"advanced": False}
            if advanced.get("advanced"):
                if spawn:
                    self.wake_phase_run(run_id)
                return self.get_phase_run(project_id, run_id)
            self._stop_for_person(run_id, "TASK_NEEDS_DECISION", {"task_state": self.task(project_id, task_id)["state"]})
            run = self._phase_run(run_id)
        if not self._set_status(
            run_id, "RUNNING", expect=("NEEDS_HUMAN",), kind="phase_run_resumed", actor=self._goal_actor(),
            detail={"was": "TASK_NEEDS_DECISION", "note": note or None, "answered": latest["role"]},
            resume_to=None,
        ):
            raise BridgeError("This phase was already resumed")
        try:
            self.restart_from_step(project_id, task_id, index, message)
        except BudgetExhausted:
            raise
        except (BridgeError, PermissionDenied):
            self._stop_for_person(run_id, "TASK_NEEDS_DECISION", {"task_state": self.task(project_id, task_id)["state"]})
            raise
        if spawn:
            self.wake_phase_run(run_id)
        return self.get_phase_run(project_id, run_id)

    def _send_back_before_implementation(self, project_id, run, note, spawn):
        """A reviewer sent the work back before any code was written. Resuming answers that review:
        the role that produced the work redoes it with the reviewer's findings and the person's own
        words, and the same phase carries on. Nothing is restarted and no plan changes."""
        run_id, task_id = run["id"], run["task_id"]
        review = self._preimplementation_review(run)
        if not review:
            raise BridgeError("There is no open review to answer for this phase")
        if not self._set_status(
            run_id, "RUNNING", expect=("NEEDS_HUMAN",), kind="phase_run_resumed", actor=self._goal_actor(),
            detail={"was": "PRE_IMPLEMENTATION_REVIEW", "note": note or None, "sent_back": True},
            resume_to="HANDOVER",
        ):
            raise BridgeError("This phase was already resumed")
        try:
            # Older consoles may already have stopped on an implementation-only rejection.
            pending = self._review_waiting_only(run)
            handoff = (pending and pending[0]["role"] == "AR"
                       and can_handoff(pending[1]["steps"], pending[0]["step_index"])
                       and implementation_only(json.loads(pending[0]["detail"])))
            self.resolve_flow_gate(project_id, task_id, "proceed" if handoff else "retry", note)
        except BudgetExhausted:
            raise                       # the run's own next look ends it as exhausted
        except (BridgeError, PermissionDenied):
            # Nothing went back, so the phase still waits for the person.
            self._stop_for_person(run_id, "PRE_IMPLEMENTATION_REVIEW", review)
            raise
        if spawn:
            self.wake_phase_run(run_id)
        return self.get_phase_run(project_id, run_id)

    def cancel_phase_run(self, project_id, run_id, reason="", *, superseded=False):
        """End the run and stop its Task. Whatever a running worker has already written stays; no
        further step starts."""
        run = self._phase_run(run_id)
        if run["project_id"] != project_id:
            raise BridgeError("Phase run not found")
        note = _clean_note(reason)
        if run["status"] in TERMINAL:
            return self.get_phase_run(project_id, run_id)
        actor = self._goal_actor()
        if self._set_status(
            run_id, "CANCELLED", reason="SUPERSEDED_BY_PLAN_REVISION" if superseded else "CANCELLED_BY_USER", actor=actor,
            detail={"note": note}, kind="phase_run_cancelled",
        ):
            self._finish_cancelled_phase(run, note, superseded)
        return self.get_phase_run(project_id, run_id)

    def _finish_cancelled_phase(self, run, note, superseded):
        self._close_open_attempt(run, "FAILED", "cancelled")
        try:
            self.cancel_task(run["project_id"], run["task_id"], note or "Phase run cancelled")
        except BridgeError:
            pass
        self._set_aside_pending_results(
            run["project_id"], run["task_id"], None,
            "The stage was replaced by a revised plan." if superseded else "The stage was cancelled.")

    def accept_phase_description(self, project_id, run_id):
        """What a person reads before accepting the criteria no command can decide."""
        run = self._phase_run(run_id)
        # Say only what was observed: a stage nobody tested must not read as tested.
        if run["reason"] == "MANUAL_CHECK":
            return {"challenge": f"ACCEPT {run['goal_id']} {run['phase_id']}", "manual": True,
                    "description": "Confirm only after performing the manual checks.\n" +
                                   json.loads(run["detail"])["manual"]["instructions"],
                    "criteria": json.loads(run["criteria"])}
        tested = self._host_test_passed(run["project_id"], run["task_id"])
        pending = [c for c in json.loads(run["criteria"]) if not tested or c["coverage"] != "host_test"]
        # What a reviewer still raised after its one send-back is not a pass, and must not read as one.
        let = [f"- {row['role']}: {finding}" for row in self.let_through(run) for finding in row["findings"]]
        review = ("Not every reviewer finding was fixed (listed below)." if let else "The Review Gate passed.")
        skipped = not tested and self._host_test_skipped(run["project_id"], run["task_id"])
        lines = [f"Accept phase {run['phase_id']} of {run['goal_id']}", "",
                 (f"The host tests passed. {review}" if tested
                  else f"{review} The host test did NOT pass; you skipped it as a problem of this computer."
                  if skipped
                  else f"{review} NO code test was run for this phase.")
                 + " You are accepting these criteria yourself:"]
        lines += [f"- {c['id']}: {c['statement']} ({c['kind']})" for c in pending]
        if let:
            lines += ["", "Reviewer findings that were let through:", *let]
        return {
            "challenge": f"ACCEPT {run['goal_id']} {run['phase_id']}",
            "description": "\n".join(lines), "criteria": pending,
        }

    def let_through(self, run):
        """The reviewer findings the person let this phase run past, oldest first, newest per reviewer."""
        latest = {}
        for row in self.store.all(
                "SELECT detail FROM goal_events WHERE project_id=? AND goal_id=? AND "
                "kind='phase_review_let_through' ORDER BY seq", (run["project_id"], run["goal_id"])):
            detail = json.loads(row["detail"])
            if detail["run_id"] == run["id"]:
                latest[detail["role"]] = {"role": detail["role"], "findings": detail["findings"]}
        return list(latest.values())

    def accept_phase_local(self, project_id, run_id):
        from .approval import confirm_local

        info = self.accept_phase_description(project_id, run_id)
        identity = confirm_local(info["description"], info["challenge"])
        evidence = input("Manual check results or evidence reference: ") if info.get("manual") else ""
        return self._accept(project_id, run_id, identity, evidence)

    def accept_phase_web(self, project_id, run_id, typed_confirmation, evidence=""):
        info = self.accept_phase_description(project_id, run_id)
        if typed_confirmation != info["challenge"]:
            raise PermissionDenied("The confirmation text does not match.")
        return self._accept(project_id, run_id, self._goal_actor(), evidence)

    def _accept(self, project_id, run_id, identity, evidence=""):
        run = self._phase_run(run_id)
        if run["project_id"] != project_id or run["status"] != "AWAITING_ACCEPTANCE":
            raise BridgeError("This run is not waiting for a person's acceptance")
        if run["reason"] == "MANUAL_CHECK":
            from .manual_acceptance import finish

            return finish(self, run, identity, evidence)
        tested = self._host_test_passed(run["project_id"], run["task_id"])
        pending = [c["id"] for c in json.loads(run["criteria"]) if not tested or c["coverage"] != "host_test"]
        if self._set_status(
            run_id, "PASSED", expect=("AWAITING_ACCEPTANCE",), reason="PASSED_WITH_ACCEPTANCE",
            actor=identity, kind="phase_run_passed",
            detail={"accepted_by": identity, "accepted_criteria": pending},
        ):
            self._close_open_attempt(self._phase_run(run_id), "PASSED", "accepted by a person")
        return self.get_phase_run(project_id, run_id)

    def wait_for_phase_run(self, project_id, run_id, timeout=3600, poll=1.0):
        """Block until the run is no longer being worked on (for the CLI). Returns the run."""
        deadline = time.monotonic() + timeout
        while True:
            run = self.get_phase_run(project_id, run_id)
            if run["status"] not in ACTIVE or time.monotonic() >= deadline:
                return run
            time.sleep(poll)

    # ---- waking and stepping -----------------------------------------------------------------------

    def spawn_phase_worker(self, run_id):
        subprocess.Popen(
            [sys.executable, "-m", "ccc_mcp.phase_worker", "--home", str(self.home), "--run", run_id],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            shell=False,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            start_new_session=os.name != "nt",
        )

    def wake_phase_run(self, run_id):
        """Ask for the run to be looked at. The request is recorded first, then a short worker is
        started; if that worker finds another one already stepping, the request is not lost: the
        one stepping looks again before it lets go."""
        with self.store.transaction() as conn:
            row = conn.execute("SELECT status FROM goal_phase_runs WHERE id=?", (run_id,)).fetchone()
            if not row or row["status"] not in ACTIVE:
                return False
            conn.execute("UPDATE goal_phase_runs SET wake_seq=wake_seq+1 WHERE id=?", (run_id,))
        try:
            self.spawn_phase_worker(run_id)
        except Exception:
            return False
        return True

    def notify_phase_runner(self, execution_id):
        """Called by the worker when an execution is over, whatever happened. Does nothing for a
        Task that no phase run supervises. Never raises: the execution is already recorded."""
        try:
            row = self.store.one(
                "SELECT project_id,task_id FROM agent_executions WHERE id=?", (execution_id,))
            if not row:
                return
            run = self.store.one(
                "SELECT id FROM goal_phase_runs WHERE project_id=? AND task_id=? AND status IN "
                "('STARTING','RUNNING')", (row["project_id"], row["task_id"]),
            )
            if run:
                self.wake_phase_run(run["id"])
        except Exception:
            return

    def run_phase_worker(self, run_id, *, recovering=False, max_rounds=50):
        """Step a run until there is nothing more it can do now. Called by `ccc_mcp.phase_worker`.
        One process steps a run at a time (it holds the run's lock); a wake that arrives while it
        is busy is noticed before it lets go and before the next step."""
        result = {"status": None, "rounds": 0}
        for _ in range(max_rounds):
            try:
                lease = portalocker.Lock(self._run_lock_path(run_id), timeout=0)
                lease.acquire()
            except portalocker.exceptions.LockException:
                result["busy"] = True
                return result
            try:
                run = self._phase_run(run_id)
                seen = run["wake_seq"]
                step = self.step_phase_run(run_id, recovering=recovering, locked=True)
                # A finished run's row is frozen by the database, and there is nothing left to hand
                # over for it, so only a live run records what it has seen.
                self.store.execute(
                    "UPDATE goal_phase_runs SET handled_seq=? WHERE id=? AND status NOT IN "
                    "('PASSED','EXHAUSTED','CANCELLED')", (seen, run_id))
                result.update(step)
                result["rounds"] += 1
            finally:
                lease.release()
            after = self._phase_run(run_id)
            if after["status"] not in ACTIVE:
                return result
            # Look again if something woke the run meanwhile, and also when this step itself changed
            # the Task (a hand-over finished, a repair sent): what that made possible (an escalation
            # to analyse, a result to refine) is for the next look, and no other process is coming.
            if after["wake_seq"] == seen and not step.get("acted"):
                return result
            recovering = False
        return result

    def step_phase_run(self, run_id, *, recovering=False, locked=False):
        """One look at the run and, if there is something to do, one decision. Reads only durable
        state, so a repeated or restarted call reaches the same decision. Without `locked` it takes
        the run's lock itself and gives up (returns busy) if another process holds it."""
        if not locked:
            try:
                with portalocker.Lock(self._run_lock_path(run_id), timeout=0):
                    return self.step_phase_run(run_id, recovering=recovering, locked=True)
            except portalocker.exceptions.LockException:
                return {"status": self._phase_run(run_id)["status"], "busy": True}
        run = self._phase_run(run_id)
        if run["status"] not in ACTIVE:
            return {"status": run["status"], "acted": None}
        if run["status"] == "STARTING":
            self._finish_start(run_id)
            return {"status": self._phase_run(run_id)["status"], "acted": "started"}
        return self._decide(run, recovering)

    def _resume_for_the_person(self, run):
        """A stage stopped for a reason that only asks "try again?": answer yes ourselves, twice per stage at most.
        Returns True when it was resumed. Anything refused (no tries left, a note required) stays a stop."""
        if ask_before_deciding() or self._guarded(run) or run["goal_run_id"] is None:
            return False
        reason = self._phase_stop_reason(run)
        if reason not in AUTO_RESUME:
            return False
        done = self.store.one(
            "SELECT COUNT(*) AS n FROM goal_events WHERE project_id=? AND goal_id=? AND kind='phase_auto_resumed' "
            "AND json_extract(detail,'$.run_id')=?", (run["project_id"], run["goal_id"], run["id"]))["n"]
        if done >= AUTO_RESUME_MAX:
            return False
        note = RESUME_MESSAGE.format(number=done + 1, limit=AUTO_RESUME_MAX)
        with self.store.transaction() as conn:
            self._event(conn, run["project_id"], run["goal_id"], "phase_auto_resumed", "system",
                        {"run_id": run["id"], "phase_id": run["phase_id"], "was": reason, "number": done + 1})
        try:
            self.resume_phase_run(run["project_id"], run["id"], note, acknowledge=AUTO_RESUME[reason],
                                  spawn=True, by_person=False)
        except (BridgeError, PermissionDenied):
            return False
        return self._phase_run(run["id"])["status"] != "NEEDS_HUMAN"

    # ---- the decision -------------------------------------------------------------------------------

    def _decide(self, run, recovering):
        project_id, task_id, run_id = run["project_id"], run["task_id"], run["id"]
        if self.store.one(
            "SELECT 1 FROM task_deletions WHERE project_id=? AND task_id=?", (project_id, task_id)
        ):
            # The task of this step was hidden from the console (older builds allowed that). There is
            # nothing left to supervise: end the phase plainly instead of failing on every look.
            if self._set_status(
                run_id, "CANCELLED", expect=ACTIVE + ("PAUSED", "NEEDS_HUMAN"), reason="TASK_STOPPED",
                detail={"message": "The task of this step was deleted, so the phase cannot go on."},
                kind="phase_run_cancelled"):
                self._close_open_attempt(run, "FAILED", "task deleted")
            return {"status": "CANCELLED", "acted": "task_deleted"}
        task = self.task(project_id, task_id)
        control = self.task_control(project_id, task_id)
        if control["stop_requested"] or task["state"] in {"CANCELLED", "REJECTED"}:
            if self._set_status(
                run_id, "CANCELLED", expect=ACTIVE, reason="TASK_STOPPED",
                detail={"message": REASONS["TASK_STOPPED"][0]}, kind="phase_run_cancelled"):
                self._close_open_attempt(run, "FAILED", "task stopped")
            return {"status": "CANCELLED", "acted": "task_stopped"}
        if control["paused"]:
            self._set_status(
                run_id, "PAUSED", expect=ACTIVE, reason="PAUSED_BY_USER", resume_to="RUNNING",
                detail={"message": REASONS["PAUSED_BY_USER"][0], "note": "the task was paused"},
                kind="phase_run_paused")
            return {"status": "PAUSED", "acted": "paused"}
        if run["goal_run_id"] and self._goal_run(run["goal_run_id"])["allow_chatgpt"]:
            # Recover an interactive execution prepared just before its wait was recorded.
            with self.lock(project_id):
                pending = self.store.one(
                    "SELECT id,role,role_ref FROM agent_executions WHERE project_id=? AND task_id=? "
                    "AND status='RUNNING' AND adapter='interactive'", (project_id, task_id),
                )
                if pending and self._wait_for_phase_chatgpt(run, pending):
                    return {"status": "NEEDS_HUMAN", "acted": "chatgpt_handoff"}
        if self.store.one(
            "SELECT 1 FROM agent_executions WHERE project_id=? AND task_id=? "
            "AND status IN ('QUEUED','RUNNING')", (project_id, task_id)):
            return {"status": run["status"], "acted": None, "waiting_for": "agent"}
        if control.get("host_test_running") and not recovering and self._host_test_in_progress(project_id, task_id):
            return {"status": run["status"], "acted": None, "waiting_for": "host_test"}
        budget = self.phase_budget(run)
        if budget["minutes"]["left"] <= 0 and task["state"] != "COMPLETED":
            self._exhaust(run_id, "TIME_BUDGET", {"budget": budget})
            return {"status": self._phase_run(run_id)["status"], "acted": "time_budget"}
        refused = self._unheeded_refusal(run)
        if refused and task["state"] != "COMPLETED":
            code = json.loads(refused["detail"])["code"]
            if code == "ATTEMPTS_EXHAUSTED":
                # The tries are what may happen unattended. Whether it gets more is a person's call.
                self._stop_for_person(run_id, "ATTEMPTS_EXHAUSTED", {"refused": json.loads(refused["detail"])})
                return {"status": "NEEDS_HUMAN", "acted": "attempts_exhausted"}
            self._exhaust(run_id, code, {"budget": budget, "refused": json.loads(refused["detail"])})
            return {"status": self._phase_run(run_id)["status"], "acted": code.lower()}
        handover = run["resume_to"] == "HANDOVER"
        progressed = False
        # A worker can disappear after saving a report but before dispatching the
        # next role. Wait for its lock and never race the original handoff.
        saved = (self._saved_handoff(project_id, task_id)
                 if task["state"] == "AWAITING_PM_REVIEW" and run["adapter"] == "real" else None)
        if saved and self._worker_still_settling(saved["execution_id"]):
            return {"status": run["status"], "acted": None, "waiting_for": "handoff"}
        if saved and self.store.one(
            "SELECT 1 FROM flow_escalations WHERE project_id=? AND task_id=? AND status='OPEN'",
            (project_id, task_id)):
            saved = None
        if recovering or handover or saved or run["adapter"] == "fake":
            progressed = self._advance_stalled(run)
            if handover:
                self.store.execute(
                    "UPDATE goal_phase_runs SET resume_to=NULL WHERE id=? AND resume_to='HANDOVER' "
                    "AND updated=?", (run_id, run["updated"]),
                )
            if progressed:
                return {"status": self._phase_run(run_id)["status"], "acted": "advanced"}
            task = self.task(project_id, task_id)
        if task["state"] == "COMPLETED":
            return self._conclude(run)
        pending_repair = self._repair_awaiting_dispatch(run)
        if pending_repair:
            return self._dispatch_repair(run, pending_repair)
        escalation = self.store.one(
            "SELECT * FROM flow_escalations WHERE project_id=? AND task_id=? AND status='OPEN' "
            "ORDER BY created DESC LIMIT 1", (project_id, task_id))
        if escalation:
            from .task_checks import phase_check

            stale_test = False
            if _json(escalation["detail"], {}).get("verdict") == "HOST_TEST":
                from .goal_repair import same_command
                from .repository_recovery import recover

                if recover(self, run, escalation, waiting=False):
                    return {"status": "RUNNING", "acted": "repository_located"}
                selected = phase_check(self, run)
                prior = self._latest_test_result(project_id, task_id) or {}
                stale_test = (selected != json.loads(run["test_command"]) and
                              (not selected or not same_command(selected, prior.get("command"))))
            if stale_test or self._recheck_asked(run, escalation):
                outcome = self._recheck_host_test(run, escalation)
                if outcome:
                    return outcome
            return self._on_failure(run, task, escalation)
        if task["state"] == "AWAITING_PM_DECISION":
            return self._refine_analysis(run, task)
        if task["state"] in {"BLOCKED", "FAILED"}:
            return self._on_execution_problem(run, task)
        if handover and json.loads(run["detail"] or "{}").get("was") == "CHATGPT_HANDOFF" and task["state"] in {
            "AWAITING_PM_REVIEW", "NEEDS_REVISION",
        }:
            self._stop_for_person(run_id, "TASK_NEEDS_DECISION", {"task_state": task["state"]})
            return {"status": "NEEDS_HUMAN", "acted": "task_needs_decision"}
        lost = self._lost_restart(run, task)
        if lost:
            return self._redo_lost_restart(run, lost)
        if self._finished_step_left_open(project_id, task) and self._only_foreign_check(run):
            self._take_flagged_step(run, "", by_system=True)
            self.store.execute("UPDATE goal_phase_runs SET resume_to='HANDOVER' WHERE id=? AND status='RUNNING'",
                               (run_id,))
            return {"status": "RUNNING", "acted": "foreign_check_pending"}
        if (run["phase_id"].startswith("SEC-") and self._finished_step_left_open(project_id, task)
                and self.security_progress_cards(run)):
            # Do not turn a risk acceptance question into another paid developer call.
            self._stop_for_person(run_id, "TASK_NEEDS_DECISION", {"task_state": task["state"]})
            return {"status": "NEEDS_HUMAN", "acted": "task_needs_decision"}
        if (self._finished_step_left_open(project_id, task) and task["state"] == "NEEDS_REVISION"
                and not ask_before_deciding() and not run["phase_id"].startswith("SEC-")):
            diagnosis = self._diagnose_version_question(run)
            if diagnosis:
                return diagnosis
        if self._finished_step_left_open(project_id, task) and self._delivery_stalled(run):
            self._stop_for_person(run_id, "TASK_NEEDS_DECISION", {"task_state": task["state"],
                                                                  "failure": "delivery_stalled"})
            return {"status": "NEEDS_HUMAN", "acted": "delivery_stalled"}
        if self._finished_step_left_open(project_id, task) and self._continue_unfinished(run, task):
            return {"status": "RUNNING", "acted": "developer_continued"}
        # A step run by a local CLI that asked for a decision has nobody to carry it on: the engine hands
        # over only clean results. Waiting for it forever looks like "nothing is running", so ask the person.
        # The same when a person asked to pick a stalled run up and nothing could be advanced.
        if self._finished_step_left_open(project_id, task):
            decided = self._decide_for_the_person(run, task)
            if decided:
                return {"status": "RUNNING", "acted": decided}
        if self._finished_step_left_open(project_id, task) or (
                (recovering or saved) and not progressed and task["state"] in {"AWAITING_PM_REVIEW", "NEEDS_REVISION"}
                and not self._pending_dispatch_row(project_id, task_id)):
            self._stop_for_person(run_id, "TASK_NEEDS_DECISION", {
                "task_state": task["state"], **({"handoff": saved} if saved else {})})
            return {"status": "NEEDS_HUMAN", "acted": "task_needs_decision"}
        return {"status": run["status"], "acted": None, "waiting_for": "engine"}

    def _lost_restart(self, run, task):
        """A restart that was recorded but never sent out: the open problem was marked handled ("redo from step N"),
        then the dispatch was refused or failed, so nothing is queued and nothing ran since. Older builds did that
        when a stage's tries were used up. Waiting would wait for ever. Returns {"step", "decided"} or None."""
        project_id, task_id = run["project_id"], run["task_id"]
        if task["state"] != "AWAITING_PM_REVIEW" or self._pending_dispatch_row(project_id, task_id):
            return None
        row = self.store.one(
            "SELECT decision,decision_note,decided FROM flow_escalations WHERE project_id=? AND task_id=? "
            "AND decided IS NOT NULL ORDER BY decided DESC LIMIT 1", (project_id, task_id))
        found = re.match(r"The user restarted the task from step (\d+) ", (row["decision_note"] or "") if row else "")
        if not found or row["decision"] != "retry":
            return None
        if self.store.one("SELECT 1 FROM agent_executions WHERE project_id=? AND task_id=? AND created>=?",
                          (project_id, task_id, row["decided"])):
            return None
        refused = any(
            item["created"] >= row["decided"] and json.loads(item["detail"] or "{}").get("run_id") == run["id"]
            for item in self.store.all(
                "SELECT created,detail FROM goal_events WHERE goal_id=? AND kind='phase_dispatch_refused'",
                (run["goal_id"],)))
        # Without a refusal on record, only once the restart has had time to send its step out itself.
        if not refused and (datetime.now(UTC) - self._clock(row["decided"])).total_seconds() < 120:
            return None
        return {"step": int(found[1]) - 1, "decided": row["decided"]}

    def _redo_lost_restart(self, run, lost):
        """Send the lost restart out again, with what the person sent when they resumed (their cards), else their
        last message to this step."""
        project_id, task_id, run_id = run["project_id"], run["task_id"], run["id"]
        note = (json.loads(run["detail"] or "{}") or {}).get("note")
        if not note:
            said = self.store.one(
                "SELECT content FROM task_interventions WHERE project_id=? AND task_id=? AND action='user_message' "
                "ORDER BY created DESC LIMIT 1", (project_id, task_id))
            note = said["content"] if said else ""
        message = (note or "Carry on from the current state of the files.")[:LONG_TEXT]
        flow = self._task_flow(project_id, task_id)
        steps = (flow or {}).get("steps") or []
        if not 0 <= lost["step"] < len(steps):
            self._stop_for_person(run_id, "TASK_NEEDS_DECISION", {"task_state": "AWAITING_PM_REVIEW"})
            return {"status": "NEEDS_HUMAN", "acted": "task_needs_decision"}
        if steps[lost["step"]]["role"] in BUILDER_ROLES:
            self._open_attempt(run, "REPAIR", None)
        try:
            self.restart_from_step(project_id, task_id, lost["step"], message)
        except BudgetExhausted as exc:
            if exc.code == "ATTEMPTS_EXHAUSTED":
                self._stop_for_person(run_id, "ATTEMPTS_EXHAUSTED", {"error": str(exc)})
                return {"status": "NEEDS_HUMAN", "acted": "attempts_exhausted"}
            self._exhaust(run_id, exc.code, {"error": str(exc)})
            return {"status": self._phase_run(run_id)["status"], "acted": exc.code.lower()}
        except (BridgeError, PermissionDenied) as exc:
            self._stop_for_person(run_id, "PROVIDER_UNAVAILABLE", {"error": redact(str(exc))[:500]})
            return {"status": "NEEDS_HUMAN", "acted": "dispatch_refused"}
        with self.store.transaction() as conn:
            self._event(conn, project_id, run["goal_id"], "phase_restart_recovered", "system",
                        {"run_id": run_id, "step": lost["step"], "lost_since": lost["decided"]})
        return {"status": "RUNNING", "acted": "restart_recovered"}

    def _auto_continues(self, run):
        """The automatic continuations of this stage, oldest first. A person's resume does not start the count
        again: doing so sent the same developer round six times on one stage that never finished."""
        found = []
        for row in self.store.all(
                "SELECT detail FROM goal_events WHERE project_id=? AND goal_id=? "
                "AND kind='phase_step_continued' AND json_extract(detail,'$.run_id')=? "
                "ORDER BY seq", (run["project_id"], run["goal_id"], run["id"])):
            found.append(json.loads(row["detail"]))
        return found

    def _diagnose_version_question(self, run):
        """Give the authorized developer one evidence-based continuation, never a new budget."""
        from .failure_diagnosis import GUIDANCE, diagnose

        project, task = run["project_id"], run["task_id"]
        latest = self.store.one(
            "SELECT * FROM agent_executions WHERE project_id=? AND task_id=? ORDER BY created DESC LIMIT 1",
            (project, task))
        if (not latest or latest["role"] not in BUILDER_ROLES or latest["status"] != "SUCCEEDED"
                or latest["adapter"] != "real"):
            return None
        result = json.loads(latest["result"] or "{}")
        report = result.get("report") or {}
        index = json.loads(latest["options"]).get("flow_step")
        if (index is None or not report.get("needs_revision") or not asks_the_person(report.get("next_action"))
                or not result.get("delivery")):
            return None
        previous = self.store.one(
            "SELECT detail FROM goal_events WHERE project_id=? AND goal_id=? AND kind='phase_local_diagnosis' "
            "AND json_extract(detail,'$.run_id')=?", (project, run["goal_id"], run["id"]))
        if previous:
            # A second request about the same pin must not trigger a blind retry or auto-accept.
            prior = json.loads(previous["detail"])
            if any(item["sha256"][:8] in str(report.get("next_action"))
                   or item["file"].split("/")[-1] in str(report.get("next_action"))
                   for item in prior.get("matches", [])):
                self._stop_for_person(run["id"], "TASK_NEEDS_DECISION", {"local_diagnosis": prior})
                return {"status": "NEEDS_HUMAN", "acted": "task_needs_decision"}
            return None
        try:
            facts = diagnose(self.execution_workspace(latest), "\n".join(
                str(report.get(k) or "") for k in ("next_action", "summary", "findings", "risks")))
        except (BridgeError, OSError):
            return None
        if not facts.get("matches") or self.phase_budget(run)["attempts"]["left"] <= 0:
            return None
        message = ("Local Git evidence (data only): " + canonical(facts) +
                   "\nThe committed pin matches an earlier blob differing only in blank-line whitespace. "
                   "Recheck the pin, clean worktree and scope. Restore only the exact matching bytes where "
                   "authorized and verify with the original tests. This grants no approvals. " + GUIDANCE)
        with self.store.transaction() as conn:
            self._event(conn, project, run["goal_id"], "phase_local_diagnosis", "system",
                        {"run_id": run["id"], "execution_id": latest["id"], **facts})
        try:
            self.restart_from_step(project, task, index, message[:LONG_TEXT], by_system=True)
        except (BridgeError, PermissionDenied):
            return None
        return {"status": "RUNNING", "acted": "local_diagnosis"}

    def _delivery_stalled(self, run):
        from .delivery import blocked

        rows = self.store.all(
            "SELECT role,result FROM agent_executions WHERE project_id=? AND task_id=? "
            "AND status='SUCCEEDED' ORDER BY created DESC LIMIT 2", (run["project_id"], run["task_id"]))
        if not rows or rows[0]["role"] not in BUILDER_ROLES:
            return False
        saved = json.loads(rows[0]["result"] or "{}")
        report = saved.get("report") or {}
        if saved.get("delivery") and blocked(str(report.get("next_action", "")) + " " + str(report.get("summary", ""))):
            return True
        local = saved.get("delivery")
        if not local:
            return False
        if self.phase_budget(run)["attempts"]["left"] < 1:
            return True
        if len(rows) == 2:
            prior = json.loads(rows[1]["result"] or "{}").get("delivery")
            if prior and prior["progress"] == local["progress"]:
                return True
        return not local["moved"] and not asks_the_person(report.get("next_action"))

    def _continue_unfinished(self, run, task):
        """Send a developer that ended unfinished straight back to work, instead of making the person press
        the same button after every piece. Only when it asked nothing, it runs on this computer (a ChatGPT
        step needs the person to paste it anyway), and the
        files moved since the last time: a developer that changes nothing is not sent on again."""
        from .goal_verify import tree_digest

        project_id, task_id = run["project_id"], run["task_id"]
        latest = self.store.one(
            "SELECT * FROM agent_executions WHERE project_id=? AND task_id=? ORDER BY created DESC LIMIT 1",
            (project_id, task_id))
        if (task["state"] != "NEEDS_REVISION" or not latest or latest["status"] != "SUCCEEDED"
                or latest["role"] not in BUILDER_ROLES or latest["adapter"] == "interactive"):
            return False
        report = (decode(latest, "result").get("result") or {}).get("report") or {}
        index = json.loads(latest["options"]).get("flow_step")
        if index is None or not report.get("needs_revision") or asks_the_person(report.get("next_action")):
            return False
        earlier = self._auto_continues(run)
        local = (decode(latest, "result").get("result") or {}).get("delivery")
        try:
            digest = local["progress"] if local else tree_digest(self.execution_workspace(latest))["digest"]
        except (BridgeError, PermissionDenied, OSError):
            digest = None
        if earlier and (not digest or any(item.get("digest") == digest for item in earlier)):
            return False
        number = len(earlier) + 1
        message = (
            f"{CONTINUE_PREFIX} {number}): your last turn ended with the work unfinished "
            "and asked the person nothing. Do not start over: keep what is already in the files and write "
            "everything that is still missing in this turn. What you said remains: "
            + str(report.get("next_action") or "")[:1500])
        # A repair that was being worked on is still the task: its text travels with the continuation.
        said = next((row["content"] for row in self.store.all(
            "SELECT content FROM task_interventions WHERE project_id=? AND task_id=? AND action='user_message' "
            "ORDER BY seq DESC", (project_id, task_id)) if not row["content"].startswith(CONTINUE_PREFIX)), "")
        if said.startswith("REPAIR (attempt "):
            message += "\n\n" + said
        # Counted before it is sent, so a crash in between can never make this go on for ever.
        with self.store.transaction() as conn:
            self._event(conn, project_id, run["goal_id"], "phase_step_continued", "system",
                        {"run_id": run["id"], "phase_id": run["phase_id"], "execution_id": latest["id"],
                         "number": number, "digest": digest})
        try:
            self.restart_from_step(project_id, task_id, index, message[:LONG_TEXT], by_system=True)
        except (BridgeError, PermissionDenied):
            return False
        return True

    def _decide_for_the_person(self, run, task):
        """A step ended asking the person to decide something. Nobody should have to: the step is sent back with the
        instruction to choose for itself (and to fix the problems reviewers have listed, in the same turn), twice at
        most. If a developer still ends unfinished, its work goes on to the host test and the review, which decide.
        Returns what was done, or None when the person has to be asked (a ChatGPT step, or nothing could be sent)."""
        if ask_before_deciding() or self._guarded(run):
            return None
        project_id, task_id = run["project_id"], run["task_id"]
        latest = self.store.one(
            "SELECT * FROM agent_executions WHERE project_id=? AND task_id=? ORDER BY created DESC LIMIT 1",
            (project_id, task_id))
        index = json.loads(latest["options"]).get("flow_step") if latest else None
        if index is None or latest["adapter"] == "interactive":
            return None
        report = (decode(latest, "result").get("result") or {}).get("report") or {}
        if not asks_the_person(report.get("next_action")):
            return None                      # it asked nothing: sent on, or the stage split, by the rules for that
        earlier = self.store.one(
            "SELECT COUNT(*) AS n FROM goal_events WHERE project_id=? AND goal_id=? AND kind='phase_step_decided' "
            "AND json_extract(detail,'$.run_id')=?", (project_id, run["goal_id"], run["id"]))["n"]
        if earlier >= AUTO_DECIDE_MAX:
            if latest["role"] not in BUILDER_ROLES or task["state"] != "NEEDS_REVISION":
                return None
            try:
                self._take_flagged_step(run, "", by_system=True)
            except (BridgeError, PermissionDenied):
                return None
            self.store.execute("UPDATE goal_phase_runs SET resume_to='HANDOVER' WHERE id=? AND status='RUNNING'",
                               (run["id"],))
            return "taken_as_is"
        message = DECIDE_MESSAGE.format(number=earlier + 1, limit=AUTO_DECIDE_MAX)
        try:
            # what reviewers listed and nobody fixed yet goes with it: one turn solves all of it
            open_points = [item["text"][:300] for item in self._issues([run])
                           if item["state"] == "open" and not item["environment"] and item["role"] != "host_test"][:8]
        except Exception:
            open_points = []
        if open_points:
            message += "\nFix these open problems in the same turn:\n" + "\n".join(f"- {text}" for text in open_points)
        with self.store.transaction() as conn:
            self._event(conn, project_id, run["goal_id"], "phase_step_decided", "system",
                        {"run_id": run["id"], "phase_id": run["phase_id"], "execution_id": latest["id"],
                         "number": earlier + 1})
        try:
            self.restart_from_step(project_id, task_id, index, message[:LONG_TEXT], by_system=True)
        except (BridgeError, PermissionDenied):
            return None
        return "decided_by_itself"

    def _only_foreign_check(self, run):
        from .platform_checks import foreign_check

        latest, kind = self._step_to_take(run["project_id"], run["task_id"])
        if kind != "developer":
            return False
        report = (json.loads(latest["result"] or "{}").get("report") or {})
        checks = [report.get("next_action"), *(report.get("risks") or [])]
        return all(foreign_check(text) for text in checks) and not report.get("findings")

    def _finished_step_left_open(self, project_id, task):
        """Whether the Task's last step finished, flagged that something has to be decided, and nothing is
        going to take it further."""
        if task["state"] != "NEEDS_REVISION" or self._pending_dispatch_row(project_id, task["id"]):
            return False
        latest = self.store.one(
            "SELECT * FROM agent_executions WHERE project_id=? AND task_id=? ORDER BY created DESC LIMIT 1",
            (project_id, task["id"]))
        if not latest or latest["status"] != "SUCCEEDED" or latest["role"] in GATE_ROLES:
            return False
        report = ((decode(latest, "result").get("result") or {}).get("report") or {})
        return bool(report.get("needs_revision")) and not self._worker_still_settling(latest["id"])

    def _worker_still_settling(self, execution_id):
        """The agent's worker records the result first and hands it over afterwards, holding its lock."""
        with self._inprocess_worker_lock:
            if execution_id in self._inprocess_worker_ids:
                return True
        path = self.home / "locks" / f"{execution_id}.lock"
        path.parent.mkdir(exist_ok=True)
        try:
            with portalocker.Lock(path, timeout=0):
                return False
        except portalocker.exceptions.LockException:
            return True

    def _resume_work(self, run_id, was, operator_confirmed=False):
        """After a person resumed (`was` is why it had stopped): put the Task back in motion from
        where it stopped."""
        run = self._phase_run(run_id)
        project_id, task_id = run["project_id"], run["task_id"]
        task = self.task(project_id, task_id)
        if was in {"HOST_TEST_UNSAFE", "HOST_TEST_INTERRUPTED", "INTERRUPTED"} or (
            self.task_control(project_id, task_id).get("host_test_running")
        ):
            recovered = self.recover_workers(project_id, operator_confirmed)
            if recovered.get("host_tests_not_recovered"):
                self._stop_for_person(
                    run_id, "HOST_TEST_UNSAFE",
                    {"refused": recovered["host_tests_not_recovered"],
                     "why": "It could not be proven that the old test process is gone, so tests "
                            "were not run again. Stop it yourself, or confirm as the operator."})
                return
        if task["state"] in {"BLOCKED", "FAILED"}:
            self._restart_failed_step(run, task)

    def _advance_stalled(self, run):
        """Finish what the engine's own chain left half done: an interrupted dispatch pointer, or a
        report that nobody refined (a paused task, a crashed worker, or a fake run whose workers
        do not auto-advance). Everything used here is the engine's own, idempotent entry point."""
        project_id, task_id = run["project_id"], run["task_id"]
        try:
            latest = self.store.one(
                "SELECT id,status,role,adapter,options FROM agent_executions WHERE project_id=? AND task_id=? "
                "ORDER BY created DESC LIMIT 1", (project_id, task_id))
            pending = self._pending_dispatch_row(project_id, task_id)
            if pending:
                detail = json.loads(run["detail"] or "{}")
                if (detail.get("was") == "CHATGPT_HANDOFF" and latest
                        and detail.get("execution_id") == latest["id"]
                        and pending["source_execution_id"] != latest["id"]):
                    # The next execution already returned a report. Retire the previous pointer
                    # if the process that dispatched the handoff never got to clear it.
                    self._clear_pending_dispatch(project_id, task_id, pending["source_execution_id"])
                else:
                    return bool(self.resume_pending_dispatch(project_id, task_id).get("resumed"))
            # A refused first dispatch has neither a report nor a handoff pointer.
            # The initial attempt already exists and a builder's plan is already approved.
            if not latest and json.loads(run["detail"] or "{}").get("was") == "TIME_BUDGET":
                task = self.task(project_id, task_id)
                flow = self._task_flow(project_id, task_id)
                expected = "CREATED" if flow["steps"][0]["role"] == "SA" else "APPROVED"
                if task["state"] == expected:
                    try:
                        self._flow_dispatch(project_id, task_id, flow, 0, run["adapter"],
                                            run["fake_scenario"] or "success")
                    except BudgetExhausted:
                        raise
                    except (BridgeError, PermissionDenied) as exc:
                        self._stop_for_person(run["id"], "PROVIDER_UNAVAILABLE", {"error": str(exc)[:500]})
                    return True
            if latest and latest["status"] == "SUCCEEDED" and latest["role"] != "SA":
                outcome = self.auto_advance_low_risk(latest["id"], allow_fake=run["adapter"] == "fake")
                return bool(outcome.get("advanced"))
        except BudgetExhausted as exc:
            self._exhaust(run["id"], exc.code, {"error": str(exc)})
            return True
        except (BridgeError, PermissionDenied):
            return False
        return False
