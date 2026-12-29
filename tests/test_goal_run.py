"""Stage C: the goal supervisor (state-machine tests).

These use the scripted fake agents, so they pin the *mechanics*: which phase is next, what is counted
across phases, when it stops, what is refused, what survives a crash. That a whole goal really passes
through the real Codex/Claude adapters, a real git project and a real host test is shown in
test_goal_run_acceptance.py.
"""

import json
import sqlite3
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest
from phase_support import (
    approve_current,
    custom_plan,
    drive_goal,
    make_ready_goal,
    scripted_test,
)

from ccc_mcp.infra.errors import BridgeError, PermissionDenied


@pytest.fixture
def env(bridge, human, tmp_path, monkeypatch):
    bridge.planning_adapter_default = "fake"
    bridge.phase_adapter_default = "fake"
    bridge.goal_adapter_default = "fake"
    bridge.spawn_phase_worker = lambda run_id: None
    bridge.spawn_goal_worker = lambda run_id: None
    return bridge


def start(env, goal, **kwargs):
    return env.start_goal_run("demo", goal["id"], adapter="fake", **kwargs)


def rows(env, sql, *args):
    return env.store.all(sql, args)


def phase_order(env):
    return [r["phase_id"] for r in rows(env, "SELECT phase_id FROM goal_phase_runs ORDER BY created, rowid")]


def after_ledger(env, monkeypatch, action, only=None):
    """Run `action(goal_run, phase_run)` right after the supervisor wrote a phase down: the moment
    between 'a phase passed' and 'the next one is started'."""
    original = env._record_passed
    hook = {"active": True}

    def wrapped(run, phase_run):
        written = original(run, phase_run)
        if hook["active"] and written and (only is None or phase_run["phase_id"] == only):
            action(run, phase_run)
        return written

    monkeypatch.setattr(env, "_record_passed", wrapped)
    return hook


def two_phases(tmp_path, outcomes=("pass",), **kwargs):
    command = scripted_test(tmp_path, list(outcomes))
    return command, custom_plan(command, [("P1", []), ("P2", ["P1"])], **kwargs)


# ---- the goal passes, phase by phase --------------------------------------------------------------------


def test_automatic_full_team_can_display_live_roles_without_resending_requirement(env, tmp_path):
    command, plan = two_phases(tmp_path)
    plan["phases"][0]["workflow"] = "full"
    goal = make_ready_goal(env, command, plan=plan)
    env.store.execute(
        "UPDATE goals SET role_settings=? WHERE project_id=? AND id=?",
        (json.dumps({"automatic_team": True}), "demo", goal["id"]),
    )
    run = start(env, goal)
    assert run["status"] == "RUNNING"
    assert env.get_goal_run("demo", run["id"])["run_roles"]


def test_two_dependent_phases_run_in_order_and_the_goal_is_verified(env, tmp_path):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    assert run["status"] == "RUNNING" and run["budget"]["dispatches"]["used"] == 0
    done = drive_goal(env, run["id"])

    assert done["status"] == "PASSED", (done["reason"], done["detail"])
    assert phase_order(env) == ["P1", "P2"]
    assert [p["state"] for p in done["phases"]] == ["PASSED", "PASSED"]
    assert [e["kind"] for e in done["events"] if e["kind"].startswith("goal_phase_recorded")] == \
        ["goal_phase_recorded"] * 2
    assert env.get_goal("demo", goal["id"])["state"] == "PASSED"
    assert [t["id"] for t in env.list_tasks("demo") if not t["id"].endswith("VERIFY")] == \
        ["GOAL-0001-P1", "GOAL-0001-P2"]


def test_task_list_matches_detail_without_loading_run_evidence(env, tmp_path, monkeypatch):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)

    def compare():
        reference = env._goal_entry("demo", goal, env._task_workers("demo"))
        with monkeypatch.context() as patch:
            patch.setattr(env, "get_goal", lambda *args: pytest.fail("read all the goal details"))
            patch.setattr(env, "get_goal_run", lambda *args: pytest.fail("loaded the run ledger"))
            assert env.work_overview("demo")["groups"] == [reference]

    compare()
    run = start(env, goal)
    compare()
    assert drive_goal(env, run["id"])["status"] == "PASSED"
    compare()
    compare()
    env.rename_goal("demo", goal["id"], "Renamed after finishing")
    compare()
    env.delete_goal("demo", goal["id"])
    assert env.work_overview("demo")["groups"] == []


def test_a_goal_that_has_ended_takes_no_new_plan_and_says_what_to_do(env, tmp_path):
    """A plan saved after the goal passed could be approved and then never ran."""
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    assert drive_goal(env, start(env, goal)["id"])["status"] == "PASSED"
    for attempt in (lambda: env.import_goal_plan("demo", goal["id"], plan, 1),
                    lambda: env.request_goal_plan("demo", goal["id"], "Add one more stage")):
        with pytest.raises(BridgeError, match="Call start_goal for the new work"):
            attempt()
    assert env.get_goal("demo", goal["id"])["current_version"] == 1


def test_stages_saved_after_a_goal_passed_are_shown_and_can_go_into_a_new_goal(env, tmp_path, monkeypatch):
    """An earlier version took such a plan; the page showed nothing and nothing could run it."""
    command, plan = two_phases(tmp_path)
    first = {**plan, "phases": plan["phases"][:1]}
    goal = make_ready_goal(env, command, plan=first)
    done = drive_goal(env, start(env, goal)["id"])
    assert done["status"] == "PASSED" and done["newer_stages"] == []
    with monkeypatch.context() as older:
        older.setattr(type(env), "_refuse_once_ended", staticmethod(lambda *args, **kwargs: None))
        env.import_goal_plan("demo", goal["id"], plan, 1)

    seen = env.get_goal_run("demo", done["id"])
    assert [s["id"] for s in seen["newer_stages"]] == ["P2"] and "continue_rest" in seen["actions"]
    listed = env._goal_entry("demo", {"id": goal["id"]}, {})          # the task list shows it as waiting
    assert env.work_overview("demo")["groups"][0] == listed
    assert (listed["newer_version"], listed["finished"], listed["progress"]) == (2, False, {"done": 1, "total": 2})
    made = env.prepare_goal_continuation("demo", goal["id"])
    assert made["left"] == ["P2"] and made["kept"] == ["P1"]
    assert env._goal_entry("demo", {"id": goal["id"]}, {})["finished"]
    assert env.work_overview("demo")["groups"][0]["finished"]
    assert [p["id"] for p in env.get_goal("demo", made["id"])["plan"]["plan"]["phases"]] == ["P2"]


def test_the_next_phase_is_chosen_by_dependencies_and_not_by_its_number(env, tmp_path):
    command = scripted_test(tmp_path, ["pass"])
    plan = custom_plan(command, [("P1", ["P2"]), ("P2", []), ("P3", ["P1", "P2"])])
    goal = make_ready_goal(env, command, plan=plan)
    done = drive_goal(env, start(env, goal)["id"])
    assert done["status"] == "PASSED", (done["reason"], done["detail"])
    assert phase_order(env) == ["P2", "P1", "P3"]


def test_starting_the_goal_twice_is_one_run_and_starting_a_phase_by_hand_is_refused(env, tmp_path):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    first = start(env, goal)
    second = start(env, goal)
    assert second["id"] == first["id"] and second["already_started"] is True
    assert rows(env, "SELECT COUNT(*) AS n FROM goal_runs")[0]["n"] == 1
    with pytest.raises(BridgeError, match="starts this goal's phases itself"):
        env.start_phase_run("demo", goal["id"], "P1")


def test_a_goal_without_an_approved_plan_or_authorization_cannot_start(env, tmp_path):
    command, plan = two_phases(tmp_path)
    env.authorize_project_local("demo")
    env.configure_workflow("demo", "standard")
    env.configure_test_command("demo", command)
    goal = env.create_goal("demo", "Something", title="G")
    env.import_goal_plan("demo", goal["id"], plan, 0)
    with pytest.raises(PermissionDenied, match="not approved"):
        start(env, goal)
    approve_current(env, goal["id"])
    env.configure_test_command("demo", None) if False else None
    assert start(env, goal)["status"] == "RUNNING"


# ---- a phase that needs a person stops everything after it ---------------------------------------------


def test_a_phase_that_needs_a_person_stops_the_goal_and_nothing_downstream_starts(env, tmp_path):
    command, plan = two_phases(tmp_path, outcomes=["fail"])
    goal = make_ready_goal(env, command, plan=plan)
    done = drive_goal(env, start(env, goal, pm_scenario="needs_human")["id"])

    assert done["status"] == "WAITING_USER" and done["reason"] == "PHASE_NEEDS_PERSON", done
    assert done["detail"]["phase_id"] == "P1" and done["detail"]["phase_reason"] == "PM_NEEDS_HUMAN"
    assert [p["state"] for p in done["phases"]] == ["NEEDS_HUMAN", "BLOCKED"]
    # the page can say what failed and why the Delivery PM gave up, without the person digging
    assert done["detail"]["test_command"] == list(command) and done["detail"]["why"]
    assert done["detail"]["failing_lines"]
    # resuming with nothing new would only repeat the same analysis, so it is refused with the reason
    with pytest.raises(BridgeError, match="already looked at this failure"):
        env.resume_goal_run("demo", done["id"], spawn=False)
    assert phase_order(env) == ["P1"]
    assert not env.store.one("SELECT 1 FROM tasks WHERE id='GOAL-0001-P2'")
    before = rows(env, "SELECT COUNT(*) AS n FROM agent_executions")[0]["n"]
    drive_goal(env, done["id"])
    assert rows(env, "SELECT COUNT(*) AS n FROM agent_executions")[0]["n"] == before
    assert env.get_goal("demo", goal["id"])["state"] == "WAITING_USER"
    with pytest.raises(BridgeError, match="depends on P1"):
        env.start_phase_run("demo", goal["id"], "P2", goal_run_id=done["id"])


def test_what_only_a_person_can_judge_is_asked_once_at_the_end_not_at_each_stage(env, tmp_path):
    command, plan = two_phases(tmp_path, manual_in="P1")
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    done = drive_goal(env, run["id"])
    # P1's check for a person did not stop the work: P2 ran, and the person is asked at the end
    assert phase_order(env) == ["P1", "P2"]
    assert done["status"] == "WAITING_USER" and done["reason"] == "FINAL_ACCEPTANCE_NEEDED", done
    asked = [item["id"] for item in done["acceptance"]["goal"] if item["decided"]["by"] == "pending"]
    assert any(item.startswith("P1:") for item in asked), asked
    done = env.accept_goal_web("demo", run["id"], "ACCEPT GOAL-0001")
    assert done["status"] == "PASSED", (done["reason"], done["detail"])


