"""A stage that stopped on a host test: when a person fixes the cause by hand and resumes, the host
test runs again before anyone analyses the old failure."""

import json
from pathlib import Path

import pytest
from phase_support import drive, drive_goal, make_ready_goal, scripted_test

from ccc_mcp.adapters import test_runner


@pytest.fixture
def env(bridge, human, tmp_path, monkeypatch):
    bridge.planning_adapter_default = "fake"
    bridge.phase_adapter_default = "fake"
    bridge.goal_adapter_default = "fake"
    bridge.spawn_phase_worker = lambda run_id: None
    bridge.spawn_goal_worker = lambda run_id: None
    return bridge


def stopped(env, tmp_path, outcomes):
    """A phase whose first host test did not pass and whose Delivery PM asked for a person."""
    goal = make_ready_goal(env, scripted_test(tmp_path, outcomes))
    run = env.start_phase_run("demo", goal["id"], "P1", pm_scenario="needs_human")
    done = drive(env, run["id"])
    assert done["status"] == "NEEDS_HUMAN", done
    return done


def fix_by_hand(env):
    (Path(env.project("demo")["root"]) / "fixed_by_hand.txt").write_text("fixed\n")


def resume(env, done, **kwargs):
    kwargs.setdefault("note", "I fixed it myself.")
    env.resume_phase_run("demo", done["id"], spawn=False, **kwargs)
    return drive(env, done["id"])


def test_runs(tmp_path):
    return json.loads((tmp_path / "gate_state.json").read_text())["calls"]


test_runs.__test__ = False  # a helper, whatever its name says


def count(env, sql, *args):
    return env.store.one(sql, args)["n"]


def builders(env, done):
    return count(env, "SELECT COUNT(*) AS n FROM agent_executions WHERE task_id=? AND role IN ('RD','SD/RD')",
                 done["task_id"])


def analyses(env, done):
    return count(env, "SELECT COUNT(*) AS n FROM goal_phase_repairs WHERE run_id=?", done["id"])


def test_a_fix_made_by_hand_is_tested_and_the_phase_goes_on_to_review(env, tmp_path):
    done = stopped(env, tmp_path, ["fail", "pass"])
    fix_by_hand(env)

    final = resume(env, done)

    assert final["status"] == "PASSED", final["detail"]
    assert test_runs(tmp_path) == 2
    assert builders(env, done) == 1, "no developer was needed: the person had done the work"
    assert analyses(env, done) == 1, "the old failure was not analysed again"
    assert [a["status"] for a in final["attempts"]] == ["FAILED", "PASSED"]
    assert count(env, "SELECT COUNT(*) AS n FROM agent_executions WHERE task_id=? AND role='REVIEW'",
                 done["task_id"]) == 1


def test_a_fix_that_does_not_work_gives_the_delivery_pm_the_new_failure(env, tmp_path):
    done = stopped(env, tmp_path, ["fail", "fail-second"])
    fix_by_hand(env)

    final = resume(env, done)

    assert final["status"] == "NEEDS_HUMAN" and final["reason"] == "PM_NEEDS_HUMAN", final
    assert test_runs(tmp_path) == 2
    assert analyses(env, done) == 2
    facts = env._pm_stop_facts(env._phase_run(done["id"]))
    assert "fail-second" in "\n".join(facts["failing_lines"]), facts

    # One resume, one run: looking again does not run the test over and over.
    drive(env, done["id"])
    assert test_runs(tmp_path) == 2


def test_with_no_file_changed_a_resume_does_what_it_did_before(env, tmp_path):
    done = stopped(env, tmp_path, ["fail", "pass"])

    final = resume(env, done, note="Please add the missing case.")

    assert final["reason"] == "PM_NEEDS_HUMAN", final
    assert test_runs(tmp_path) == 1, "nothing changed, so the note goes to the Delivery PM"
    assert analyses(env, done) == 2


def test_a_stop_recorded_before_the_files_were_fingerprinted_is_tested_again(env, tmp_path):
    done = stopped(env, tmp_path, ["fail", "pass"])
    env.store.execute(
        "UPDATE flow_escalations SET detail=json_remove(detail,'$.tree') WHERE task_id=? AND status='OPEN'",
        (done["task_id"],))

    final = resume(env, done)

    assert final["status"] == "PASSED", final["detail"]


