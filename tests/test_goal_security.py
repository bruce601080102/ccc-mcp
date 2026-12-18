"""The security review a person can ask for at the end of a goal: a score out of 100, what each fix gives back, and
the choice to fix (developer, code reviewer, tests, review again) or to finish."""

import pytest
from phase_support import drive_goal, make_ready_goal, scripted_test
from test_goal_run import start, two_phases

from ccc_mcp.adapters.agents.fake import FakeAgentAdapter
from ccc_mcp.core.goal_security import parse_security_findings, security_band, security_score
from ccc_mcp.infra.errors import BridgeError


@pytest.fixture
def env(bridge, human, tmp_path, monkeypatch):
    bridge.planning_adapter_default = "fake"
    bridge.phase_adapter_default = "fake"
    bridge.goal_adapter_default = "fake"
    bridge.spawn_phase_worker = lambda run_id: None
    bridge.spawn_goal_worker = lambda run_id: None
    return bridge


def reviewer_says(monkeypatch, *rounds):
    """The security reviewer's findings, one list per review; the last list repeats."""
    real_run, seen = FakeAgentAdapter.run, []

    def run(self, package, instruction, cwd, timeout, cancelled):
        report = real_run(self, package, instruction, cwd, timeout, cancelled)
        if package.get("role") == "SEC":
            seen.append(instruction)
            said = rounds[min(len(seen), len(rounds)) - 1]
            if isinstance(said, Exception):
                raise said
            report["findings"] = list(said)
        return report

    monkeypatch.setattr(FakeAgentAdapter, "run", run)
    return seen


def roles_of(env, task_id):
    return [r["role"] for r in env.store.all(
        "SELECT role FROM agent_executions WHERE task_id=? ORDER BY created", (task_id,))]


def test_the_score_comes_from_fixed_weights_and_each_gain_is_what_fixing_it_gives_back():
    items = parse_security_findings([
        "[high] Token written in config | file: app/config.yml:3 | fix: read it from the environment",
        "[low] Banner shows the version | file: web/app.py:10",
        "[high] Token written in config | file: app/config.yml:3 | fix: the same problem twice counts once",
        "A note without a tag is not a problem",
    ])
    assert [item["severity"] for item in items] == ["high", "low"]
    assert items[0]["file"] == "app/config.yml:3" and items[0]["fix"] == "read it from the environment"
    score, scored = security_score(items)
    assert score == 72 and security_band(score) == "yellow"
    assert [item["gain"] for item in scored] == [25, 3]
    criticals = parse_security_findings([f"[critical] Secret number {n} | file: f{n}" for n in range(3)])
    score, scored = security_score(criticals)
    assert score == 0 and security_band(0) == "red"
    assert all(item["gain"] == 0 for item in scored)                  # one alone still leaves the score at 0
    assert security_band(100) == "green" and security_band(80) == "green" and security_band(79) == "yellow"
    assert security_band(60) == "yellow" and security_band(59) == "red"