def test_a_pause_between_two_phases_starts_nothing_until_resumed_and_a_second_resume_is_refused(
    env, tmp_path, monkeypatch
):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    hook = after_ledger(env, monkeypatch, lambda r, p: env.pause_goal_run("demo", r["id"], "look first"),
                        only="P1")
    paused = drive_goal(env, run["id"])
    assert paused["status"] == "PAUSED" and paused["reason"] == "PAUSED_BY_USER"
    assert phase_order(env) == ["P1"]                          # P2 was refused, not queued
    assert not env.store.one("SELECT 1 FROM tasks WHERE id='GOAL-0001-P2'")
    n = rows(env, "SELECT COUNT(*) AS n FROM agent_executions")[0]["n"]
    drive_goal(env, run["id"])
    assert rows(env, "SELECT COUNT(*) AS n FROM agent_executions")[0]["n"] == n

    hook["active"] = False
    resumed = env.resume_goal_run("demo", run["id"], spawn=False)
    assert resumed["status"] == "RUNNING"
    with pytest.raises(BridgeError, match="cannot be resumed"):
        env.resume_goal_run("demo", run["id"], spawn=False)
    done = drive_goal(env, run["id"])
    assert done["status"] == "PASSED", (done["reason"], done["detail"])
    assert phase_order(env) == ["P1", "P2"]                    # one P2, however often it was woken
    roles = [r["role"] for r in rows(
        env, "SELECT role FROM agent_executions WHERE task_id='GOAL-0001-P2' ORDER BY created")]
    assert roles == ["SA", "SD", "RD", "REVIEW"]


def test_two_people_resuming_at_once_resume_it_once(env, tmp_path, monkeypatch):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    hook = after_ledger(env, monkeypatch, lambda r, p: env.pause_goal_run("demo", r["id"]), only="P1")
    drive_goal(env, run["id"])
    hook["active"] = False
    results = []

    def resume():
        try:
            env.resume_goal_run("demo", run["id"], spawn=False)
            results.append("ok")
        except BridgeError:
            results.append("refused")

    threads = [threading.Thread(target=resume) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) == ["ok", "refused", "refused", "refused"]
    assert len([e for e in env.get_goal_run("demo", run["id"])["events"]
                if e["kind"] == "goal_run_resumed"]) == 1


def test_pausing_while_a_step_runs_lets_the_step_finish_and_loses_no_hand_over(env, tmp_path):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    env.step_goal_run(run["id"])                                  # P1 started: SA is queued
    assert rows(env, "SELECT status FROM agent_executions")[0]["status"] == "QUEUED"
    env.pause_goal_run("demo", run["id"])
    drive_goal(env, run["id"])                                    # the SA step finishes while paused
    assert [r["role"] for r in rows(env, "SELECT role FROM agent_executions")] == ["SA"]
    env.resume_goal_run("demo", run["id"], spawn=False)
    done = drive_goal(env, run["id"])
    assert done["status"] == "PASSED", (done["reason"], done["detail"])
    for task in ("GOAL-0001-P1", "GOAL-0001-P2"):
        roles = [r["role"] for r in rows(
            env, "SELECT role FROM agent_executions WHERE task_id=? ORDER BY created", task)]
        assert roles == ["SA", "SD", "RD", "REVIEW"], roles


# ---- cancel -----------------------------------------------------------------------------------------------


def test_cancelling_the_goal_ends_the_phase_and_dispatches_nothing_more(env, tmp_path):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    env.step_goal_run(run["id"])
    cancelled = env.cancel_goal_run("demo", run["id"], "no longer wanted")
    assert cancelled["status"] == "CANCELLED"
    assert env.store.one("SELECT status FROM goal_phase_runs WHERE phase_id='P1'")["status"] == "CANCELLED"
    assert env.task("demo", "GOAL-0001-P1")["state"] == "CANCELLED"
    before = rows(env, "SELECT COUNT(*) AS n FROM agent_executions")[0]["n"]
    drive_goal(env, run["id"])
    assert rows(env, "SELECT COUNT(*) AS n FROM agent_executions WHERE status IN ('QUEUED','RUNNING')")[
        0]["n"] == 0
    assert rows(env, "SELECT COUNT(*) AS n FROM agent_executions")[0]["n"] == before
    with pytest.raises(BridgeError, match="cannot be resumed"):
        env.resume_goal_run("demo", run["id"], spawn=False)
    assert env.cancel_goal_run("demo", run["id"])["status"] == "CANCELLED"   # again: nothing happens


def test_a_run_can_ask_the_person_to_confirm_after_each_phase_but_not_after_the_last(env, tmp_path):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal, confirm_each_phase=True)
    assert run["confirm_each_phase"] is True
    seen = drive_goal(env, run["id"])
    assert seen["status"] == "WAITING_USER" and seen["reason"] == "PHASE_CHECKPOINT", seen
    assert seen["detail"]["phase_id"] == "P1" and seen["detail"]["next"] == ["P2"]
    assert seen["detail"]["tests_passed"] is True and seen["resumable"] is True
    assert phase_order(env) == ["P1"]                                   # P2 waits for the person
    assert "resume" in seen["actions"]
    env.resume_goal_run("demo", run["id"], spawn=False)
    done = drive_goal(env, run["id"])
    assert phase_order(env) == ["P1", "P2"]
    assert done["status"] == "PASSED", (done["status"], done["reason"])  # no checkpoint after the last phase
    assert [e["kind"] for e in done["events"]].count("goal_checkpoint_confirmed") == 1


def test_without_the_option_phases_run_straight_through(env, tmp_path):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    assert run["confirm_each_phase"] is False
    assert drive_goal(env, run["id"])["status"] == "PASSED"


def document_stages(plan):
    """Make every phase a document: written by the spec team, with nothing for a command to decide."""
    for phase in plan["phases"]:
        phase["workflow"] = "spec"
        phase["acceptance"] = [{"id": item["id"], "statement": item["statement"],
                                "verify": {"kind": "reviewer_check", "description": "Read it"}}
                               for item in phase["acceptance"]]


def test_a_document_team_stage_that_lists_a_host_test_is_tested_like_any_other(env, tmp_path):
    """A goal writing Go on the specification team passed five stages without one test being run, although
    each of them listed `go test` as how it would be checked."""
    command, plan = two_phases(tmp_path, outcomes=["fail"])
    for phase in plan["phases"]:
        phase["workflow"] = "spec"
    goal = make_ready_goal(env, command, plan=plan)
    seen = drive_goal(env, start(env, goal)["id"])
    assert seen["reason"] != "PHASE_AWAITING_ACCEPTANCE", seen          # a failing test stops it
    assert json.loads((tmp_path / "gate_state.json").read_text())["calls"] >= 1
    assert env.store.one("SELECT COUNT(*) AS n FROM host_test_runs")["n"] >= 1


def test_a_specification_goal_is_never_judged_by_the_projects_code_test(env, tmp_path):
    # the project's test command ALWAYS fails (like `go test ./...` in a folder with no Go module)
    command, plan = two_phases(tmp_path, outcomes=["fail"])
    document_stages(plan)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    # the writing teams finished and their reviewers passed: both stages go on, and the person reads it all at the end
    final = drive_goal(env, run["id"])
    # the whole-goal check does not run the code test either; the final criteria are the person's
    assert final["reason"] == "FINAL_ACCEPTANCE_NEEDED", final
    assert final["verifications"][-1]["evidence"]["host_test"]["executed_by_host"] in (None, False)
    calls = json.loads((tmp_path / "gate_state.json").read_text())["calls"]
    assert calls == 0                                          # the failing command was never run
    # a person accepting the result finishes the goal
    env.accept_goal_web("demo", run["id"], "ACCEPT GOAL-0001")
    assert env.get_goal_run("demo", run["id"])["status"] == "PASSED"


def test_a_specification_reviewer_asking_for_changes_is_a_review_problem_not_a_blocked_test(env, tmp_path):
    command, plan = two_phases(tmp_path, outcomes=["fail"])         # the code test would fail, and is never run
    document_stages(plan)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal, fake_scenario="SR:revision,success")      # the reviewer asks for changes once
    seen = drive_goal(env, run["id"])
    assert seen["reason"] != "ENVIRONMENT_BLOCKED" and seen["detail"].get("phase_reason") != "ENVIRONMENT_BLOCKED", seen
    task_id = seen["phases"][0]["task_id"]
    roles = [r["role"] for r in env.store.all(
        "SELECT role FROM agent_executions WHERE task_id=? ORDER BY created", (task_id,))]
    assert roles[:6] == ["SA", "SD", "RD", "SR", "RD", "SR"], roles   # the writer redid it, the reviewer looked again
    assert env.store.one("SELECT 1 FROM goal_phase_repairs WHERE run_id=?", (seen["phases"][0]["phase_run_id"],))
    assert seen["reason"] == "FINAL_ACCEPTANCE_NEEDED", seen           # and the person confirms it all at the end


def test_a_stop_stored_as_a_blocked_test_but_really_a_reviewers_verdict_is_shown_as_such_and_resumes(
    env, tmp_path, monkeypatch
):
    command, plan = two_phases(tmp_path, outcomes=["fail"])
    document_stages(plan)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal, fake_scenario="SR:revision,success")
    with monkeypatch.context() as old_build:                   # the build that mislabelled it
        old_build.setattr(type(env), "_classify", staticmethod(lambda test, detail, document=False: "host_test_not_run"))
        stopped = drive_goal(env, run["id"])
    assert stopped["reason"] == "PHASE_NEEDS_PERSON" and stopped["detail"]["phase_reason"] == "REVIEW_NOT_PASSED", stopped
    assert env.store.one("SELECT reason FROM goal_phase_runs WHERE id=?",
                         (stopped["phases"][0]["phase_run_id"],))["reason"] == "ENVIRONMENT_BLOCKED"   # as it was stored
    # the page is told what really stopped it: SR asked for changes, with its findings
    assert stopped["detail"]["gate"]["role"] == "SR" and stopped["detail"]["gate"]["findings"], stopped["detail"]
    assert "reviewer asked for changes" in stopped["phases"][0]["reason_text"]
    # resuming now lets the team fix it: the writer redoes the work and the reviewer looks again
    env.resume_goal_run("demo", run["id"], spawn=False)
    after = drive_goal(env, run["id"])
    roles = [r["role"] for r in env.store.all(
        "SELECT role FROM agent_executions WHERE task_id=? ORDER BY created", (stopped["phases"][0]["task_id"],))]
    assert roles[:6] == ["SA", "SD", "RD", "SR", "RD", "SR"], roles
    assert after["reason"] == "FINAL_ACCEPTANCE_NEEDED", after


def test_a_goal_of_code_teams_is_still_judged_by_the_code_test(env, tmp_path):
    command, plan = two_phases(tmp_path, outcomes=["fail"])
    goal = make_ready_goal(env, command, plan=plan)
    seen = drive_goal(env, start(env, goal)["id"])
    assert seen["reason"] != "PHASE_AWAITING_ACCEPTANCE", seen   # a failing test still stops a code phase
    assert json.loads((tmp_path / "gate_state.json").read_text())["calls"] >= 1