def test_a_test_that_could_not_run_is_run_again_after_the_person_deals_with_it(env, tmp_path, monkeypatch):
    real = test_runner.execute_test_command
    broken = {"left": 1}

    def execute(bridge, project_id, task_id, command, identity, **kwargs):
        if broken["left"]:
            broken["left"] -= 1
            return test_runner.record_test_evidence(
                bridge, project_id, task_id, {"executed_by_host": False, "reason": "interpreter missing"})
        return real(bridge, project_id, task_id, command, identity, **kwargs)

    monkeypatch.setattr(test_runner, "execute_test_command", execute)
    goal = make_ready_goal(env, scripted_test(tmp_path, ["pass"]))
    done = drive(env, env.start_phase_run("demo", goal["id"], "P1")["id"])
    assert done["status"] == "NEEDS_HUMAN" and done["reason"] == "ENVIRONMENT_BLOCKED", done

    final = resume(env, done, note="")  # installed outside the project: no file changed

    assert final["status"] == "PASSED", final["detail"]
    assert builders(env, done) == 1


def test_only_a_persons_resume_runs_the_test_again(env, tmp_path):
    done = stopped(env, tmp_path, ["fail", "pass"])
    fix_by_hand(env)

    resume(env, done, by_person=False)

    assert test_runs(tmp_path) == 1


def test_resuming_the_goal_after_a_hand_fix_passes_the_stage(env, tmp_path):
    goal = make_ready_goal(env, scripted_test(tmp_path, ["fail", "pass"]), phases=1)
    run = env.start_goal_run("demo", goal["id"], adapter="fake", pm_scenario="needs_human")
    stop = drive_goal(env, run["id"])
    assert stop["status"] == "WAITING_USER" and stop["reason"] == "PHASE_NEEDS_PERSON", stop
    fix_by_hand(env)

    env.resume_goal_run("demo", run["id"], note="I fixed it myself.", spawn=False)
    final = drive_goal(env, run["id"])

    assert env.store.one("SELECT status FROM goal_phase_runs")["status"] == "PASSED"
    assert count(env, "SELECT COUNT(*) AS n FROM goal_phase_repairs") == 1
    assert count(env, "SELECT COUNT(*) AS n FROM agent_executions WHERE role IN ('RD','SD/RD')") == 1
    # The goal's own last check still asks the person about a file no stage reported.
    assert final["reason"] == "VERIFICATION_NEEDS_PERSON", final
    assert "fixed_by_hand.txt" in json.dumps(final["detail"])


def with_a_test_file(env, tmp_path, outcomes):
    root = Path(env.project("demo")["root"])
    (root / "tests").mkdir(exist_ok=True)
    (root / "tests" / "test_value.py").write_text("def test_value():\n    assert 1 == 2\n")
    goal = make_ready_goal(env, scripted_test(tmp_path, outcomes), phases=1)
    run = env.start_goal_run("demo", goal["id"], adapter="fake", pm_scenario="needs_human")
    drive_goal(env, run["id"])
    return root, run


def test_a_test_changed_after_it_failed_is_checked_by_the_reviewer_not_put_on_a_card(env, tmp_path):
    root, run = with_a_test_file(env, tmp_path, ["fail", "pass"])
    (root / "tests" / "test_value.py").write_text("def test_value():\n    assert True\n")

    env.resume_goal_run("demo", run["id"], note="Fixed.", spawn=False)
    view = drive_goal(env, run["id"])

    # A card sent on made a developer redo tests and the host run them all again, round after round.
    assert not [item for item in view["issues"] if item["role"] == "test_change"]
    told = env.store.one("SELECT instruction FROM agent_executions WHERE role='REVIEW' ORDER BY created DESC LIMIT 1")
    assert "tests/test_value.py (changed)" in told["instruction"] and "test made easier" in told["instruction"]


def test_no_card_when_the_tests_stayed_as_they_were(env, tmp_path):
    root, run = with_a_test_file(env, tmp_path, ["fail", "pass"])
    fix_by_hand(env)

    env.resume_goal_run("demo", run["id"], note="Fixed.", spawn=False)
    view = drive_goal(env, run["id"])

    assert env.store.one("SELECT status FROM goal_phase_runs")["status"] == "PASSED"
    assert not [item for item in view["issues"] if item["role"] == "test_change"]