def test_problems_found_wait_for_the_person_and_chosen_ones_are_fixed_then_scored_again(env, tmp_path, monkeypatch):
    seen = reviewer_says(
        monkeypatch,
        ["[high] Password written in the settings | file: app.py:3 | fix: read it from the environment",
         "[low] Debug mode left on | file: app.py:9"],
        ["[low] Debug mode left on | file: app.py:9"])
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal, security_review=True)
    seen_run = drive_goal(env, run["id"])
    assert seen_run["status"] == "WAITING_USER" and seen_run["reason"] == "SECURITY_REVIEW_READY", seen_run
    sec = seen_run["security"]
    assert sec["state"] == "ready" and sec["score"] == 72 and sec["band"] == "yellow"
    assert "Review only what this goal changed" in seen[0]
    high = next(item for item in sec["items"] if item["severity"] == "high")
    assert high["gain"] == 25
    with pytest.raises(BridgeError):
        env.fix_security_items("demo", run["id"], ["not-a-problem"])

    selected = env.fix_security_items("demo", run["id"], [high["id"]])
    assert [i["id"] for i in selected["security"]["items"] if i.get("progress")] == [high["id"]]
    again = drive_goal(env, run["id"])
    fix = env.store.one("SELECT task_id,status FROM goal_phase_runs WHERE phase_id='SEC-1'")
    assert fix["status"] == "PASSED"
    check = env.store.one("SELECT instruction FROM agent_executions WHERE task_id=? AND role='REVIEW'",
                          (fix["task_id"],))
    assert "This is a re-check" in check["instruction"] and "Debug mode" not in check["instruction"]
    roles = roles_of(env, fix["task_id"])
    assert roles[0] == "RD" and "REVIEW" in roles and not {"SA", "SD"} & set(roles)   # developer, then reviewer
    instruction = env.store.one("SELECT instruction FROM agent_executions WHERE task_id=? AND role='RD'",
                                (fix["task_id"],))["instruction"]
    assert "Password written in the settings" in instruction and "Debug mode" not in instruction
    from ccc_mcp.core.issue_progress import IssueProgress

    phase = env.store.one("SELECT * FROM goal_phase_runs WHERE phase_id='SEC-1'")
    updates = []
    tracker = IssueProgress(env.security_progress_cards(phase), instruction, updates.append)
    tracker.message("CCC START 1")
    tracker.message("CCC DONE 1")
    assert updates == [{"sec-" + high["id"]: "active"}, {"sec-" + high["id"]: "done"}]
    assert all("progress" not in item for item in again["security"]["items"])
    assert high["id"] in seen[1] and "reason:" in seen[1]
    assert len(seen) == 2                                                      # scored again after the fix
    assert again["reason"] == "SECURITY_REVIEW_READY" and again["security"]["score"] == 97
    assert again["security"]["band"] == "green"
    assert [h["score"] for h in again["security"]["history"]] == [72, 97]

    env.finish_security_review("demo", run["id"])
    done = drive_goal(env, run["id"])
    assert done["status"] == "PASSED", done
    assert done["security"]["state"] == "done"
    left = [item for item in env.deferred_issues() if item["id"].startswith("security-")]
    assert len(left) == 1 and "Debug mode" in left[0]["text"]                 # what was not fixed is kept


def test_nothing_found_or_a_review_that_cannot_be_done_never_holds_the_goal(env, tmp_path, monkeypatch):
    reviewer_says(monkeypatch, [])
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    done = drive_goal(env, start(env, goal, security_review=True)["id"])
    assert done["status"] == "PASSED" and done["security"]["score"] == 100, done

    reviewer_says(monkeypatch, RuntimeError("the reviewer crashed"))
    goal = make_ready_goal(env, scripted_test(tmp_path, ["pass"]))
    done = drive_goal(env, start(env, goal, security_review=True)["id"])
    assert done["status"] == "PASSED", done
    assert done["security"]["state"] == "failed"
    assert env.store.one("SELECT COUNT(*) AS n FROM agent_executions WHERE role='SEC' AND task_id=?",
                         (f"{goal['id']}-SECURITY",))["n"] == 2                 # tried twice, then gone on


def test_a_goal_without_the_review_ends_as_before_and_it_can_be_turned_on_while_running(env, tmp_path, monkeypatch):
    seen = reviewer_says(monkeypatch, ["[medium] Input is not checked | file: app.py:1"])
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    done = drive_goal(env, start(env, goal)["id"])
    assert done["status"] == "PASSED" and not seen and done["security"]["state"] == "off"

    goal = make_ready_goal(env, scripted_test(tmp_path, ["pass"]))
    run = start(env, goal)
    env.set_goal_security_review("demo", run["id"], True)
    waiting = drive_goal(env, run["id"])
    assert waiting["reason"] == "SECURITY_REVIEW_READY" and waiting["security"]["score"] == 90, waiting


def test_turning_the_review_on_at_the_last_question_runs_it_before_the_goal_can_be_accepted(env, tmp_path, monkeypatch):
    seen = reviewer_says(monkeypatch, ["[medium] Input is not checked | file: app.py:1"])
    command, plan = two_phases(tmp_path, manual_in="P1")
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    asked = drive_goal(env, run["id"])
    assert asked["reason"] == "FINAL_ACCEPTANCE_NEEDED" and asked["security"]["state"] == "off" and not seen

    env.set_goal_security_review("demo", run["id"], True)
    waiting = drive_goal(env, run["id"])
    assert seen and waiting["reason"] == "SECURITY_REVIEW_READY" and waiting["security"]["score"] == 90, waiting
    with pytest.raises(BridgeError):
        env.accept_goal_web("demo", run["id"], "ACCEPT GOAL-0001")        # the review is answered first

    env.finish_security_review("demo", run["id"])
    asked = drive_goal(env, run["id"])
    assert asked["reason"] == "FINAL_ACCEPTANCE_NEEDED", asked            # then the question comes back
    assert env.accept_goal_web("demo", run["id"], "ACCEPT GOAL-0001")["status"] == "PASSED"