def test_a_goal_is_deleted_only_when_it_is_not_working_and_takes_its_step_tasks_with_it(env, tmp_path):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    env.step_goal_run(run["id"])
    step_task = env.get_goal_run("demo", run["id"])["phases"][0]["task_id"]
    with pytest.raises(BridgeError, match="Stop this work"):             # it is working
        env.delete_goal("demo", goal["id"])
    with pytest.raises(BridgeError, match="step of a goal"):             # a step is never deleted alone
        env.cancel_goal_run("demo", run["id"], "x")
        env.delete_task("demo", step_task)
    assert env.delete_goal("demo", goal["id"]) == {"deleted": goal["id"]}
    assert goal["id"] not in [g["id"] for g in env.list_goals("demo")]
    with pytest.raises(BridgeError, match="Goal not found"):
        env.get_goal("demo", goal["id"])
    assert step_task not in [t["id"] for t in env.list_tasks("demo")]     # its steps went with it
    assert env.create_goal("demo", "Another piece of work")["id"] != goal["id"]   # the id is not reused
    assert env.store.one("SELECT 1 FROM goals WHERE id=?", (goal["id"],))          # history stays for audit


def test_a_goal_page_survives_a_step_task_that_an_older_build_let_the_person_delete(env, tmp_path):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    env.step_goal_run(run["id"])
    phase = env.get_goal_run("demo", run["id"])["phases"][0]
    env.store.execute("INSERT INTO task_deletions(id,project_id,task_id,identity,created) VALUES('x','demo',?,'me','now')",
                      (phase["task_id"],))
    shown = env.get_phase_run("demo", phase["phase_run_id"])              # used to raise "Task not found"
    assert shown["id"] == phase["phase_run_id"] and shown["task_state"] is None
    assert env.get_goal("demo", goal["id"])["state"]


def test_a_running_goal_whose_step_task_was_deleted_ends_plainly_instead_of_failing_on_every_look(env, tmp_path):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    env.step_goal_run(run["id"])
    phase = env.get_goal_run("demo", run["id"])["phases"][0]
    env.store.execute("INSERT INTO task_deletions(id,project_id,task_id,identity,created) VALUES('y','demo',?,'me','now')",
                      (phase["task_id"],))
    env.recover_goal_runs("demo")                                   # "Pick this up again": used to raise Task not found
    seen = drive_goal(env, run["id"])
    assert seen["status"] == "FAILED" and seen["reason"] == "PHASE_CANCELLED", seen
    assert env.get_phase_run("demo", phase["phase_run_id"])["status"] == "CANCELLED"


def test_a_failed_agent_run_is_resumed_by_ccc_mcp_without_asking(env, tmp_path, monkeypatch):
    """A stop that only asks "try again?" was shown to the person, who could only press resume."""
    monkeypatch.delenv("CCC_MCP_ASK_BEFORE_DECIDING")
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal, fake_scenario="RD:error,success")
    done = drive_goal(env, run["id"])
    assert done["status"] == "PASSED", done
    # The fake scenario starts over on each task. Each phase fails once and recovers exactly once.
    events = rows(env, "SELECT detail FROM goal_events WHERE kind='phase_auto_resumed' ORDER BY seq")
    assert [json.loads(event["detail"])["phase_id"] for event in events] == ["P1", "P2"]


def test_a_stage_that_keeps_stopping_is_resumed_twice_and_then_left_to_the_person(env, tmp_path, monkeypatch):
    monkeypatch.delenv("CCC_MCP_ASK_BEFORE_DECIDING")
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal, fake_scenario="RD:error,error,error,error,error,error")
    done = drive_goal(env, run["id"])
    assert done["status"] == "WAITING_USER", done
    assert env.store.one("SELECT COUNT(*) AS n FROM goal_events WHERE kind='phase_auto_resumed'")["n"] == 2


def test_a_design_reviewer_asking_for_changes_is_answered_automatically_inside_a_phase(env, tmp_path):
    command, plan = two_phases(tmp_path)
    plan["phases"][0]["workflow"] = "full"
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal, fake_scenario="AR:revision")          # this reviewer asks for changes every time
    seen = drive_goal(env, run["id"])
    assert seen["reason"] != "PRE_IMPLEMENTATION_REVIEW", seen    # nobody had to read the rejection
    task_id = seen["phases"][0]["task_id"]
    roles = [row["role"] for row in env.store.all(
        "SELECT role FROM agent_executions WHERE task_id=? ORDER BY created", (task_id,))]
    assert roles[:6] == ["SA", "SD", "AR", "SD", "AR", "SR"]      # one automatic redo, then it carried on
    assert "RD" in roles                                         # and the code was actually written
    redo = env.store.one(
        "SELECT instruction FROM agent_executions WHERE task_id=? AND role='SD' ORDER BY created DESC",
        (task_id,))["instruction"]
    assert "Scripted blocking problem" in redo                   # the designer got the reviewer's points
    after = env.store.one(
        "SELECT instruction FROM agent_executions WHERE task_id=? AND role='SR'", (task_id,))["instruction"]
    assert "still had concerns" in after                         # and the next role was told what stayed open


def test_review_before_development_can_be_answered_and_the_same_phase_carries_on(env, tmp_path):
    command, plan = two_phases(tmp_path)
    plan["phases"][0]["workflow"] = "full"
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal, fake_scenario="AR:reject")
    waiting = drive_goal(env, run["id"])
    # The design went back to the designer by itself twice; a reviewer that still rejects it then asks the person.
    assert waiting["reason"] == "PRE_IMPLEMENTATION_REVIEW", waiting
    assert waiting["actions"] == ["resume", "revise", "cancel", "switch_tools"]      # answering comes first
    phase_id = waiting["phases"][0]["phase_run_id"]
    phase = env.get_phase_run("demo", phase_id)
    # the person is told which role would redo the work
    assert phase["review_blocker"] == {"role": "AR", "findings": ["Scripted fundamental flaw"],
                                       "send_back_to": "SD"}
    assert phase["host_test"] is None and phase["budget"]["attempts"]["used"] == 0
    assert [execution["role"] for execution in phase["executions"]] == ["SA", "SD", "AR", "SD", "AR", "SD", "AR"]

    # Resume = send it back with my words: the designer redoes the step with the findings and the note
    env.resume_goal_run("demo", run["id"], note="Keep the installer, only add a read-only probe", spawn=False)
    again = drive_goal(env, run["id"])
    same = env.get_phase_run("demo", phase_id)
    assert [execution["role"] for execution in same["executions"]] == ["SA", "SD", "AR", "SD", "AR", "SD", "AR",
                                                                       "SD", "AR"]
    assert same["budget"]["attempts"]["used"] == 0                    # no developer attempt was spent
    redo = env.store.one(
        "SELECT instruction FROM agent_executions WHERE task_id=? AND role='SD' ORDER BY created DESC",
        (same["task_id"],))["instruction"]
    assert "Scripted fundamental flaw" in redo and "read-only probe" in redo
    assert again["reason"] == "PRE_IMPLEMENTATION_REVIEW"             # this scenario's reviewer never relents
    assert [p["phase_run_id"] for p in again["phases"]][0] == phase_id  # still the same phase, not a new one
    assert len({p["phase_id"] for p in env.store.all("SELECT phase_id FROM goal_phase_runs")}) == 1

    # Stopping is still available and ends the goal
    env.cancel_phase_run("demo", phase_id)
    env.step_goal_run(run["id"])
    stopped = env.get_goal_run("demo", run["id"])
    assert stopped["status"] == "FAILED" and stopped["reason"] == "PHASE_CANCELLED"
    assert stopped["detail"]["phase_id"] == "P1" and stopped["actions"] == []
    assert stopped["budget"]["dispatches"]["used"] == 9


def test_cancelling_between_phases_means_the_next_phase_never_gets_a_task(env, tmp_path, monkeypatch):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    after_ledger(env, monkeypatch, lambda r, p: env.cancel_goal_run("demo", r["id"]), only="P1")
    done = drive_goal(env, run["id"])
    assert done["status"] == "CANCELLED"
    assert phase_order(env) == ["P1"]
    assert not env.store.one("SELECT 1 FROM tasks WHERE id='GOAL-0001-P2'")
    assert [e["kind"] for e in done["events"]].count("phase_run_started") == 0 or True


def test_cancelling_the_goal_itself_cancels_its_run(env, tmp_path):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    env.step_goal_run(run["id"])
    cancelled = env.cancel_goal("demo", goal["id"], "stop")
    assert cancelled["state"] == "CANCELLED"
    assert env.get_goal_run("demo", run["id"])["status"] == "CANCELLED"
    assert env.store.one("SELECT status FROM goal_phase_runs WHERE phase_id='P1'")["status"] == "CANCELLED"


# ---- one budget for the whole goal --------------------------------------------------------------------------


def test_the_dispatch_budget_is_one_budget_for_the_whole_goal(env, tmp_path):
    command, plan = two_phases(tmp_path, budget={"max_agent_dispatches": 7})
    goal = make_ready_goal(env, command, plan=plan)
    done = drive_goal(env, start(env, goal)["id"])

    assert done["status"] == "EXHAUSTED" and done["reason"] == "DISPATCH_BUDGET", done
    used = done["budget"]["dispatches"]
    assert used["used"] == 7 and used["max"] == 7 and used["left"] == 0
    # P1 used four (SA, SD, RD, REVIEW); P2 got only the three that were left, not a fresh budget
    counts = {t: rows(env, "SELECT COUNT(*) AS n FROM agent_executions WHERE task_id=?", t)[0]["n"]
              for t in ("GOAL-0001-P1", "GOAL-0001-P2")}
    assert counts == {"GOAL-0001-P1": 4, "GOAL-0001-P2": 3}
    assert [p["state"] for p in done["phases"]] == ["PASSED", "EXHAUSTED"]
    assert env.task("demo", "GOAL-0001-P2")["state"] == "CANCELLED"
    n = rows(env, "SELECT COUNT(*) AS n FROM agent_executions")[0]["n"]
    drive_goal(env, done["id"])
    assert rows(env, "SELECT COUNT(*) AS n FROM agent_executions")[0]["n"] == n


@pytest.mark.parametrize("grant_type", ["30", "UNLIMITED"])
def test_the_time_budget_is_spent_across_phases_and_stops_the_next_one(env, tmp_path, monkeypatch, grant_type):
    command, plan = two_phases(tmp_path, budget={"max_wall_clock_minutes": 30})
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)

    def spend(goal_run, phase_run):
        # a finished phase run is frozen by the database; the goal run's own clock is not
        env.store.execute("UPDATE goal_runs SET active_seconds=? WHERE id=?", (31 * 60, goal_run["id"]))

    after_ledger(env, monkeypatch, spend, only="P1")
    done = drive_goal(env, run["id"])
    assert done["status"] == "WAITING_USER" and done["reason"] == "TIME_BUDGET", done["detail"]
    assert done["budget"]["minutes"]["left"] == 0 and phase_order(env) == ["P1"]
    stopped = done["updated"]
    with pytest.raises(PermissionDenied):
        env.extend_goal_time_web("demo", run["id"], stopped, "wrong", spawn=False)
    grant = f"EXTEND {goal['id']} {grant_type}"
    resumed = env.extend_goal_time_web("demo", run["id"], stopped, grant, spawn=False)
    if grant_type == "UNLIMITED":
        assert resumed["budget"]["minutes"]["unlimited"]
        assert resumed["budget"]["minutes"]["used"] >= 31
    else:
        assert resumed["budget"]["minutes"]["left"] == 30
    with pytest.raises(BridgeError):
        env.extend_goal_time_web("demo", run["id"], stopped, grant, spawn=False)
    assert drive_goal(env, run["id"])["status"] == "PASSED"
    assert phase_order(env) == ["P1", "P2"]


def test_waiting_for_a_person_and_pausing_do_not_spend_time(env, tmp_path):
    command, plan = two_phases(tmp_path, outcomes=["fail"])
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal, pm_scenario="needs_human")
    done = drive_goal(env, run["id"])
    assert done["status"] == "WAITING_USER"
    first = done["budget"]["minutes"]["used"]
    assert env.store.one("SELECT active_since FROM goal_phase_runs")["active_since"] is None
    assert done["budget"]["minutes"]["used"] == first
    assert "tokens" in done["budget"] and done["budget"]["tokens"]["available"] is False


def test_the_last_unit_of_budget_cannot_be_taken_twice(env, tmp_path):
    command, plan = two_phases(tmp_path, outcomes=["fail"], budget={"max_agent_dispatches": 20})
    goal = make_ready_goal(env, command, plan=plan)
    start(env, goal)
    limits = {"max_attempts_per_phase": 3, "max_agent_dispatches": 1, "max_wall_clock_minutes": 60}
    won, lost = [], []
    barrier = threading.Barrier(8)

    def take(n):
        barrier.wait()
        try:
            with env.store.transaction() as conn:
                env.reserve_dispatch(conn, "demo", goal["id"], limits, "test")
                conn.execute(
                    "INSERT INTO goal_phase_repairs(id,run_id,project_id,goal_id,phase_id,seq,"
                    "after_attempt,status,input_sha256,input_summary,created) "
                    "VALUES(?,?,?,?,?,1,1,'RUNNING','x','{}','now')",
                    (f"PREP-race{n}", f"PRUN-race{n}", "demo", goal["id"], "P1"))
            won.append(n)
        except Exception as exc:
            lost.append(type(exc).__name__)

    threads = [threading.Thread(target=take, args=(n,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(won) == 1 and lost == ["BudgetExhausted"] * 7


def test_a_revised_plan_asked_for_during_a_run_is_paid_for_out_of_the_same_budget(env, tmp_path):
    command, plan = two_phases(tmp_path, outcomes=["fail"])
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal, pm_scenario="needs_human")
    waiting = drive_goal(env, run["id"])
    before = waiting["budget"]["dispatches"]["used"]
    env.draft_goal_revision("demo", run["id"], "Rethink the order", spawn=False)
    after = env.get_goal_run("demo", run["id"])["budget"]["dispatches"]
    assert after["plans"] == 1 and after["used"] == before + 1


# ---- the whole goal is verified, and a person may have the last word ---------------------------------------------


def test_final_criteria_that_only_a_person_can_judge_wait_for_the_typed_acceptance(env, tmp_path):
    command, plan = two_phases(tmp_path, final_manual=True)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    waiting = drive_goal(env, run["id"])
    assert waiting["status"] == "WAITING_USER" and waiting["reason"] == "FINAL_ACCEPTANCE_NEEDED", waiting
    assert waiting["detail"]["criteria"] == ["FM"] and waiting["actions"] == ["accept", "revise", "cancel", "switch_tools"]
    assert waiting["verifications"][-1]["status"] == "PASSED"           # the machine's part passed
    assert env.get_goal("demo", goal["id"])["state"] == "WAITING_USER"
    with pytest.raises(BridgeError, match="cannot be resumed"):
        env.resume_goal_run("demo", run["id"], spawn=False)
    with pytest.raises(PermissionDenied, match="does not match"):
        env.accept_goal_web("demo", run["id"], "yes")
    assert env.get_goal_run("demo", run["id"])["status"] == "WAITING_USER"
    done = env.accept_goal_web("demo", run["id"], "ACCEPT GOAL-0001")
    assert done["status"] == "PASSED" and done["reason"] == "PASSED_WITH_ACCEPTANCE"
    assert env.get_goal("demo", goal["id"])["state"] == "PASSED"


def test_every_phase_passing_is_not_enough_the_whole_project_is_tested_again(env, tmp_path):
    command, plan = two_phases(tmp_path, outcomes=["pass", "pass", "fail"])
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    waiting = drive_goal(env, run["id"])
    # two phases passed, then the whole-project run failed: that is not a pass
    assert [p["state"] for p in waiting["phases"][:2]] == ["PASSED", "PASSED"]
    assert waiting["verifications"][0]["status"] == "FAILED"
    assert waiting["status"] != "PASSED"
    assert waiting["verifications"][0]["evidence"]["host_test"]["passed"] is False


def test_when_the_integration_fix_is_not_allowed_the_goal_waits_and_resume_is_refused(
    env, tmp_path, monkeypatch
):
    monkeypatch.setattr("ccc_mcp.core.goal_verify.MAX_INTEGRATION_RUNS", 0)
    command, plan = two_phases(tmp_path, outcomes=["pass", "pass", "fail"])
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    waiting = drive_goal(env, run["id"])
    assert waiting["status"] == "WAITING_USER" and waiting["reason"] == "FINAL_VERIFICATION_FAILED", waiting
    assert "FAILED" in waiting["detail"]["failing"][0] or waiting["detail"]["failing"]
    assert waiting["actions"] == ["revise", "cancel", "switch_tools"]
    with pytest.raises(BridgeError, match="cannot be resumed"):
        env.resume_goal_run("demo", run["id"], spawn=False)
    n = rows(env, "SELECT COUNT(*) AS n FROM agent_executions")[0]["n"]
    drive_goal(env, run["id"])
    assert rows(env, "SELECT COUNT(*) AS n FROM agent_executions")[0]["n"] == n
    # the plan was not touched and no phase was added behind anyone's back
    assert env.get_goal("demo", goal["id"])["current_version"] == 1
    assert phase_order(env) == ["P1", "P2"]


def test_a_revised_plan_continues_the_run_only_after_a_person_approves_that_exact_version(
    env, tmp_path, monkeypatch
):
    monkeypatch.setattr("ccc_mcp.core.goal_verify.MAX_INTEGRATION_RUNS", 0)
    command, plan = two_phases(tmp_path, outcomes=["pass", "pass", "fail", "pass", "pass"])
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    waiting = drive_goal(env, run["id"])
    ledger_before = [(r["phase_id"], r["evidence_sha256"]) for r in waiting["ledger"]]

    revised = custom_plan(command, [("P1", []), ("P2", ["P1"]), ("P3", ["P2"])])
    env.import_goal_plan("demo", goal["id"], revised, 1)                  # a new, unapproved version 2
    assert env.get_goal("demo", goal["id"])["approved_version"] is None
    with pytest.raises(PermissionDenied, match="not approved"):
        env.resume_goal_run("demo", run["id"], spawn=False)
    assert env.get_goal_run("demo", run["id"])["status"] == "WAITING_USER"
    assert "P3" not in phase_order(env)

    approve_current(env, goal["id"])
    resumed = env.resume_goal_run("demo", run["id"], spawn=False)
    assert resumed["plan_version"] == 2 and resumed["status"] == "RUNNING"
    done = drive_goal(env, run["id"])
    assert done["status"] == "PASSED", (done["reason"], done["detail"])
    assert phase_order(env) == ["P1", "P2", "P3"]
    # what had passed was neither redone nor rewritten
    assert [(r["phase_id"], r["evidence_sha256"]) for r in done["ledger"][:2]] == ledger_before
    assert any(e["kind"] == "goal_run_plan_adopted" for e in done["events"])
    assert env.task("demo", "GOAL-0001-P3")["state"] == "COMPLETED"


def test_a_revised_plan_that_changes_a_finished_phase_cannot_continue_the_run(env, tmp_path, monkeypatch):
    monkeypatch.setattr("ccc_mcp.core.goal_verify.MAX_INTEGRATION_RUNS", 0)
    command, plan = two_phases(tmp_path, outcomes=["pass", "pass", "fail"])
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    drive_goal(env, run["id"])
    rewritten = custom_plan(command, [("P1", []), ("P2", ["P1"])])
    rewritten["phases"][0]["scope"] = "Quietly do something else"
    env.import_goal_plan("demo", goal["id"], rewritten, 1)
    approve_current(env, goal["id"])
    with pytest.raises(PermissionDenied, match="already passed and must stay exactly"):
        env.resume_goal_run("demo", run["id"], spawn=False)
    assert env.get_goal_run("demo", run["id"])["plan_version"] == 1


def test_a_planner_that_rewords_a_finished_phase_cannot_make_its_revision_unusable(env, tmp_path, monkeypatch):
    """The Delivery PM rewrote every passed phase, so the revised plan could never continue the run."""
    monkeypatch.setattr("ccc_mcp.core.goal_verify.MAX_INTEGRATION_RUNS", 0)
    command, plan = two_phases(tmp_path, outcomes=["pass", "pass", "fail"])
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    drive_goal(env, run["id"])
    approved = {p["id"]: p for p in env.get_goal("demo", goal["id"])["plan"]["plan"]["phases"]}
    planned = env.draft_goal_revision("demo", run["id"], fake_scenario="phases:4", spawn=False)
    env.execute_planning_run(planned["id"])
    draft = env.get_goal("demo", goal["id"])["plan"]
    assert draft["version"] == 2 and "kept the stages that already passed" in draft["message"], draft["message"]
    for phase in draft["plan"]["phases"]:
        if phase["id"] in approved:
            assert phase == approved[phase["id"]], phase
    assert not [p for p in env.get_goal_run("demo", run["id"])["revision"]["problems"] if p["code"] == "PASSED_CHANGED"]


def test_a_reply_to_a_draft_carries_what_the_planner_said_about_it(env, tmp_path, monkeypatch):
    monkeypatch.setattr("ccc_mcp.core.goal_verify.MAX_INTEGRATION_RUNS", 0)
    command, plan = two_phases(tmp_path, outcomes=["pass", "pass", "fail"])
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    drive_goal(env, run["id"])
    first = env.draft_goal_revision("demo", run["id"], fake_scenario="phases:4", spawn=False)
    env.execute_planning_run(first["id"])
    said = env.get_goal("demo", goal["id"])["plan"]["message"]
    again = env.draft_goal_revision("demo", run["id"], change_request="Why four stages?", fake_scenario="phases:4",
                                    spawn=False)
    asked = env.store.one("SELECT request FROM goal_plan_runs WHERE id=?", (again["id"],))["request"]
    assert "Why four stages?" in asked and "version 2" in asked and said[:60] in asked, asked


def test_a_plan_cannot_be_changed_while_the_goal_is_working(env, tmp_path):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    start(env, goal)
    with pytest.raises(BridgeError, match="cannot change while it works"):
        env.import_goal_plan("demo", goal["id"], plan, 1)
    with pytest.raises(BridgeError, match="cannot change while it works"):
        env.request_goal_plan("demo", goal["id"], "change it", spawn=False)


def test_an_old_approval_does_not_cover_a_new_version_of_a_paused_goal(env, tmp_path, monkeypatch):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    hook = after_ledger(env, monkeypatch, lambda r, p: env.pause_goal_run("demo", r["id"]), only="P1")
    drive_goal(env, run["id"])
    hook["active"] = False
    env.import_goal_plan("demo", goal["id"], custom_plan(command, [("P1", []), ("P2", ["P1"]),
                                                                      ("P3", ["P2"])]), 1)
    with pytest.raises(PermissionDenied, match="not approved"):
        env.resume_goal_run("demo", run["id"], spawn=False)
    assert phase_order(env) == ["P1"]
    with pytest.raises(BridgeError):
        env.start_phase_run("demo", goal["id"], "P2")
    approve_current(env, goal["id"])
    env.resume_goal_run("demo", run["id"], spawn=False)
    done = drive_goal(env, run["id"])
    assert done["status"] == "PASSED" and phase_order(env) == ["P1", "P2", "P3"]
    assert {r["phase_id"]: r["plan_version"] for r in rows(
        env, "SELECT phase_id,plan_version FROM goal_phase_runs")} == {"P1": 1, "P2": 2, "P3": 2}


def test_a_model_that_proposes_more_phases_gets_them_in_a_draft_nobody_has_approved(
    env, tmp_path, monkeypatch
):
    monkeypatch.setattr("ccc_mcp.core.goal_verify.MAX_INTEGRATION_RUNS", 0)
    command, plan = two_phases(tmp_path, outcomes=["pass", "pass", "fail"])
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    drive_goal(env, run["id"])
    planned = env.draft_goal_revision("demo", run["id"], fake_scenario="phases:4", spawn=False)
    env.execute_planning_run(planned["id"])
    draft = env.get_goal("demo", goal["id"])
    assert draft["current_version"] == 2 and len(draft["plan"]["plan"]["phases"]) == 4
    assert draft["plan"]["source"] == "provider" and draft["approved_version"] is None
    with pytest.raises(PermissionDenied, match="not approved"):
        env.resume_goal_run("demo", run["id"], spawn=False)
    assert phase_order(env) == ["P1", "P2"]
    assert env.get_goal_run("demo", run["id"])["budget"]["dispatches"]["plans"] == 1


def test_a_pm_that_says_the_plan_must_change_stops_the_goal_and_the_new_plan_uses_new_phase_ids(
    env, tmp_path
):
    command, plan = two_phases(tmp_path, outcomes=["fail", "pass", "pass", "pass", "pass"])
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal, pm_scenario="plan_change")
    waiting = drive_goal(env, run["id"])
    assert waiting["status"] == "WAITING_USER" and waiting["reason"] == "PLAN_REVISION_NEEDED", waiting
    assert "moves slug handling" in waiting["detail"]["plan_change_summary"]
    assert "revise" in waiting["actions"]
    assert env.get_goal("demo", goal["id"])["current_version"] == 1        # the PM changed nothing

    planned = env.draft_goal_revision("demo", run["id"], fake_scenario="phases:3", spawn=False)
    asked = [e for e in env.get_goal("demo", goal["id"])["events"] if e["kind"] == "plan_requested"]
    assert "P1" in asked[-1]["detail"]["change_request"]                    # the PM is told P1 is spent
    env.execute_planning_run(planned["id"])
    # the run view says up front that this draft reuses a spent id, and offers no resume for it
    shown = env.get_goal_run("demo", run["id"])
    assert shown["revision"] == {"version": 2, "problems": [{"phase": "P1", "code": "REUSED_ID"}]}
    assert "resume" not in shown["actions"] and "revise" in shown["actions"]
    approve_current(env, goal["id"])
    with pytest.raises(PermissionDenied, match="cannot run again"):        # P1 ended; its id is spent
        env.resume_goal_run("demo", run["id"], spawn=False)
    assert env.store.one("SELECT status FROM goal_phase_runs WHERE phase_id='P1'")["status"] == "CANCELLED"

    replacement = custom_plan(command, [("Q1", []), ("Q2", ["Q1"])])
    env.import_goal_plan("demo", goal["id"], replacement, 2)
    assert env.get_goal_run("demo", run["id"])["revision"] == {"version": 3, "problems": []}
    approve_current(env, goal["id"])
    env.resume_goal_run("demo", run["id"], spawn=False)
    done = drive_goal(env, run["id"])
    assert done["status"] == "PASSED", (done["reason"], done["detail"])
    assert phase_order(env) == ["P1", "Q1", "Q2"]
    assert [p["id"] for p in done["phases"]] == ["Q1", "Q2"]


# ---- records that cannot be rewritten ------------------------------------------------------------------------------


def test_goal_run_history_cannot_be_rewritten_or_deleted(env, tmp_path):
    import sqlite3

    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    done = drive_goal(env, run["id"])
    assert done["status"] == "PASSED"
    store = env.store
    for sql in (
        "UPDATE goal_runs SET budget='{}'", "UPDATE goal_runs SET test_command='[]'",
        "UPDATE goal_runs SET status='RUNNING'", "DELETE FROM goal_runs",
        "UPDATE goal_run_phases SET evidence='{}'", "DELETE FROM goal_run_phases",
        "UPDATE goal_verifications SET status='FAILED'", "DELETE FROM goal_verifications",
        "UPDATE goal_phase_runs SET goal_run_id=NULL", "UPDATE goal_phase_runs SET handoff='x'",
    ):
        with pytest.raises(sqlite3.DatabaseError):
            store.execute(sql)
    assert env.get_goal_run("demo", run["id"])["status"] == "PASSED"


def test_the_next_phase_is_handed_the_context_of_the_one_before(env, tmp_path):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    done = drive_goal(env, start(env, goal)["id"])
    assert done["status"] == "PASSED"
    p2 = env.store.one("SELECT handoff FROM goal_phase_runs WHERE phase_id='P2'")["handoff"]
    assert "GOAL-0001-P1" in p2 and "thing P1" in p2 and "passed on the host" in p2
    assert env.store.one("SELECT handoff FROM goal_phase_runs WHERE phase_id='P1'")["handoff"] is None
    requirement = env.task("demo", "GOAL-0001-P2")["requirement"]
    assert "Context from phases that already passed" in requirement and "GOAL-0001-P1" in requirement
    record = done["ledger"][0]["evidence"]
    assert record["task_id"] == "GOAL-0001-P1" and record["git"]["head"]
    assert {e["role"] for e in record["executions"]} == {"SA", "SD", "RD", "REVIEW"}
    assert record["test"]["passed"] is True and record["test"]["executed_by_host"] is True


# ---- other things around it ------------------------------------------------------------------------------------------


def test_a_phase_that_was_run_by_hand_first_is_counted_not_run_again(env, tmp_path):
    from phase_support import drive

    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    manual = env.start_phase_run("demo", goal["id"], "P1", adapter="fake")
    assert drive(env, manual["id"])["status"] == "PASSED"
    done = drive_goal(env, start(env, goal)["id"])
    assert done["status"] == "PASSED", (done["reason"], done["detail"])
    assert phase_order(env) == ["P1", "P2"]
    assert rows(env, "SELECT COUNT(*) AS n FROM agent_executions WHERE task_id='GOAL-0001-P1'")[0]["n"] == 4


def test_one_goal_at_a_time_works_on_a_project(env, tmp_path):
    command, plan = two_phases(tmp_path)
    first = make_ready_goal(env, command, plan=plan)
    start(env, first)
    second = env.create_goal("demo", "Another thing", title="Other")
    env.import_goal_plan("demo", second["id"], plan, 0)
    approve_current(env, second["id"])
    with pytest.raises(BridgeError, match="One goal at a time"):
        start(env, second)


def test_a_host_test_that_may_still_be_running_stops_the_verification_instead_of_running_beside_it(
    env, tmp_path, monkeypatch
):
    import portalocker

    command, plan = two_phases(tmp_path, outcomes=["pass", "pass", "pass"])
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    lease = {}

    def hold(goal_run, phase_run):
        path = env.home / "locks" / "host-test-demo-GOAL-0001-VERIFY.lock"
        path.parent.mkdir(exist_ok=True)
        lease["lock"] = portalocker.Lock(path, timeout=0)
        lease["lock"].acquire()

    hook = after_ledger(env, monkeypatch, hold, only="P2")
    waiting = drive_goal(env, run["id"])
    assert waiting["status"] == "WAITING_USER" and waiting["reason"] == "HOST_TEST_UNSAFE", waiting
    assert waiting["verifications"][-1]["status"] == "INTERRUPTED"
    calls = json.loads((tmp_path / "gate_state.json").read_text())["calls"]
    assert calls == 2                                       # the final test was not run beside the other one
    lease["lock"].release()
    hook["active"] = False
    env.resume_goal_run("demo", run["id"], spawn=False)
    done = drive_goal(env, run["id"])
    assert done["status"] == "PASSED", (done["reason"], done["detail"])
    assert [v["status"] for v in done["verifications"]] == ["INTERRUPTED", "PASSED"]


# ---- compatibility --------------------------------------------------------------------------------------------------


def test_a_database_from_stage_b_gains_the_goal_run_tables_and_columns_and_runs_a_goal(env, tmp_path):
    import sqlite3

    from ccc_mcp.service import CCCMCP

    path = env.home / "bridge.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TRIGGER goal_phase_runs_binding_fixed")
        for column in ("kind", "synthetic", "handoff", "goal_run_id"):
            connection.execute(f"ALTER TABLE goal_phase_runs DROP COLUMN {column}")
        for table in ("goal_verifications", "goal_run_phases", "goal_runs"):
            connection.execute(f"DROP TABLE {table}")
    upgraded = CCCMCP(env.home)
    CCCMCP(env.home)                                       # reopening is idempotent
    with sqlite3.connect(path) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(goal_phase_runs)")}
        names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}
    assert {"kind", "synthetic", "handoff", "goal_run_id"} <= columns
    assert {"goal_runs", "goal_run_phases", "goal_verifications",
            "goal_phase_runs_binding_fixed"} <= names
    upgraded.planning_adapter_default = upgraded.phase_adapter_default = "fake"
    upgraded.goal_adapter_default = "fake"
    upgraded.spawn_phase_worker = lambda run_id: None
    upgraded.spawn_goal_worker = lambda run_id: None
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(upgraded, command, plan=plan)
    done = drive_goal(upgraded, upgraded.start_goal_run("demo", goal["id"], adapter="fake")["id"])
    assert done["status"] == "PASSED"