def passed_goal(env, tmp_path):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = drive_goal(env, start(env, goal)["id"])
    assert run["status"] == "PASSED" and run["security"]["state"] == "off" and run["security"]["can_add"]
    return run


def read_late_review(env, run_id):
    from phase_support import run_execution

    for row in env.store.all("SELECT id FROM agent_executions WHERE status='QUEUED' ORDER BY created"):
        run_execution(env, row["id"])
    assert env.settle_late_security_reviews() == [run_id]
    return env.get_goal_run("demo", run_id)


def test_a_review_can_still_be_added_after_the_goal_passed_and_the_fixes_become_a_new_goal(env, tmp_path, monkeypatch):
    seen = reviewer_says(monkeypatch, ["[high] Password written in the settings | file: app.py:3 | fix: use the environment"])
    run = passed_goal(env, tmp_path)
    asked = env.start_late_security_review("demo", run["id"])
    assert asked["status"] == "PASSED" and asked["security"]["state"] == "running"
    with pytest.raises(BridgeError, match="already under way"):
        env.start_late_security_review("demo", run["id"])
    read = read_late_review(env, run["id"])
    assert seen and read["status"] == "PASSED"                       # the finished run is not touched
    sec = read["security"]
    assert sec["state"] == "ready" and sec["late"] and sec["score"] == 75 and sec["items"][0]["gain"] == 25
    fixed = env.fix_security_items("demo", run["id"], [sec["items"][0]["id"]])
    assert fixed["status"] == "PASSED" and fixed["security"]["state"] == "fixing"
    new = fixed["security"]["fixing"]
    assert new != run["goal_id"]
    assert env.get_goal("demo", new)["security_review"] is True       # the new goal ends with its own review
    assert "Password written in the settings" in env.store.one(
        "SELECT requirement FROM goals WHERE id=?", (new,))["requirement"]


def test_a_late_review_can_be_answered_by_putting_the_problems_on_the_list(env, tmp_path, monkeypatch):
    reviewer_says(monkeypatch, ["[medium] Input is not checked | file: app.py:1"])
    run = passed_goal(env, tmp_path)
    env.start_late_security_review("demo", run["id"])
    read = read_late_review(env, run["id"])
    done = env.finish_security_review("demo", run["id"])
    assert done["status"] == "PASSED" and done["security"]["state"] == "done"
    deferred = env.store.all("SELECT detail FROM goal_events WHERE kind='goal_issues_deferred' AND goal_id=?",
                             (run["goal_id"],))
    assert deferred and "Input is not checked" in deferred[-1]["detail"]
    assert read["security"]["score"] == 90


def test_a_late_review_cannot_be_asked_of_a_goal_that_has_not_passed(env, tmp_path):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal)
    with pytest.raises(BridgeError, match="has passed"):
        env.start_late_security_review("demo", run["id"])


def test_implicit_chatgpt_review_is_replaced_once_and_never_offers_recovery(env, tmp_path, monkeypatch):
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal, security_review=True)
    original = env._dispatch_security
    dispatched = []

    def dispatch(row):
        result = original(row)
        dispatched.append(result["execution_id"])
        if len(dispatched) == 1:
            env.store.execute("UPDATE agent_executions SET agent='chatgpt',adapter='interactive',status='RUNNING' "
                              "WHERE id=?", (dispatched[0],))
        return result

    monkeypatch.setattr(env, "_dispatch_security", dispatch)
    monkeypatch.setattr(env, "_supervisor_alive", lambda *_: False)
    monkeypatch.setattr(env, "goal_stall_seconds", -1)
    step = env.step_goal_run

    def observe(*args, **kwargs):
        result = step(*args, **kwargs)
        if result.get("waiting_for") == "security_review":
            view = env.get_goal_run("demo", run["id"])
            assert view["security"]["state"] == "running" and not view["stalled"]
        return result

    monkeypatch.setattr(env, "step_goal_run", observe)
    drive_goal(env, run["id"])
    assert len(dispatched) == 2
    assert env.store.one("SELECT status FROM agent_executions WHERE id=?", (dispatched[0],))["status"] == "CANCELLED"
    current = env.store.one("SELECT agent,status FROM agent_executions WHERE id=?", (dispatched[1],))
    assert current["agent"] in ("codex", "claude") and current["status"] == "SUCCEEDED"