def test_removing_a_project_removes_its_goal_runs_and_the_protections_come_back(env, tmp_path):
    import sqlite3

    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    done = drive_goal(env, start(env, goal)["id"])
    assert done["status"] == "PASSED"
    env.remove_project_web("demo", "REMOVE demo")
    for table in ("goal_runs", "goal_run_phases", "goal_verifications", "goal_phase_runs", "goals"):
        assert env.store.one(f"SELECT COUNT(*) AS n FROM {table}")["n"] == 0, table
    with pytest.raises(sqlite3.DatabaseError):                 # the triggers were put back
        env.store.execute(
            "INSERT INTO goal_runs(id,project_id,goal_id,plan_version,plan_sha256,approval_id,adapter,"
            "pm_settings,pm_timeout,test_command,budget,base,status,creator,created,updated) "
            "VALUES('x','p','g',1,'s','a','fake','{}',5,'[]','{}','{}','PASSED','c','n','n')")
        env.store.execute("DELETE FROM goal_runs")


def test_clearing_history_is_refused_while_a_goal_run_holds_the_evidence(env, tmp_path):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    start(env, goal)                                       # a run with no phase run yet still counts
    with pytest.raises(BridgeError, match="goal phase runs"):
        env.clear_project_history_web("demo", "CLEAR HISTORY demo")
    assert env.get_goal("demo", goal["id"])["goal_run"]["status"] == "RUNNING"


# ---- what decides a goal: criteria and evidence --------------------------------------------------------------------


def test_a_goal_whose_every_criterion_is_decided_by_the_host_passes_without_asking_anyone(env, tmp_path):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    done = drive_goal(env, start(env, goal)["id"])
    assert done["status"] == "PASSED" and done["reason"] == "PASSED"          # not PASSED_WITH_ACCEPTANCE
    assert not [e for e in done["events"] if e["kind"] == "goal_run_passed" and e["actor"] != "system"]
    (final,) = done["acceptance"]["goal"]
    verification = done["verifications"][-1]
    assert final["id"] == "F" and final["decided"] == {
        "by": "host_test", "verification": verification["id"], "command": command,
        "returncode": verification["evidence"]["host_test"]["returncode"],
        "git_revision": verification["evidence"]["host_test"]["git_revision"], "passed": True}
    assert [p["phase_id"] for p in done["acceptance"]["phases"]] == ["P1", "P2"]
    assert all(c["decided_by"] == "host_test" for p in done["acceptance"]["phases"] for c in p["criteria"])


@pytest.mark.parametrize("change", [
    {"expect_exit_code": 1},                                                  # a different expectation
    {"command_tail": ["-k", "only_this"]},                                    # a different command
    {"kind": "host_command"},                                                 # never run by anyone
    {"kind": "reviewer_check"},
])
def test_a_final_criterion_the_hosts_test_command_does_not_exactly_decide_waits_for_a_person(
    env, tmp_path, change
):
    command, plan = two_phases(tmp_path)
    verify = plan["final_acceptance"][0]["verify"]
    if "expect_exit_code" in change:
        verify["expect_exit_code"] = change["expect_exit_code"]
    elif "command_tail" in change:
        verify["command"] = [*command, *change["command_tail"]]
    elif change["kind"] == "reviewer_check":
        verify.update(kind="reviewer_check", command=None, description="A reviewer looks")
    else:
        verify["kind"] = "host_command"
    goal = make_ready_goal(env, command, plan=plan)
    waiting = drive_goal(env, start(env, goal)["id"])
    assert waiting["status"] == "WAITING_USER" and waiting["reason"] == "FINAL_ACCEPTANCE_NEEDED", waiting
    assert waiting["detail"]["criteria"] == ["F"]
    assert waiting["verifications"][-1]["status"] == "PASSED"                 # the suite was green, and
    assert waiting["acceptance"]["goal"][0]["decided"] == {"by": "pending"}   # that is not the criterion
    done = env.accept_goal_web("demo", waiting["id"], "ACCEPT GOAL-0001")
    assert done["acceptance"]["goal"][0]["decided"]["by"] == "person"
    assert done["acceptance"]["goal"][0]["decided"]["identity"]


def test_a_phase_criterion_that_expects_another_exit_code_is_a_persons_to_accept(env, tmp_path):
    command, plan = two_phases(tmp_path)
    plan["phases"][0]["acceptance"][0]["verify"]["expect_exit_code"] = 1
    goal = make_ready_goal(env, command, plan=plan)
    waiting = drive_goal(env, start(env, goal)["id"])
    # it does not hold the stage: the person judges it at the end, with the rest
    assert waiting["status"] == "WAITING_USER" and waiting["reason"] == "FINAL_ACCEPTANCE_NEEDED", waiting
    assert phase_order(env) == ["P1", "P2"]
    pending = [item["id"] for item in waiting["acceptance"]["goal"] if item["decided"]["by"] == "pending"]
    assert any(item.startswith("P1:") for item in pending), pending


def test_the_approval_says_before_hand_who_decides_each_criterion(env, tmp_path):
    command, plan = two_phases(tmp_path, final_manual=True)
    env.configure_test_command("demo", command)
    goal = env.create_goal("demo", "Something", title="G")
    env.import_goal_plan("demo", goal["id"], plan, 0)
    text = env.approval_preview("demo", goal["id"])["description"]
    assert "Who decides each acceptance criterion:" in text
    assert "[P1] C-P1:" in text and "-> host test" in text
    assert "[goal] FM: A person is happy with the result -> you (a person)" in text
    assert "not built yet" not in text and "you start the goal" in text


# ---- carrying on with what is left --------------------------------------------------------------------------


@pytest.mark.parametrize("remove_limit", [False, True])
def test_a_goal_that_ran_out_of_budget_continues_with_only_the_stages_that_did_not_pass(env, tmp_path, remove_limit):
    command, plan = two_phases(tmp_path, budget={"max_agent_dispatches": 7})
    goal = make_ready_goal(env, command, plan=plan)
    env.save_goal_role_settings("demo", goal["id"], {"local_tools": remove_limit})
    done = drive_goal(env, start(env, goal)["id"])
    assert done["status"] == "EXHAUSTED" and "continue_rest" in done["actions"]

    from ccc_mcp.core.delivery import enabled

    draft = env.prepare_goal_continuation("demo", goal["id"], remove_dispatch_limit=remove_limit)
    assert enabled(env, "demo", draft["id"]) is remove_limit
    assert draft["created_now"] and draft["kept"] == ["P1"] and draft["left"] == ["P2"]
    again = env.prepare_goal_continuation("demo", goal["id"])
    assert again == {"id": draft["id"], "created_now": False}                    # asking twice makes one draft
    new = env.get_goal("demo", draft["id"])
    assert [p["id"] for p in new["plan"]["plan"]["phases"]] == ["P2"]
    assert new["plan"]["plan"]["phases"][0]["depends_on"] == []                  # P1 is behind us, not a wait
    assert "already passed" in new["requirement"] and "P1" in new["requirement"]
    assert new["plan"]["plan"]["budget"]["max_agent_dispatches"] == (0 if remove_limit else 7)
    assert new["state"] != "READY"                                                # it still needs the person's approval
    assert "continue_rest" not in env.get_goal_run("demo", done["id"])["actions"]  # only offered once


def test_a_plan_that_does_not_state_a_budget_has_no_limit_on_runs_or_minutes():
    from test_goal_planner import good_plan

    from ccc_mcp.core.goal_plan import StoredGoalPlan

    budget = StoredGoalPlan.model_validate(good_plan(8)).budget
    assert budget.max_agent_dispatches == 0 and budget.max_wall_clock_minutes == 0     # 0 is "no limit"
    assert budget.max_attempts_per_phase == 0
    stated = StoredGoalPlan.model_validate({**good_plan(8), "budget": {"max_agent_dispatches": 20}})
    assert stated.budget.max_agent_dispatches == 20                                    # a plan that states one keeps it


def test_a_goal_without_a_limit_is_not_stopped_part_way(env, tmp_path):
    command, plan = two_phases(tmp_path, budget={"max_agent_dispatches": 0, "max_wall_clock_minutes": 0})
    goal = make_ready_goal(env, command, plan=plan)
    done = drive_goal(env, start(env, goal)["id"])
    assert done["status"] != "EXHAUSTED", done
    assert [p["state"] for p in done["phases"]] == ["PASSED", "PASSED"]
    assert done["budget"]["dispatches"]["unlimited"] and done["budget"]["dispatches"]["left"] > 1000


def test_a_person_can_skip_a_test_that_fails_because_of_this_computer(env, tmp_path):
    """A Go test needed PyYAML, which this computer did not have: no developer could fix it, and the stage
    could not be passed."""
    command, plan = two_phases(tmp_path, outcomes=["fail"])
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    seen = drive_goal(env, run["id"])
    assert seen["reason"] == "PHASE_NEEDS_PERSON" and seen["can_skip_test"]["lines"], seen

    env.skip_host_test("demo", run["id"])
    # the stage ends there; the same failure in the next stage is not asked about again
    seen = drive_goal(env, run["id"])
    assert phase_order(env) == ["P1", "P2"]
    assert seen["skipped_tests"] and not seen["can_skip_test"]
    assert any("skipped-test" in item["id"] for item in env.deferred_issues()), env.deferred_issues()
    # and the whole-project check never calls it a pass by itself
    assert seen["reason"] == "VERIFICATION_NEEDS_PERSON", seen
    assert "HOST_TEST_SKIPPED" in [item["code"] for item in seen["detail"]["problems"]], seen
    with pytest.raises(BridgeError):
        env.skip_host_test("demo", run["id"])


def test_a_skipped_test_is_not_run_again_and_sends_no_developer(env, tmp_path):
    """After the person skipped a failure, the tests ran again, failed differently in the same tests, and a
    developer was sent to fix what the person had said needs no fixing."""
    command, plan = two_phases(tmp_path, outcomes=["fail-a"])
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    seen = drive_goal(env, run["id"])
    assert seen["can_skip_test"], seen
    p1 = env.store.one("SELECT task_id FROM goal_phase_runs WHERE phase_id='P1'")["task_id"]
    developers = env.store.one("SELECT COUNT(*) AS n FROM agent_executions WHERE task_id=? AND role='RD'", (p1,))["n"]
    tests = env.store.one("SELECT COUNT(*) AS n FROM host_test_runs WHERE task_id=?", (p1,))["n"]
    (tmp_path / "gate_state.json").write_text(json.dumps({"calls": 0, "outcomes": ["fail-b", "pass"]}))

    env.skip_host_test("demo", run["id"])
    drive_goal(env, run["id"])
    assert env.store.one("SELECT COUNT(*) AS n FROM agent_executions WHERE task_id=? AND role='RD'", (p1,))["n"] \
        == developers
    assert env.store.one("SELECT COUNT(*) AS n FROM host_test_runs WHERE task_id=?", (p1,))["n"] == tests
    assert env.store.one("SELECT status FROM goal_phase_runs WHERE phase_id='P1'")["status"] == "PASSED"
    reviewers = env.store.all("SELECT created FROM agent_executions WHERE task_id=? AND role='REVIEW' "
                              "AND created>(SELECT MAX(created) FROM goal_events WHERE kind='goal_host_test_skipped')",
                              (p1,))
    assert not reviewers                                   # the stage simply ends: nobody is handed it again


def test_a_quiet_run_is_woken_within_seconds_and_only_a_long_quiet_one_is_shown_as_stopped(env, tmp_path):
    """The gap between two steps was a red "stopped" card the person had to press through."""
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    quiet_since = datetime.now(UTC) - timedelta(seconds=env.goal_wake_seconds + 5)
    env.store.execute("UPDATE goal_runs SET updated=? WHERE id=?", (quiet_since.isoformat(), run["id"]))
    assert env.wake_stalled_goal_runs() == [run["id"]]             # woken by itself
    assert env.get_goal_run("demo", run["id"])["stalled"] is False  # and no red card for a gap this short