def test_chatgpt_security_requires_an_explicit_goal_choice(env, monkeypatch):
    row = {"project_id": "demo", "adapter": "real", "role_overrides": "{}"}
    monkeypatch.setattr(env, "get_project_settings", lambda _: {"roles": {"SEC": {"provider": "chatgpt"}}})
    monkeypatch.setattr(env, "_tool_installed", lambda tool: tool == "claude")
    assert env._security_provider(row) == "claude"
    row["role_overrides"] = '{"SEC":"chatgpt"}'
    assert env._security_provider(row) == "chatgpt"
    assert env._security_pending(row, {"adapter": "interactive", "agent": "chatgpt", "status": "RUNNING"})


def test_security_includes_delivered_files_ignored_by_outer_git(env, monkeypatch):
    from pathlib import Path

    from ccc_mcp.core import delivery

    root = Path(env.project("demo")["root"])
    sub = root / "dependency"
    sub.mkdir()
    (sub / "installer.py").write_text("pass")
    (root / ".gitignore").write_text("dependency/\n")
    monkeypatch.setattr(delivery, "records", lambda *_: ["dependency/installer.py", "../outside", "deleted"])
    files, _ = env._goal_changed_files({"project_id": "demo", "goal_id": "GOAL-0001", "base": "{}"})
    assert files == ["dependency/installer.py"]


def test_security_rescore_links_previous_severity_and_keeps_pipes():
    old = parse_security_findings(["[medium] Original | file: a:1"])
    findings = parse_security_findings([
        "[low] Changed | detail | file: a:3",
        f"[critical] Changed | detail | file: a:3 | fix: use x | y | prior: {old[0]['id']} | reason: evidence",
        "[medium] Different | file: a:3 | prior: unknown",
    ], old)
    assert len(findings) == 2 and security_score(findings)[0] == 40
    assert findings[0]["previous_severity"] == "medium" and findings[0]["reason"] == "evidence"
    assert findings[0]["fix"] == "use x | y"
    assert "prior" not in findings[1]


def test_security_repair_uses_one_focused_followup_then_stops(env, tmp_path, monkeypatch):
    reviewer_says(monkeypatch, ["[high] First | file: a.py:1", "[low] Second | file: b.py:1"])
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal, security_review=True)
    ready = drive_goal(env, run["id"])
    items = ready["security"]["items"]
    env.fix_security_items("demo", run["id"], [i["id"] for i in items])
    original = FakeAgentAdapter.run

    def review(self, package, instruction, *args, **kwargs):
        report = original(self, package, instruction, *args, **kwargs)
        if package["role"] == "REVIEW":
            report.update(needs_revision=True, findings=[
                "[major] [prior] [#1] First remains | evidence: a.py:1",
                "[major] [prior] [#1] Same issue again | evidence: a.py:1",
                "[minor] Something unrelated | evidence: c.py:1"])
        return report

    monkeypatch.setattr(FakeAgentAdapter, "run", review)
    stopped = drive_goal(env, run["id"])
    assert stopped["status"] == "WAITING_USER"
    task = env.store.one("SELECT task_id FROM goal_phase_runs WHERE phase_id='SEC-1'")["task_id"]
    assert roles_of(env, task).count("RD") == 2
    assert len([i for i in stopped["issues"] if not i["environment"] and i["phase_id"] == "SEC-1"]) == 1


def test_inline_numbered_question_is_not_unfinished_work():
    from ccc_mcp.core.phase_runner import asks_the_person

    assert asks_the_person("請你回覆以下問題，我才能完成第 1 項：1. 要怎麼處理？")


def test_estimated_security_credit_counts_only_reported_fixes_and_respects_floor():
    from ccc_mcp.core.goal_security import estimated_score

    items = [{"points": n} for n in [50, 10, 10, 10, 3, 3, 3, 3, 3, 3]]
    assert estimated_score(items) is None
    items[0]["progress"] = "waiting"
    items[1]["progress"] = "done"
    assert estimated_score(items) == 12
    items[2]["progress"] = "done"
    assert estimated_score(items) == 22
    assert security_score(items)[0] == 2
    assert estimated_score(items + [{"points": 50}]) == 0