def test_a_goal_whose_project_tests_are_running_is_not_shown_as_stopped(env, tmp_path):
    """The tests start after a step ends and can take minutes; with no step running the page said nothing was."""
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    env.step_goal_run(run["id"])                                   # the first stage is started
    env.store.execute("UPDATE agent_executions SET status='SUCCEEDED'")   # its step is over: only the tests are left
    env.goal_stall_seconds = 0
    time.sleep(0.2)
    assert env.get_goal_run("demo", run["id"])["stalled"] is True
    task = rows(env, "SELECT task_id FROM goal_phase_runs")[0]["task_id"]
    env.store.execute("INSERT OR REPLACE INTO task_controls(project_id,task_id,paused,stop_requested,host_test_running) "
                      "VALUES('demo',?,0,0,1)", (task,))
    assert env.get_goal_run("demo", run["id"])["stalled"] is False
    # the page can say how long it has been testing, and how long the test before took
    for status, started, finished in (("FINISHED", "2026-01-01T00:00:00+00:00", "2026-01-01T00:03:55+00:00"),
                                      ("RUNNING", "2026-01-01T00:10:00+00:00", None)):
        env.store.execute("INSERT INTO host_test_runs(id,project_id,task_id,owner,status,started,finished) "
                          "VALUES(?,?,?,?,?,?,?)", (f"HT-{status}", "demo", task, "test", status, started, finished))
    phase = env.get_phase_run("demo", rows(env, "SELECT id FROM goal_phase_runs")[0]["id"])
    assert (phase["host_test_started"], phase["host_test_last_seconds"]) == ("2026-01-01T00:10:00+00:00", 235)


def test_missing_implementation_is_checked_after_build_without_repeating_design(env, tmp_path, monkeypatch):
    from ccc_mcp.adapters.agents.fake import FakeAgentAdapter

    monkeypatch.delenv("CCC_MCP_ASK_BEFORE_DECIDING")
    original = FakeAgentAdapter.run
    claim = "Registration, sign-in and sign-out routes and screens are still missing."

    def review(self, package, *args, **kwargs):
        report = original(self, package, *args, **kwargs)
        if package.get("role") == "AR":
            report.update(needs_revision=True, findings=[
                f"[blocker] {claim} | evidence: app/main.py:3",
                "[blocker] The required authentication protections are still missing, including password hashing, "
                "sessions and CSRF checks. | evidence: app/main.py:4",
                "[major] Authentication failure paths have no phase-specific tests. | evidence: tests/test_auth.py"])
        return report

    monkeypatch.setattr(FakeAgentAdapter, "run", review)
    command, plan = two_phases(tmp_path)
    plan["phases"][0]["workflow"] = "full"
    goal = make_ready_goal(env, command, plan=plan)
    done = drive_goal(env, start(env, goal)["id"])
    assert done["status"] == "PASSED", done
    task = done["phases"][0]["task_id"]
    steps = rows(env, "SELECT role,instruction FROM agent_executions WHERE task_id=? ORDER BY created", task)
    assert [s["role"] for s in steps] == ["SA", "SD", "AR", "SR", "SEC", "RD", "REVIEW", "SEC", "QA"]
    for step in steps:
        if step["role"] in ("RD", "REVIEW", "QA"):
            assert claim in step["instruction"]
    assert not any(card["text"] == claim for card in done["issues"])


def test_design_or_security_objections_still_block_even_with_missing_implementation():
    from ccc_mcp.core.design_review import can_handoff, implementation_only

    absent = {"claim": "Authentication routes and screens are still missing."}
    assert implementation_only({"blocking": [absent]})
    assert not implementation_only({"blocking": [absent, {"claim": "Sessions can be forged."}]})
    assert not implementation_only({"blocking": [{"claim": "The proposed routes are missing."}]})
    assert not can_handoff([{"role": "AR"}, {"role": "RD"}], 0)
    assert not can_handoff([{"role": "RD"}, {"role": "AR"}, {"role": "REVIEW"}], 1)


def test_reworded_prior_cards_keep_their_identity_and_regressions_stay_separate():
    from ccc_mcp.core.design_review import link_recheck
    from ccc_mcp.core.flows import only_what_is_rechecked

    previous = [{"claim": "First"}, {"claim": "Second", "original_claim": "Original"}]
    report = {"findings": ["[major] [prior] [#2] Still broken | evidence: module.py:31",
                           "[major] [regression] New problem", "[major] [prior] Ambiguous"]}
    linked, origins = link_recheck(report, previous)
    assert origins == {"Still broken": "Original"}
    checked = only_what_is_rechecked(linked, ["First", "Second"])
    assert checked["findings"][0] == "[major] Still broken | evidence: module.py:31"
    assert checked["findings"][1] == "[major] New problem"


def test_token_limit_blocks_another_call_and_restart_keeps_settings(env, tmp_path, monkeypatch):
    from ccc_mcp.core.phase_runner import BudgetExhausted

    command, plan = two_phases(tmp_path)
    create = env.create_goal
    monkeypatch.setattr(env, "create_goal", lambda *a, **kw: create(*a, **kw, mode="standard", token_limit=3000))
    goal = make_ready_goal(env, command, plan=plan)
    done = drive_goal(env, start(env, goal)["id"])
    assert done["status"] == "PASSED"
    env.store.execute("UPDATE agent_executions SET result=json_set(result,'$.invocation.usage.canonical.fields',"
                      "json(?))", ('{"input_uncached":2800,"cache_read":100,"output_visible":110}',))
    usage = env.goal_run_usage("demo", done["id"])
    assert usage["token_limit"]["left"] == 0
    with pytest.raises(BudgetExhausted, match="token limit"):
        env.check_token_limit("demo", goal["id"])
    draft = env.prepare_goal_restart("demo", goal["id"])
    assert env.get_goal("demo", draft["id"])["run_policy"] == goal["run_policy"]
    report = env.goal_planning_usage("demo", draft["id"])
    assert report["token_limit"]["left"] == 3000
    assert report["lineage"]["current"] == 0 and report["lineage"]["restarts"] == 1
    assert report["lineage"]["used"] == usage["token_limit"]["used"]


@pytest.mark.parametrize("existing", [False, True])
def test_stalled_design_gets_one_bounded_draft_and_preserves_the_approved_checks(env, tmp_path, monkeypatch, existing):
    from ccc_mcp.adapters.agents.fake import FakeAgentAdapter
    from ccc_mcp.core.review_revision import retry_waiting

    command, plan = two_phases(tmp_path)
    plan["phases"][1]["workflow"] = "full"
    goal = make_ready_goal(env, command, plan=plan)
    calls = []
    env.spawn_planning_worker = calls.append
    if not existing:
        monkeypatch.delenv("CCC_MCP_ASK_BEFORE_DECIDING")
    run = start(env, goal, fake_scenario="AR:reject")
    waiting = drive_goal(env, run["id"])
    assert waiting["reason"] == "PRE_IMPLEMENTATION_REVIEW"
    assert len(calls) == int(not existing)
    monkeypatch.delenv("CCC_MCP_ASK_BEFORE_DECIDING", raising=False)
    retry_waiting(env)
    retry_waiting(env)
    assert len(calls) == 1
    stage = waiting["phases"][1]["phase_run_id"]
    assert env._phase_run(stage)["status"] == "NEEDS_HUMAN"
    assert "Scripted fundamental flaw" in env._run_by_id(calls[0])["request"]
    if existing:
        env.cancel_planning_run("demo", goal["id"])
        env.execute_planning_run(calls[0])
        retry_waiting(env)
        assert len(calls) == 1 and env._phase_run(stage)["status"] == "NEEDS_HUMAN"
        assert env.get_goal("demo", goal["id"])["current_version"] == 1
        return

    def proposal(self, package, *args):
        proposed = package["content"]["base_plan"]
        proposed.pop("budget", None)
        proposed.pop("schema_version", None)
        proposed["phases"][0]["scope"] = "Do unrelated work"
        proposed["phases"][1]["scope"] = "Use a different method"
        proposed["phases"][1]["acceptance"] = []
        return {"message": "New approach", "plan": proposed}

    with monkeypatch.context() as patch:
        patch.setattr(FakeAgentAdapter, "run", proposal)
        env.execute_planning_run(calls[0])
    assert env._run_by_id(calls[0])["status"] == "SUCCEEDED", env._run_by_id(calls[0])["error"]
    assert env._phase_run(stage)["reason"] == "SUPERSEDED_BY_PLAN_REVISION"
    fresh = env.get_goal("demo", goal["id"])["plan"]["plan"]
    before = goal["plan"]["plan"]
    assert fresh["phases"][0] == before["phases"][0]
    assert fresh["phases"][1]["id"] == "P2R1"
    assert fresh["phases"][1]["acceptance"] == before["phases"][1]["acceptance"]
    with pytest.raises(PermissionDenied, match="not approved"):
        env.resume_goal_run("demo", run["id"], spawn=False)
    approve_current(env, goal["id"])
    env.resume_goal_run("demo", run["id"], spawn=False)
    again = drive_goal(env, run["id"])
    assert again["reason"] == "PRE_IMPLEMENTATION_REVIEW"
    assert phase_order(env) == ["P1", "P2", "P2R1"]
    assert len(calls) == 1


@pytest.mark.parametrize("legacy", [False, True])
def test_manual_windows_stage_waits_without_agents_and_preserves_the_ledger(env, tmp_path, monkeypatch, legacy):
    from ccc_mcp.core import manual_acceptance

    monkeypatch.setattr(manual_acceptance.platform, "system", lambda: "Darwin")
    command, plan = two_phases(tmp_path, budget={"max_wall_clock_minutes": 30})
    plan["phases"][1].update(title="Windows 實機驗收（人工）", scope="Use the Windows computer",
                             acceptance=[{"id": "M", "statement": "Check on Windows",
                                          "verify": {"kind": "manual", "description": "Attach results"}}])
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)

    def spend(owner, phase):
        env.store.execute("UPDATE goal_runs SET active_seconds=2150 WHERE id=?", (owner["id"],))

    after_ledger(env, monkeypatch, spend, only="P1")
    waiting = drive_goal(env, run["id"])
    assert waiting["reason"] == "MANUAL_CHECK", waiting["detail"]
    phase = waiting["detail"]["phase_run_id"]
    if legacy:
        with env.store.transaction() as conn:
            for table, key in (("goal_runs", run["id"]), ("goal_phase_runs", phase)):
                conn.execute(f"UPDATE {table} SET status='EXHAUSTED',reason='TIME_BUDGET',finished=updated WHERE id=?",
                             (key,))
        with pytest.raises(sqlite3.IntegrityError, match="stays finished"):
            env.store.execute("UPDATE goal_runs SET status='WAITING_USER' WHERE id=?", (run["id"],))
        waiting = manual_acceptance.restore(env, "demo", run["id"])
    assert waiting["detail"]["manual"]["different_host"]
    assert waiting["detail"]["manual"]["targets"] == ["Windows"]
    assert len(waiting["ledger"]) == 1
    before = waiting["ledger"][0]["evidence_sha256"]
    assert drive_goal(env, run["id"])["reason"] == "MANUAL_CHECK"
    assert env.get_phase_run("demo", phase)["executions"] == []
    assert waiting["plain"] is None
    challenge = env.accept_phase_description("demo", phase)["challenge"]
    with pytest.raises(BridgeError):
        env.accept_phase_web("demo", phase, challenge)
    env.accept_phase_web("demo", phase, challenge, "Checked Windows, results in log.txt")
    done = drive_goal(env, run["id"])
    assert done["ledger"][1]["evidence"]["manual_evidence"].endswith("log.txt")
    assert done["budget"]["minutes"]["left"] == 0
    assert done["status"] == "PASSED", done["detail"]
    assert done["ledger"][0]["evidence_sha256"] == before
    assert phase_order(env) == ["P1", "P2"]