@pytest.mark.parametrize("legacy", [False, True])
def test_expired_development_time_allows_one_final_check_and_security_review(env, tmp_path, monkeypatch, legacy):
    from test_goal_run import after_ledger, phase_order

    seen = reviewer_says(monkeypatch, [])
    command, plan = two_phases(tmp_path, budget={"max_wall_clock_minutes": 30})
    goal = make_ready_goal(env, command, plan=plan)
    run = start(env, goal, security_review=True)
    rid = run["id"]

    def spend(owner, phase):
        env.store.execute("UPDATE goal_runs SET active_seconds=2150 WHERE id=?", (rid,))

    after_ledger(env, monkeypatch, spend, only="P2")
    if legacy:
        with monkeypatch.context() as patch:
            patch.setattr(env, "_run_verification", lambda row, plan: env._wait_for_time(row))
            stopped = drive_goal(env, rid)
        assert stopped["reason"] == "TIME_BUDGET"
        assert env.resume_final_checks(rid)
        assert not env.resume_final_checks(rid)
    done = drive_goal(env, rid)
    assert done["status"] == "PASSED", done["detail"]
    assert done["budget"]["minutes"]["left"] == 0
    assert len(seen) == len(env._verification_rows(rid)) == 1
    assert done["security"]["score"] == 100
    assert phase_order(env) == ["P1", "P2"]
    assert not env.resume_final_checks(rid)


def test_time_grant_retries_refused_first_builder_once_without_replanning(env, tmp_path, monkeypatch):
    seen = reviewer_says(monkeypatch, ["[low] Missing guard | file: app.py:1"], [])
    command, plan = two_phases(tmp_path, budget={"max_wall_clock_minutes": 30})
    goal = make_ready_goal(env, command, plan=plan)
    rid = start(env, goal, security_review=True)["id"]
    ready = drive_goal(env, rid)
    env.store.execute("UPDATE goal_runs SET active_seconds=2150 WHERE id=?", (rid,))
    env.fix_security_items("demo", rid, [ready["security"]["items"][0]["id"]])
    stopped = drive_goal(env, rid)
    assert stopped["reason"] == "TIME_BUDGET"
    phase = env._phase_run(stopped["detail"]["phase_run_id"])
    assert not roles_of(env, phase["task_id"])
    assert not env.resume_final_checks(rid)
    env.extend_goal_time_web("demo", rid, stopped["updated"], f"EXTEND {goal['id']} 30", spawn=False)
    done = drive_goal(env, rid)
    assert done["status"] == "PASSED", done["detail"]
    assert len(seen) == 2
    assert roles_of(env, phase["task_id"]).count("RD") == 1
    assert len(env._attempt_rows(phase)) == 1


def test_security_exceptions_follow_repository_across_goals_and_can_be_removed(env, tmp_path, monkeypatch):
    from ccc_mcp.core.security_exceptions import change, rules

    seen = reviewer_says(monkeypatch, ["[high] Temporary setting | file: local.py:1",
                                      "[low] Same rule | file: app.py:3"],
                         ["[low] Same rule | file: other.py:8", "[medium] Different risk | file: local.py:99",
                          "[low] Still checked | file: sub/local.py:1"])
    command, plan = two_phases(tmp_path)
    goal = make_ready_goal(env, command, plan=plan)
    rid = start(env, goal, security_review=True)["id"]
    first = drive_goal(env, rid)["security"]
    file, rule = first["items"]
    for item, scope in [(file, "file"), (rule, "rule")]:
        change(env, "demo", rid, scope=scope, key=item["id"], review_seq=first["review_seq"])
    done = drive_goal(env, rid)
    assert done["status"] == "PASSED"
    assert done["security"]["score"] == 100 and len(done["security"]["excluded"]) == 2
    second = make_ready_goal(env, command, plan=plan, title="Different goal")
    other = start(env, second, security_review=True)["id"]
    sec = drive_goal(env, other)["security"]
    assert sec["score"] == 97 and len(sec["excluded"]) == 2
    assert sec["items"][0]["file"] == "sub/local.py:1"
    with pytest.raises(BridgeError):
        env.fix_security_items("demo", other, [sec["excluded"][0]["id"]])
    with monkeypatch.context() as patch:
        patch.setattr(env, "repository_path", lambda *args: "sibling")
        assert rules(env, "demo", second["id"]) == []
    for entry in sec["exceptions"]:
        change(env, "demo", other, scope="remove", key=entry["id"])
    assert env.get_goal_run("demo", other)["security"]["score"] == 84
    assert len(seen) == 2


def test_large_security_review_keeps_every_distinct_finding():
    from ccc_mcp.core.goal_security import parse_security_findings

    findings = [f"[low] item {i} | file: file{i}.py | fix: review" for i in range(48)]
    assert len(parse_security_findings(findings)) == 48