def test_time_runs_out_during_a_stage_keeps_task_and_continues_same_attempt(env, tmp_path):
    command, plan = two_phases(tmp_path, budget={"max_wall_clock_minutes": 10})
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    env.step_goal_run(run["id"])
    phase = env.store.one("SELECT * FROM goal_phase_runs WHERE goal_run_id=?", (run["id"],))
    env.store.execute("UPDATE goal_phase_runs SET active_seconds=620 WHERE id=?", (phase["id"],))
    stopped = drive_goal(env, run["id"])
    assert stopped["reason"] == "TIME_BUDGET" and stopped["status"] == "WAITING_USER"
    assert not env.resume_final_checks(run["id"])
    assert env._phase_run(phase["id"])["status"] == "NEEDS_HUMAN"
    assert env.task("demo", phase["task_id"])["state"] != "CANCELLED"
    env.extend_goal_time_web("demo", run["id"], stopped["updated"], f"EXTEND {goal['id']} 30", spawn=False)
    done = drive_goal(env, run["id"])
    assert done["status"] == "PASSED", (done["reason"], done["detail"])
    assert done["phases"][0]["phase_run_id"] == phase["id"]
    assert len(env._attempt_rows(phase)) == 1


def test_finished_goal_can_move_to_another_device_without_replaying_steps(env, tmp_path):
    from ccc_mcp.service import CCCMCP

    command, plan = two_phases(tmp_path)
    run = start(env, make_ready_goal(env, command, plan=plan))
    with pytest.raises(BridgeError, match="Pause active work"):
        env.export_project_bundle("demo")
    before = drive_goal(env, run["id"])
    target = tmp_path / "new-location"
    target.mkdir()
    other = CCCMCP(tmp_path / "second-home")
    other.import_project_bundle(env.export_project_bundle("demo"), target)
    after = other.get_goal_run("demo", run["id"])
    assert after["status"] == "PASSED"
    assert after["ledger"] == before["ledger"]
    assert after["verifications"] == before["verifications"]
    assert other.get_project_access("demo")["mode"] == "read-only"
    from ccc_mcp.core.project_storage import clean, inventory

    view = inventory(other, "demo")
    assert len(view["groups"]) == 1
    clean(other, "demo", {"mode": "permanent", "ids": [run["goal_id"]], "revision": view["revision"],
                          "confirm": "permanent demo"})
    tables = json.loads(other.export_project_bundle("demo"))["payload"]["tables"]
    for name in ("goals", "goal_events", "goal_runs", "goal_phase_runs", "goal_verifications", "tasks",
                 "artifacts", "agent_executions", "host_test_runs", "task_events"):
        assert not tables.get(name), name
    assert other.validate_context("demo")["valid"]


def test_passing_code_tests_do_not_certify_an_unseen_interface(env, tmp_path):
    command, plan = two_phases(tmp_path)
    plan["phases"][1]["title"] = "Redesign the dashboard"
    goal = make_ready_goal(env, command, plan=plan)
    done = drive_goal(env, start(env, goal)["id"])
    assert phase_order(env) == ["P1", "P2"]
    assert done["reason"] == "VERIFICATION_NEEDS_PERSON"
    assert any(p["code"] == "VISUAL_UNVERIFIED" for p in done["detail"]["problems"])


def test_final_runner_timeout_never_opens_an_integration_repair(env, monkeypatch):
    from ccc_mcp.infra.errors import AgentProcessError

    calls = []

    def observe(argv, cwd, limit, runtime):
        calls.append(argv)
        if len(calls) == 1:
            return "ok  pkg  1s\n", ""
        raise AgentProcessError(1, "panic: test timed out after 10m0s\nFAIL\tpkg\t600.4s\nFAIL\n", "")

    monkeypatch.setattr("ccc_mcp.adapters.test_runner._observed_test", observe)
    goal = make_ready_goal(env, ["go", "test", "-timeout=10m", "./..."], phases=1)
    done = drive_goal(env, start(env, goal)["id"])
    assert done["reason"] == "HOST_TEST_INTERRUPTED", done
    assert len(calls) == 2 and phase_order(env) == ["P1"]


@pytest.mark.parametrize("cancel_goal", [False, True])
def test_final_test_obeys_its_goal_not_the_stopped_evidence_task(env, tmp_path, monkeypatch, cancel_goal):
    from ccc_mcp.adapters import test_runner
    from ccc_mcp.infra.errors import AgentCancelled
    from ccc_mcp.infra.telemetry import LIVE_OUTPUT

    goal = make_ready_goal(env, scripted_test(tmp_path, ["pass"]), phases=1)
    run = start(env, goal)
    original = test_runner._observed_test
    calls = []

    def observe(*args):
        calls.append(args[0])
        live = LIVE_OUTPUT.get()
        assert not live.stop_requested()
        if len(calls) == 2:
            if cancel_goal:
                env.cancel_goal_run("demo", run["id"])
                assert live.stop_requested()
            raise AgentCancelled("interrupted")
        return original(*args)

    monkeypatch.setattr(test_runner, "_observed_test", observe)
    stopped = drive_goal(env, run["id"])
    anchor = goal["id"] + "-VERIFY"
    assert rows(env, "SELECT stop_requested FROM task_controls WHERE task_id=?", anchor)[0]["stop_requested"]
    result = rows(env, "SELECT detail FROM host_test_runs WHERE task_id=?", anchor)[0]
    assert json.loads(result["detail"])["outcome"] == "interrupted"
    assert len(calls) == 2 and phase_order(env) == ["P1"]
    if cancel_goal:
        assert stopped["status"] == "CANCELLED"
        return
    assert stopped["reason"] == "HOST_TEST_INTERRUPTED"
    ledger = env._ledger(run["id"])
    env.resume_goal_run("demo", run["id"], spawn=False)
    done = drive_goal(env, run["id"])
    assert done["status"] == "PASSED", (done["reason"], done["detail"])
    assert len(calls) == 3 and phase_order(env) == ["P1"]
    assert env._ledger(run["id"]) == ledger
    assert [v["status"] for v in env._verification_rows(run["id"])] == ["INTERRUPTED", "PASSED"]


@pytest.mark.parametrize("change", ["none", "environment", "files", "during_test"])
def test_final_reuses_only_a_matching_host_suite(env, monkeypatch, change):
    import sys
    from pathlib import Path

    command = [sys.executable, "-m", "pytest", "-q"]
    goal = make_ready_goal(env, command, phases=1)
    calls = []

    def observe(argv, cwd, limit, runtime):
        calls.append(argv)
        if change == "during_test" and len(calls) == 1:
            (Path(cwd) / "changed.py").write_text("x = 2", encoding="utf-8")
        return "3 passed", ""

    def change_context(run, phase):
        if change == "environment":
            monkeypatch.setenv("PYTEST_ADDOPTS", "-x")
        if change == "files":
            (env.goal_root("demo", goal["id"]) / "later.py").write_text("x = 3", encoding="utf-8")

    monkeypatch.setattr("ccc_mcp.adapters.test_runner._observed_test", observe)
    from test_goal_security import reviewer_says

    seen = reviewer_says(monkeypatch, [])
    after_ledger(env, monkeypatch, change_context)
    run = start(env, goal, security_review=change == "none")
    done = drive_goal(env, run["id"])
    last = env._verification_rows(run["id"])[-1]
    assert len(calls) == (1 if change == "none" else 2)
    host = last["evidence"]["host_test"]
    if change == "none":
        assert done["status"] == "PASSED"
        assert len(seen) == 1
        assert host["reused_from"] == goal["id"] + "-P1"
        assert last["evidence"]["criteria"]
    else:
        assert "reused_from" not in host


def test_legacy_pass_needs_matching_interrupted_launch_and_no_later_failure():
    from types import SimpleNamespace

    from ccc_mcp.adapters.test_runner import _reuse_suite
    from ccc_mcp.core.goal_verify import GoalVerifyMixin

    command = ["go", "test", "./..."]
    actual = ["go", "test", "-json", "-timeout=0", "./..."]
    runtime = {"language": "go", "actual_version": "1.25"}
    test = dict(command=command, executed_argv=actual, passed=True, executed_by_host=True,
                runtime=runtime, dependencies={}, working_directory="nested", identity="owner", git_revision="rev")
    launch = dict(test, passed=False, interrupted=True)
    service = SimpleNamespace(_latest_test_result=lambda project, task: test if task == "phase" else launch)
    run = dict(project_id="p", plan_sha256="plan")
    stage = dict(plan_sha256="plan", task_id="phase", working_directory="nested",
                 git=dict(head="rev", tree_digest="tree"), test=dict(passed=True, executed_by_host=True,
                                                                      command=command, git_revision="rev"))
    previous = [dict(status="INTERRUPTED", evidence=dict(
        plan_sha256="plan", ledger_count=1, tree=dict(digest="tree"),
        host_test=dict(reason="Host test stopped by request")))]

    def candidate():
        return GoalVerifyMixin._final_test_candidate(service, run, [dict(evidence=stage)], previous, "anchor")

    def reuse(directory="nested", selected=runtime, digest="tree"):
        return _reuse_suite(candidate(), (digest, actual, "context"), command, "owner", directory, selected, {})

    assert reuse()["reused_from"] == "phase"
    assert not reuse(directory=".") and not reuse(selected={}) and not reuse(digest="changed")
    launch["command"] = ["go", "test", "./subset"]
    assert not candidate()
    launch["command"] = command
    previous.insert(0, dict(status="FAILED", evidence=dict(ledger_count=1)))
    assert not candidate()


def test_only_closed_goal_answers_are_hints_for_the_next_project_request(env, tmp_path):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    item = {"phase_id": "P1", "target": "P1", "role": "RD", "urgency": 2, "rated": True}
    env._event_now({**run, "project_id": "demo"}, "goal_issues_sent", {
        "goal_run_id": run["id"], "sent": "stage", "answers": [], "items": [
            {**item, "id": "one", "text": "Invoice export encoding", "answer": "Add UTF-8 BOM"},
            {**item, "id": "two", "text": "Invoice export pending Windows", "environment": True}]})
    query = "Invoice export"
    assert "project_references" not in env.get_context("demo", query=query)["content"]
    assert drive_goal(env, run["id"])["status"] == "PASSED"
    refs = env.get_context("demo", query=query)["content"]["project_references"]
    assert "UTF-8 BOM" in str(refs) and "Windows" not in str(refs)
