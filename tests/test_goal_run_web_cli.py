"""Stage C through its operator entry points: the console's API, the CLI and the page's scripts.

Real worker processes (the goal supervisor, the phase stepper and the agent workers, all started by
the chain of wakes, nothing driven from the test) and the scripted native CLI stand behind the API
test; the other tests only need the routes' rules. EVIDENCE LEVEL: a scripted CLI, a real git project,
a real host test; no real model.
"""

import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from phase_support import BUGGY, FIXED, PHASES, install_fake_cli, plan_dict
from starlette.testclient import TestClient
from typer.testing import CliRunner

from ccc_mcp.core.goal_orchestrator import GOAL_REASONS
from ccc_mcp.core.models import AgentReport
from ccc_mcp.infra.errors import BridgeError, PermissionDenied
from ccc_mcp.interfaces.cli import app as cli_app
from ccc_mcp.interfaces.web import create_app

TOKEN = "goal-run-session-token"
STATIC = Path(__file__).parents[1] / "src/ccc_mcp/interfaces/webui_static"
PYTEST = [sys.executable, "-m", "pytest", "-q"]
FIX = {"file": "app.py", "old": 'return text.lower().replace(" ", "-")',
       "new": 'return "-".join(text.lower().split())'}


def git_repo(path):
    path.mkdir()
    (path / "app.py").write_text("def slugify(text):\n    raise NotImplementedError\n", encoding="utf-8")
    (path / "test_app.py").write_text(
        "from app import slugify\n\n\ndef test_words():\n    assert slugify('Hello World') == 'hello-world'\n\n\n"
        "def test_extra_spaces():\n    assert slugify('  A  B ') == 'a-b'\n", encoding="utf-8")
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=T", "-c", "user.email=t@example.invalid",
                                                  "commit", "-q", "-m", "init"]):
        subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)


@pytest.fixture
def client(tmp_path, human):
    app = create_app(tmp_path / "home", token=TOKEN)
    repo = tmp_path / "repo"
    git_repo(repo)
    test_client = TestClient(app, headers={"X-CCC-UI-Token": TOKEN})
    assert test_client.post("/api/projects/add", json={"path": str(repo), "id": "demo"}).status_code == 200
    return test_client


def ready(client, phases=2):
    service = client.app.state.bridge
    service.authorize_project_local("demo")
    service.configure_test_command("demo", PYTEST)
    goal = client.app.state.bridge.create_goal("demo", "Build a slug tool")
    imported = client.post(f"/api/projects/demo/goals/{goal['id']}/import",
                           json={"plan": plan_dict(PYTEST, phases), "base_version": 0})
    assert imported.status_code == 200, imported.text
    shown = client.get(f"/api/projects/demo/goals/{goal['id']}").json()
    done = client.post(f"/api/projects/demo/goals/{goal['id']}/approve", json={
        "version": shown["plan"]["version"], "sha256": shown["plan"]["sha256"],
        "confirm": f"APPROVE {goal['id']} v{shown['plan']['version']}"})
    assert done.status_code == 200, done.text
    return goal["id"]


def test_every_goal_run_route_is_behind_the_session_token(client):
    anonymous = TestClient(client.app)
    for method, path in [
        ("post", "/api/projects/demo/goals/GOAL-0001/run"),
        ("post", "/api/projects/demo/goals/GOAL-0001/restart"),
        ("post", "/api/projects/demo/goals/GOAL-0001/phases/P1/team"),
        ("get", "/api/projects/demo/goal-runs/GORUN-x"),
        ("post", "/api/projects/demo/goal-runs/GORUN-x/pause"),
        ("post", "/api/projects/demo/goal-runs/GORUN-x/resume"),
        ("post", "/api/projects/demo/goal-runs/GORUN-x/cancel"),
        ("post", "/api/projects/demo/goal-runs/GORUN-x/accept"),
        ("get", "/api/projects/demo/goal-runs/GORUN-x/accept-preview"),
        ("post", "/api/projects/demo/goal-runs/GORUN-x/revise"),
        ("post", "/api/projects/demo/goal-runs/recover"),
    ]:
        assert getattr(anonymous, method)(path).status_code == 401, (method, path)


def test_the_console_cannot_raise_a_limit_choose_a_command_or_approve_a_plan(client):
    goal = ready(client)
    start = f"/api/projects/demo/goals/{goal}/run"
    for field in ({"adapter": "fake"}, {"budget": {"max_agent_dispatches": 999}},
                  {"test_command": ["true"]}, {"operator_confirmed": True}, {"fake_scenario": "x"},
                  {"plan_version": 9}):
        response = client.post(start, json=field)
        assert response.status_code == 400, (field, response.text)
    assert client.post(start, json={"pm_provider": "chatgpt"}).status_code == 400
    assert client.get(f"/api/projects/demo/goals/{goal}").json()["goal_run"] is None
    for suffix, field in (("resume", {"operator_confirmed": True}), ("resume", {"budget": 5}),
                          ("pause", {"x": 1}), ("cancel", {"x": 1}), ("accept", {"x": 1}),
                          ("revise", {"approve": True}), ("revise", {"plan": {}})):
        assert client.post(f"/api/projects/demo/goal-runs/GORUN-nope/{suffix}", json=field).status_code == 400


def test_an_unapproved_goal_and_a_missing_authorization_are_refused_with_a_reason(client):
    goal = client.app.state.bridge.create_goal("demo", "x y z")
    refused = client.post(f"/api/projects/demo/goals/{goal['id']}/run", json={})
    assert refused.status_code >= 400 and "no plan" in refused.text
    service = client.app.state.bridge
    service.configure_test_command("demo", PYTEST)
    client.post(f"/api/projects/demo/goals/{goal['id']}/import",
                json={"plan": plan_dict(PYTEST, 2), "base_version": 0})
    refused = client.post(f"/api/projects/demo/goals/{goal['id']}/run", json={})
    assert refused.status_code >= 400 and "not approved" in refused.text
    assert service.list_tasks("demo") == []


def test_restart_copies_the_plan_and_role_settings_into_one_unapproved_draft(client):
    service = client.app.state.bridge
    goal_id = ready(client, phases=1)
    path = f"/api/projects/demo/goals/{goal_id}"
    tools = {"planner": "codex", "roles": {"RD": {"provider": "claude", "model": "sonnet", "effort": "high"}}}
    assert client.post(path + "/role-settings", json=tools).status_code == 200
    source = client.get(path).json()
    assert client.post(path + "/restart", json={}).status_code == 400
    old = service.start_goal_run("demo", goal_id, adapter="fake", spawn=False)
    assert client.post(path + "/restart", json={}).status_code == 400
    service.cancel_goal_run("demo", old["id"])
    assert client.post(path + "/restart", json={"approve": True}).status_code == 400
    response = client.post(path + "/restart", json={})
    assert response.status_code == 200, response.text
    new_id = response.json()["id"]
    assert new_id != goal_id and response.json()["created_now"] is True
    assert client.post(path + "/restart", json={}).json() == {"id": new_id, "created_now": False}
    assert client.get(path).json()["restart_draft_id"] == new_id

    new_path = f"/api/projects/demo/goals/{new_id}"
    copied = client.get(new_path).json()
    assert copied["restarted_from"]["run_id"] == old["id"]
    assert copied["title"] == source["title"] and copied["requirement"] == source["requirement"]
    assert copied["plan"]["sha256"] == source["plan"]["sha256"]
    assert copied["plan"]["teams"] == source["plan"]["teams"]
    assert {k: copied["role_settings"][k] for k in tools} == tools
    assert copied["state"] == "AWAITING_APPROVAL" and copied["approval"] is None and copied["goal_run"] is None
    assert client.post(new_path + "/run", json={}).status_code == 400
    assert service.list_tasks("demo") == []

    approved = client.post(new_path + "/approve", json={
        "version": 1, "sha256": copied["plan"]["sha256"], "confirm": f"APPROVE {new_id} v1",
    })
    assert approved.status_code == 200, approved.text
    restarted = service.start_goal_run("demo", new_id, adapter="fake", spawn=False)
    assert restarted["id"] != old["id"] and restarted["status"] == "RUNNING"
    assert service.get_goal_run("demo", old["id"])["status"] == "CANCELLED"


def test_a_phase_team_reorder_requires_approval_and_only_changes_that_phase(client, monkeypatch):
    service = client.app.state.bridge
    monkeypatch.setattr(type(service), "spawn_worker", lambda *args: None)
    monkeypatch.setattr(type(service), "spawn_goal_worker", lambda *args: None)
    goal_id = ready(client, phases=2)
    path = f"/api/projects/demo/goals/{goal_id}"
    team_path = path + "/phases/P1/team"
    source = client.get(path).json()
    before = source["role_settings"]["phase_teams"]
    roles = ["SA", "RD", "SD", "QA"]
    assert client.post(team_path, json={"base_version": 1, "steps": ["SA", "QA"]}).status_code == 400
    assert client.post(team_path, json={"base_version": 1, "steps": ["QA", "RD"]}).status_code == 400
    saved = client.post(team_path, json={"base_version": 1, "steps": roles})
    assert saved.status_code == 200, saved.text
    assert saved.json() == {"version": 2, "changed": True}
    assert client.post(team_path, json={"base_version": 1, "steps": roles}).status_code == 409
    assert client.post(team_path, json={"base_version": 2, "steps": roles}).json() == {"version": 2, "changed": False}
    current = client.get(path).json()
    assert current["role_settings"]["phase_teams"]["P2"] == before["P2"]
    assert [role["id"] for role in current["role_settings"]["phase_teams"]["P1"]] == roles
    assert current["plan"]["sha256"] != source["plan"]["sha256"]
    assert current["approved_version"] is None and current["versions"][0]["approved"] is True
    assert client.post(path + "/run", json={}).status_code == 400
    approved = client.post(path + "/approve", json={
        "version": 2, "sha256": current["plan"]["sha256"], "confirm": f"APPROVE {goal_id} v2",
    })
    assert approved.status_code == 200, approved.text
    run = service.start_goal_run("demo", goal_id, adapter="fake", spawn=False)
    service.step_goal_run(run["id"])
    flow = service._task_flow("demo", f"{goal_id}-P1")
    assert [step["role"] for step in flow["steps"]] == roles
    assert client.post(team_path, json={"base_version": 2, "steps": roles}).status_code == 400
    service.cancel_goal_run("demo", run["id"])
    successor = client.post(path + "/restart", json={}).json()["id"]
    assert client.get(f"/api/projects/demo/goals/{successor}").json()["role_settings"]["phase_teams"] == current["role_settings"]["phase_teams"]


def wait_for(client, run_id, until, timeout=240):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        seen = client.get(f"/api/projects/demo/goal-runs/{run_id}").json()
        if until(seen):
            return seen
        time.sleep(0.5)
    return seen


def test_an_assisted_goal_keeps_chatgpt_roles_and_resumes_after_each_report(client, tmp_path, monkeypatch):
    install_fake_cli(tmp_path, monkeypatch)
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    path = f"/api/projects/demo/goals/{goal}"
    settings = client.post(path + "/role-settings", json={
        "planner": "codex", "roles": {"SA": "chatgpt", "SD": "codex", "RD": "chatgpt", "REVIEW": "chatgpt"},
    })
    assert settings.status_code == 200, settings.text
    assert client.post(path + "/run", json={}).status_code == 400
    assert client.post(path + "/run", json={"allow_chatgpt": "true"}).status_code == 400
    started = client.post(path + "/run", json={"allow_chatgpt": True})
    assert started.status_code == 200, started.text
    run_id = started.json()["id"]
    previous = None
    for role in ("SA", "RD", "REVIEW"):
        waiting = wait_for(client, run_id, lambda r: (
            r["reason"] == "CHATGPT_HANDOFF" and r["chatgpt_handoff"] and
            r["chatgpt_handoff"]["execution_id"] != previous
        ) or r["status"] in ("EXHAUSTED", "FAILED", "PASSED"), timeout=25)
        assert waiting["status"] == "WAITING_USER" and waiting["reason"] == "CHATGPT_HANDOFF", waiting
        handoff = waiting["chatgpt_handoff"]
        assert handoff["role"] == role, waiting
        assert waiting["actions"] == ["cancel", "switch_tools", "automate"]   # paste it, stop, or switch
        phase = service._phase_run(waiting["phases"][0]["phase_run_id"])
        assert phase["active_since"] is None
        task_id, execution_id = handoff["task_id"], handoff["execution_id"]
        prompt = client.get(f"/api/projects/demo/tasks/{task_id}/handoff").json()
        assert prompt["execution_id"] == execution_id and execution_id in prompt["chatgpt_prompt"]
        # the prompt itself spells out how the person finds their way back, with the goal's own name
        assert ("「任務」" in prompt["chatgpt_prompt"] and "「執行」" in prompt["chatgpt_prompt"]) or (
            "click Tasks" in prompt["chatgpt_prompt"] and "Execution step" in prompt["chatgpt_prompt"]), prompt
        if role == "RD":
            root = Path(service.project("demo")["root"])
            before = hashlib.sha256((root / "app.py").read_bytes()).hexdigest()
            service.write_task_file("demo", execution_id, "app.py", FIXED, before)
        report = AgentReport(summary=f"{role} complete", next_action="Continue the phase").model_dump()
        recorded = service.submit_agent_report("demo", execution_id, report)
        assert recorded["goal_managed"] is True and recorded["status"] == "RECORDED"
        # the tool result tells ChatGPT the whole click path, not just "Execution progress"
        row = service.store.one("SELECT title,display_title FROM goals WHERE project_id='demo' AND id=?", (goal,))
        tell = recorded["tell_the_user"]
        assert (row["display_title"] or row["title"]) in tell, tell
        assert "Copy ChatGPT handoff prompt" in tell or "複製 ChatGPT 接手指令" in tell, tell
        previous = execution_id
    done = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "EXHAUSTED", "FAILED"), timeout=30)
    assert done["status"] == "PASSED", done
    assert done["chatgpt_handoff"] is None and done["verifications"][-1]["status"] == "PASSED"
    executions = service.store.all("SELECT role,agent FROM agent_executions WHERE task_id=?", (task_id,))
    assert {r["role"]: r["agent"] for r in executions} == {
        "SA": "chatgpt", "SD": "codex", "RD": "chatgpt", "REVIEW": "chatgpt",
    }


def test_a_chatgpt_designer_flagging_open_points_does_not_stop_the_phase(client, tmp_path, monkeypatch):
    install_fake_cli(tmp_path, monkeypatch)
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    path = f"/api/projects/demo/goals/{goal}"
    assert client.post(path + "/role-settings", json={
        "planner": "codex", "roles": {"SA": "codex", "SD": "chatgpt", "RD": "codex", "REVIEW": "codex"},
    }).status_code == 200
    run_id = client.post(path + "/run", json={"allow_chatgpt": True}).json()["id"]
    waiting = wait_for(client, run_id, lambda r: (
        r["reason"] == "CHATGPT_HANDOFF" and r["chatgpt_handoff"]) or r["status"] in ("FAILED", "PASSED"), timeout=40)
    assert waiting["chatgpt_handoff"]["role"] == "SD", waiting
    # the designer's report says the requirements are incomplete and asks for revision
    report = AgentReport(summary="Design drafted; the requirement text is cut off at line 347",
                         next_action="Continue with the stated assumptions", needs_revision=True).model_dump()
    recorded = service.submit_agent_report("demo", waiting["chatgpt_handoff"]["execution_id"], report)
    assert recorded["goal_managed"] is True
    task_id = waiting["chatgpt_handoff"]["task_id"]
    deadline = time.monotonic() + 60
    roles = []
    while time.monotonic() < deadline and "RD" not in roles:
        roles = [r["role"] for r in service.store.all(
            "SELECT role FROM agent_executions WHERE task_id=? ORDER BY created", (task_id,))]
        time.sleep(0.5)
    assert roles[:3] == ["SA", "SD", "RD"], roles               # the developer went on after the flagged design
    client.post(f"/api/projects/demo/goal-runs/{run_id}/cancel", json={})


def test_resuming_a_role_that_flagged_something_replies_to_that_role_and_it_redoes_its_step(
    client, tmp_path, monkeypatch
):
    install_fake_cli(tmp_path, monkeypatch)
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    path = f"/api/projects/demo/goals/{goal}"
    assert client.post(path + "/role-settings", json={
        "planner": "codex", "roles": {"SA": "codex", "SD": "codex", "RD": "chatgpt", "REVIEW": "codex"},
    }).status_code == 200
    run_id = client.post(path + "/run", json={"allow_chatgpt": True}).json()["id"]
    waiting = wait_for(client, run_id, lambda r: (
        r["reason"] == "CHATGPT_HANDOFF" and r["chatgpt_handoff"]) or r["status"] in ("FAILED", "PASSED"), timeout=40)
    first = waiting["chatgpt_handoff"]
    assert first["role"] == "RD", waiting
    # the developer cannot finish: it asks a question instead of writing code
    report = AgentReport(summary="Which config file should hold the setting?",
                         next_action="Answer, then I continue", needs_revision=True).model_dump()
    service.submit_agent_report("demo", first["execution_id"], report)
    stopped = wait_for(client, run_id, lambda r: r["reason"] == "PHASE_NEEDS_PERSON", timeout=40)
    assert stopped["reason"] == "PHASE_NEEDS_PERSON", stopped
    assert stopped["detail"]["asked_role"] == "RD" and "config file" in stopped["detail"]["said"]
    assert "resume" in stopped["actions"]
    # resuming with an answer sends it to that developer, who is asked again in ChatGPT
    answer = client.post(f"/api/projects/demo/goal-runs/{run_id}/resume", json={"note": "Use settings.toml"})
    assert answer.status_code == 200, answer.text
    again = wait_for(client, run_id, lambda r: (
        r["reason"] == "CHATGPT_HANDOFF" and r["chatgpt_handoff"]
        and r["chatgpt_handoff"]["execution_id"] != first["execution_id"]), timeout=40)
    assert again["reason"] == "CHATGPT_HANDOFF", again
    prompt = service.store.one(
        "SELECT instruction FROM agent_executions WHERE id=?", (again["chatgpt_handoff"]["execution_id"],))
    assert "Use settings.toml" in prompt["instruction"]
    client.post(f"/api/projects/demo/goal-runs/{run_id}/cancel", json={})


def test_a_designer_that_cannot_be_carried_on_with_is_asked_again_to_settle_its_own_open_points(
    client, tmp_path, monkeypatch
):
    install_fake_cli(tmp_path, monkeypatch)
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    path = f"/api/projects/demo/goals/{goal}"
    assert client.post(path + "/role-settings", json={
        "planner": "codex", "roles": {"SA": "codex", "SD": "chatgpt", "RD": "codex", "REVIEW": "codex"},
    }).status_code == 200
    run_id = client.post(path + "/run", json={"allow_chatgpt": True}).json()["id"]
    waiting = wait_for(client, run_id, lambda r: (
        r["reason"] == "CHATGPT_HANDOFF" and r["chatgpt_handoff"]) or r["status"] in ("FAILED", "PASSED"), timeout=40)
    first = waiting["chatgpt_handoff"]
    assert first["role"] == "SD", waiting
    # flagged, and too thin to carry on with (no next action), so it genuinely stops for the person
    report = AgentReport(summary="Requirements cut off", next_action="", needs_revision=True).model_dump()
    service.submit_agent_report("demo", first["execution_id"], report)
    stopped = wait_for(client, run_id, lambda r: r["reason"] == "PHASE_NEEDS_PERSON", timeout=40)
    assert stopped["reason"] == "PHASE_NEEDS_PERSON", stopped
    assert stopped["detail"]["asked_role"] == "SD"
    # resuming with nothing to add tries to carry on, finds it cannot, and asks the designer to settle it itself
    assert client.post(f"/api/projects/demo/goal-runs/{run_id}/resume", json={}).status_code == 200
    again = wait_for(client, run_id, lambda r: (
        r["reason"] == "CHATGPT_HANDOFF" and r["chatgpt_handoff"]
        and r["chatgpt_handoff"]["execution_id"] != first["execution_id"]), timeout=40)
    assert again["reason"] == "CHATGPT_HANDOFF", again
    instruction = service.store.one(
        "SELECT instruction FROM agent_executions WHERE id=?", (again["chatgpt_handoff"]["execution_id"],))["instruction"]
    assert "Do not stop for missing information" in instruction
    client.post(f"/api/projects/demo/goal-runs/{run_id}/cancel", json={})


def test_the_console_runs_a_whole_goal_through_real_workers_and_a_reopened_page_shows_the_same(
    client, tmp_path, monkeypatch
):
    _, log = install_fake_cli(tmp_path, monkeypatch, phases=PHASES, pm_fix=FIX)
    service = client.app.state.bridge
    providers = {"SA": "codex", "SD": "claude", "RD": "codex", "REVIEW": "codex"}
    for role in providers:
        service.configure_role("demo", role, "chatgpt")
    goal = ready(client)
    path = f"/api/projects/demo/goals/{goal}"
    assert client.post(path + "/run", json={}).status_code == 400
    overrides = {**providers,
                 "SD": {"provider": "claude", "model": "sonnet", "effort": "medium"},
                 "RD": {"provider": "codex", "model": "test-codex-model", "effort": "high"}}
    planner = {"provider": "codex", "model": "test-planning-model", "effort": "low"}
    settings = client.post(path + "/role-settings", json={"planner": planner, "roles": overrides})
    assert settings.status_code == 200, settings.text
    assert {role["provider"] for role in settings.json()["workflows"][0]["roles"]} == {"chatgpt"}
    started = client.post(path + "/run", json={})
    assert started.status_code == 200, started.text
    run = started.json()
    assert run["status"] == "RUNNING" and run["already_started"] is False

    seen = wait_for(client, run["id"], lambda r: r["status"] not in ("RUNNING", "VERIFYING"))
    assert seen["status"] == "PASSED", (seen["status"], seen["reason"], seen["detail"])
    assert [p["state"] for p in seen["phases"]] == ["PASSED", "PASSED"]
    assert [r["phase_id"] for r in seen["ledger"]] == ["P1", "P2"]
    for phase in seen["phases"]:
        used = service.store.all(
            "SELECT role,agent FROM agent_executions WHERE project_id=? AND task_id=?",
            ("demo", phase["task_id"]),
        )
        assert {row["role"]: row["agent"] for row in used} == providers
    assert {service.get_project_settings("demo")["roles"][role]["provider"]
            for role in providers} == {"chatgpt"}
    assert client.post(path + "/role-settings", json={"roles": {"RD": "claude"}}).status_code == 400
    assert seen["verifications"][-1]["status"] == "PASSED"
    calls = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
    assert seen["budget"]["dispatches"]["used"] == len(calls)
    design = [call["argv"] for call in calls if call["role"] == "SD"]
    development = [call["argv"] for call in calls if call["role"] == "RD"]
    repairs = [call["argv"] for call in calls if call["schema"] == "goal_repair"]
    assert design and all("sonnet" in argv and argv[argv.index("--effort") + 1] == "medium" for argv in design)
    assert development and all("test-codex-model" in argv and "model_reasoning_effort=high" in argv
                               for argv in development)
    assert repairs and all("test-planning-model" in argv and "model_reasoning_effort=low" in argv
                           for argv in repairs)

    # the browser was closed and opened again: another app object over the same home shows the same
    reopened = TestClient(create_app(client.app.state.bridge.home, token=TOKEN),
                          headers={"X-CCC-UI-Token": TOKEN})
    again = reopened.get(f"/api/projects/demo/goals/{goal}").json()
    assert again["state"] == "PASSED" and again["goal_run"]["id"] == run["id"]
    assert again["goal_run"]["verifications"] == seen["verifications"]
    assert [r["phase_id"] for r in again["phase_runs"]] == ["P1", "P2"]
    assert again["phase_runs"][1]["goal_run_id"] == run["id"]
    # nothing was committed or pushed
    out = subprocess.run(["git", "-C", str(client.app.state.bridge.project("demo")["root"]), "log",
                          "--oneline"], capture_output=True, text=True, check=True).stdout.splitlines()
    assert len(out) == 1
    assert client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["already_started"] is True
    assert FIXED and BUGGY


def test_the_console_can_pause_resume_and_stop_a_goal_run(client, tmp_path, monkeypatch):
    install_fake_cli(tmp_path, monkeypatch, phases=PHASES, pm_fix=FIX, sleep={"SA": 3})
    goal = ready(client)
    run = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()
    paused = client.post(f"/api/projects/demo/goal-runs/{run['id']}/pause", json={"reason": "wait"})
    assert paused.status_code == 200 and paused.json()["status"] == "PAUSED"
    time.sleep(5)
    assert client.get(f"/api/projects/demo/goal-runs/{run['id']}").json()["status"] == "PAUSED"
    resumed = client.post(f"/api/projects/demo/goal-runs/{run['id']}/resume", json={})
    assert resumed.status_code == 200 and resumed.json()["status"] == "RUNNING"
    assert client.post(f"/api/projects/demo/goal-runs/{run['id']}/resume", json={}).status_code >= 400
    stopped = client.post(f"/api/projects/demo/goal-runs/{run['id']}/cancel", json={"reason": "enough"})
    assert stopped.json()["status"] == "CANCELLED"
    time.sleep(4)
    final = client.get(f"/api/projects/demo/goal-runs/{run['id']}").json()
    assert final["status"] == "CANCELLED"
    assert client.app.state.bridge.store.one(
        "SELECT COUNT(*) AS n FROM agent_executions WHERE status IN ('QUEUED','RUNNING')")["n"] == 0
    assert client.get(f"/api/projects/demo/goals/{goal}").json()["state"] == "CANCELLED"


def test_pausing_the_moment_a_developer_step_ends_and_resuming_still_finishes_by_itself(
    client, tmp_path, monkeypatch
):
    """Found in a real browser run: the step that finishes while the goal is paused had its hand-over
    done on resume, but nobody looked at what that hand-over left behind (a failed host test waiting to
    be analysed) until a watchdog woke the run a minute later. With real worker processes and no
    watchdog, resuming must carry the goal all the way to PASSED."""
    install_fake_cli(tmp_path, monkeypatch, phases=PHASES, pm_fix=FIX, sleep={"RD": 3})
    goal = ready(client)
    service = client.app.state.bridge
    run = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline and not service.store.one(
        "SELECT 1 FROM agent_executions WHERE role='RD' AND status='SUCCEEDED'"
    ):
        time.sleep(0.02)
    assert client.post(f"/api/projects/demo/goal-runs/{run['id']}/pause", json={}).status_code == 200
    time.sleep(4)
    assert client.post(f"/api/projects/demo/goal-runs/{run['id']}/resume", json={}).status_code == 200
    seen = wait_for(client, run["id"], lambda r: r["status"] not in ("RUNNING", "VERIFYING"), timeout=150)
    assert seen["status"] == "PASSED", (seen["status"], seen["reason"], seen["detail"])


def test_accepting_the_final_result_needs_the_typed_phrase(client, tmp_path, monkeypatch):
    install_fake_cli(tmp_path, monkeypatch, phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    service.authorize_project_local("demo")
    service.configure_test_command("demo", PYTEST)
    plan = plan_dict(PYTEST, 1)
    plan["final_acceptance"].append({"id": "FM", "statement": "A person is happy",
                                     "verify": {"kind": "manual", "description": "Look"}})
    goal = client.app.state.bridge.create_goal("demo", "Build a slug tool")["id"]
    client.post(f"/api/projects/demo/goals/{goal}/import", json={"plan": plan, "base_version": 0})
    shown = client.get(f"/api/projects/demo/goals/{goal}").json()
    client.post(f"/api/projects/demo/goals/{goal}/approve", json={
        "version": 1, "sha256": shown["plan"]["sha256"], "confirm": f"APPROVE {goal} v1"})
    run = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()
    seen = wait_for(client, run["id"], lambda r: r["status"] not in ("RUNNING", "VERIFYING"))
    assert seen["status"] == "WAITING_USER" and seen["reason"] == "FINAL_ACCEPTANCE_NEEDED", seen["detail"]
    preview = client.get(f"/api/projects/demo/goal-runs/{run['id']}/accept-preview").json()
    assert preview["challenge"] == f"ACCEPT {goal}" and preview["criteria"][0]["id"] == "FM" and preview["changed_since"] is None
    assert client.post(f"/api/projects/demo/goal-runs/{run['id']}/accept", json={"confirm": "yes"}
                       ).status_code >= 400
    assert client.get(f"/api/projects/demo/goal-runs/{run['id']}").json()["status"] == "WAITING_USER"
    # a file edited by hand after the check is said before accepting, never a wall, and is written to the history
    root = Path(service.project("demo")["root"])
    (root / "notes_after_check.py").write_text("VALUE = 1\n", encoding="utf-8")
    again = client.get(f"/api/projects/demo/goal-runs/{run['id']}/accept-preview").json()
    assert again["changed_since"] == ["notes_after_check.py"] and "you may still accept" in again["description"], again
    right = client.post(f"/api/projects/demo/goal-runs/{run['id']}/accept",
                        json={"confirm": preview["challenge"]})
    assert right.status_code == 200 and right.json()["status"] == "PASSED", right.text
    passed = service.store.one("SELECT detail FROM goal_events WHERE kind='goal_run_passed'")["detail"]
    assert json.loads(passed)["detail"]["changed_after_verification"] == ["notes_after_check.py"], passed


# the CLI -----------------------------------------------------------------------------------------------------


def test_the_cli_refuses_to_start_what_is_not_approved_and_names_the_reason(tmp_path, human):
    repo = tmp_path / "repo"
    git_repo(repo)
    runner = CliRunner()
    home = tmp_path / "home"
    base = ["--home", str(home), "--project", "demo"]
    assert runner.invoke(cli_app, ["--home", str(home), "project", "add", str(repo), "--id", "demo"]).exit_code == 0
    assert runner.invoke(cli_app, [*base, "goal", "create", "x y z"]).exit_code == 0
    refused = runner.invoke(cli_app, [*base, "goal", "run", "GOAL-0001"])
    assert refused.exit_code != 0 and "no plan" in (str(refused.exception) + refused.output)
    missing = runner.invoke(cli_app, [*base, "goal", "run-show", "GORUN-nope"])
    assert missing.exit_code != 0 and "not found" in (str(missing.exception) + missing.output)
    for command in ("run-pause", "run-resume", "run-cancel", "run-accept", "run-revise"):
        assert runner.invoke(cli_app, [*base, "goal", command, "GORUN-nope"]).exit_code != 0


def test_the_cli_runs_a_whole_goal_and_shows_it(tmp_path, human, monkeypatch):
    install_fake_cli(tmp_path, monkeypatch, phases=PHASES, pm_fix=FIX)
    repo = tmp_path / "repo"
    git_repo(repo)
    runner = CliRunner()
    home = tmp_path / "home"
    base = ["--home", str(home), "--project", "demo"]

    def run(*args):
        result = runner.invoke(cli_app, [*base, *args])
        assert result.exit_code == 0, (result.output, result.exception)
        return json.loads(result.stdout)

    assert runner.invoke(cli_app, ["--home", str(home), "project", "add", str(repo), "--id", "demo"]).exit_code == 0
    from ccc_mcp.service import CCCMCP

    service = CCCMCP(home)
    service.authorize_project_local("demo")
    service.configure_test_command("demo", PYTEST)
    goal = run("goal", "create", "Build a slug tool")
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(plan_dict(PYTEST, 2)), encoding="utf-8")
    run("goal", "import", goal["id"], "--file", str(plan_file), "--base-version", "0")
    run("goal", "approve", goal["id"])

    done = run("goal", "run", goal["id"], "--wait", "--timeout", "240")
    assert done["status"] == "PASSED", (done["status"], done["reason"], done["detail"])
    shown = run("goal", "run-show", done["id"])
    assert [p["state"] for p in shown["phases"]] == ["PASSED", "PASSED"]
    again = run("goal", "run", goal["id"])
    assert again["id"] == done["id"] and again["already_started"] is True
    assert run("goal", "show", goal["id"])["state"] == "PASSED"
    assert run("goal", "run-recover") == []


# the page --------------------------------------------------------------------------------------------------


I18N = (STATIC / "i18n.js").read_text(encoding="utf-8")
GOALRUN_JS = (STATIC / "goalrun.js").read_text(encoding="utf-8")
GOALS_JS = (STATIC / "goals.js").read_text(encoding="utf-8")


def zh_keys():
    start = I18N.index("const zh = {")
    block = I18N[start:I18N.index("\n  };\n", start)]
    return {m.group(1) for m in re.finditer(r'"((?:[^"\\]|\\.)*)"\s*:\s*"', block)}


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_goal_run_script_parses_and_loads_before_the_goal_page():
    assert subprocess.run(["node", "--check", str(STATIC / "goalrun.js")], capture_output=True,
                          check=False).returncode == 0
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    assert page.index("phases.js") < page.index("goalrun.js") < page.index("goals.js") < page.index("app.js")


def test_every_sentence_the_goal_run_panel_shows_has_a_traditional_chinese_entry():
    literals = {m.group(1) for m in re.finditer(r'"((?:[^"\\]|\\.)*)"', GOALRUN_JS)}
    shown = {text for text in literals if re.fullmatch(r"[A-Z][A-Za-z0-9 ,.'’()\-:?]+", text)}
    ignore = {"RUNNING", "VERIFYING", "WAITING_USER", "PAUSED", "PASSED", "EXHAUSTED", "FAILED",
              "CANCELLED", "READY", "BLOCKED", "STARTING", "NEEDS_HUMAN", "AWAITING_ACCEPTANCE",
              "INTEGRATION", "INTERRUPTED", "NEEDS_PERSON", "POST", "TREE_CHANGED", "RD"}
    assert not sorted(shown - ignore - zh_keys())
    called = set(re.findall(r'(?:\bT|UI\.translate)\("((?:[^"\\]|\\.)*)"\)', GOALRUN_JS))
    assert not sorted(called - zh_keys())
    for key in re.findall(r'(?:title|body|confirmLabel): "((?:[^"\\]|\\.)*)"', GOALRUN_JS + GOALS_JS):
        assert key in zh_keys(), key


def test_every_next_step_sentence_of_a_goal_has_a_traditional_chinese_entry():
    from ccc_mcp.core.goals import _NEXT

    assert not [text for text in _NEXT.values() if text not in zh_keys()]


def test_every_reason_a_goal_run_can_stop_for_has_a_traditional_chinese_sentence():
    assert not [message for message, _ in GOAL_REASONS.values() if message not in zh_keys()]


def test_the_goal_run_panel_never_puts_server_text_into_markup_unescaped():
    assert ".innerHTML" not in GOALRUN_JS and "insertAdjacentHTML" not in GOALRUN_JS
    bare = re.findall(
        r"\$\{\s*(?:run|phase|v|e|d|c|p|r|goal|host|l|b|info)"
        r"(?:\.[A-Za-z_]+|\[[^\]]+\])+\s*\}", GOALRUN_JS)
    assert not bare, bare


def test_start_problems_name_what_would_stop_the_run_before_the_button_is_pressed(client, monkeypatch):
    from ccc_mcp.core.goals import GoalHub

    monkeypatch.setattr(GoalHub, "_tool_installed", staticmethod(lambda provider: provider != "codex"))
    service = client.app.state.bridge
    service.configure_role("demo", "SA", "chatgpt")
    goal = ready(client)
    path = f"/api/projects/demo/goals/{goal}"

    def problems():
        settings = client.get(path).json()["role_settings"]
        return settings["tools"], settings["start_problems"]

    tools, found = problems()
    assert tools == {"codex": False, "claude": True}
    assert {"code": "planner_chatgpt"} in found           # the Delivery PM cannot be ChatGPT

    # the planner fix is one call; a role that still uses the missing tool is named by its id
    assert client.post(path + "/role-settings", json={"planner": "claude", "roles": {"RD": "codex"}}).status_code == 200
    _, found = problems()
    assert {"code": "role_tool_missing", "tool": "codex", "role": "RD"} in found
    assert all(item["code"] != "planner_chatgpt" for item in found)

    # choosing an installed tool, or ChatGPT (a hand-over), clears it
    assert client.post(path + "/role-settings", json={"roles": {"RD": "claude"}}).status_code == 200
    _, found = problems()
    assert not [item for item in found if item["code"] == "role_tool_missing" and item["role"] == "RD"]
    assert client.post(path + "/role-settings", json={"roles": {"RD": "chatgpt"}}).status_code == 200
    assert not [item for item in problems()[1] if item["code"] == "role_tool_missing" and item["role"] == "RD"]


def test_a_fake_adapter_reports_no_start_problems_and_every_tool_as_installed(client, monkeypatch):
    from ccc_mcp.core.goals import GoalHub

    monkeypatch.setattr(GoalHub, "_tool_installed", staticmethod(lambda provider: False))
    client.app.state.bridge.goal_adapter_default = "fake"
    goal = ready(client)
    settings = client.get(f"/api/projects/demo/goals/{goal}").json()["role_settings"]
    assert settings["tools"] == {"codex": True, "claude": True} and settings["start_problems"] == []


@pytest.mark.parametrize("stop_at", ["SA", "RD", "REVIEW"])
def test_switching_to_automatic_finishes_the_goal_without_any_more_pasting(client, tmp_path, monkeypatch, stop_at):
    install_fake_cli(tmp_path, monkeypatch, phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    path = f"/api/projects/demo/goals/{goal}"
    assert client.post(path + "/role-settings", json={
        "planner": "codex", "roles": {"SA": "codex", "SD": "codex", "RD": "codex", "REVIEW": "codex",
                                      stop_at: "chatgpt"},
    }).status_code == 200
    run_id = client.post(path + "/run", json={"allow_chatgpt": True}).json()["id"]
    waiting = wait_for(client, run_id, lambda r: (
        r["reason"] == "CHATGPT_HANDOFF" and r["chatgpt_handoff"]) or r["status"] in ("FAILED", "PASSED"), timeout=60)
    assert waiting["chatgpt_handoff"]["role"] == stop_at, waiting
    assert "automate" in waiting["actions"]
    task_id = waiting["chatgpt_handoff"]["task_id"]
    base = f"/api/projects/demo/goal-runs/{run_id}"
    assert client.post(base + "/automate", json={"tool": "chatgpt"}).status_code == 400
    assert client.post(base + "/automate", json={"tool": "codex", "effort": "extreme"}).status_code == 400
    assert client.post(base + "/automate", json={"tool": "codex", "model": "--yolo"}).status_code == 400
    # a chosen model and thinking level go to the roles that switch (one case is enough to show it)
    chosen = {"model": "gpt-test-model", "effort": "high"} if stop_at == "RD" else {}
    switched = client.post(base + "/automate", json={"tool": "codex", **chosen})
    assert switched.status_code == 200, switched.text

    done = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "EXHAUSTED", "FAILED") or (
        r["status"] == "WAITING_USER" and r["reason"] != "CHATGPT_HANDOFF"), timeout=90)
    assert done["status"] == "PASSED", done
    assert "automate" not in done["actions"]
    executions = service.store.all("SELECT role,agent,status,error FROM agent_executions WHERE task_id=? ORDER BY created",
                                   (task_id,))
    # the step that was waiting for ChatGPT was handed over, not left behind, and codex did it
    replaced = [e for e in executions if (e["error"] or "").startswith("Switched to codex")]
    assert [e["role"] for e in replaced] == [stop_at]
    assert {e["role"] for e in executions if e["agent"] == "codex" and e["status"] == "SUCCEEDED"} >= {stop_at}
    assert not [e for e in executions if e["agent"] == "chatgpt" and e["status"] == "SUCCEEDED"]
    events = [e["kind"] for e in service.store.all("SELECT kind FROM goal_events WHERE goal_id=?", (goal,))]
    assert "goal_run_automated" in events
    if chosen:
        ran = service.store.all("SELECT options FROM agent_executions WHERE task_id=? AND role='RD' AND agent='codex'",
                                (task_id,))
        import json
        options = json.loads(ran[-1]["options"])["agent_settings"]
        assert (options.get("model"), options.get("effort")) == ("gpt-test-model", "high"), options


def _stop_at_chatgpt(client, goal, roles):
    path = f"/api/projects/demo/goals/{goal}"
    tools = {"SA": "codex", "SD": "codex", "RD": "codex", "REVIEW": "codex", **roles}
    assert client.post(path + "/role-settings", json={"planner": "codex", "roles": tools}).status_code == 200
    run_id = client.post(path + "/run", json={"allow_chatgpt": True}).json()["id"]
    waiting = wait_for(client, run_id, lambda r: (
        r["reason"] == "CHATGPT_HANDOFF" and r["chatgpt_handoff"]) or r["status"] in ("FAILED", "PASSED"), timeout=60)
    assert waiting["reason"] == "CHATGPT_HANDOFF", waiting
    return run_id, waiting


def test_switching_only_this_stage_leaves_the_later_stages_to_chatgpt(client, tmp_path, monkeypatch):
    install_fake_cli(tmp_path, monkeypatch, phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=2)
    run_id, waiting = _stop_at_chatgpt(client, goal, {"RD": "chatgpt"})
    assert [(r["id"], r["this_stage"]) for r in waiting["chatgpt_roles"]] == [("RD", True)]
    base = f"/api/projects/demo/goal-runs/{run_id}"
    switched = client.post(base + "/automate", json={"tool": "codex", "scope": "stage"})
    assert switched.status_code == 200, switched.text

    again = wait_for(client, run_id, lambda r: r["status"] in ("FAILED", "PASSED", "EXHAUSTED") or (
        r["reason"] == "CHATGPT_HANDOFF" and r["chatgpt_handoff"] and r["chatgpt_handoff"]["phase_id"] == "P2"
    ) or (r["status"] == "WAITING_USER" and r["reason"] != "CHATGPT_HANDOFF"), timeout=90)
    # stage 1 finished without a paste; stage 2 is ChatGPT's again, and can be switched again
    assert again["reason"] == "CHATGPT_HANDOFF" and again["chatgpt_handoff"]["phase_id"] == "P2", again
    assert "automate" in again["actions"]
    row = service.store.one("SELECT allow_chatgpt,role_overrides FROM goal_runs WHERE id=?", (run_id,))
    assert row["allow_chatgpt"] == "yes" and '"chatgpt"' in row["role_overrides"]    # the run itself is unchanged
    client.post(base + "/cancel", json={})


def test_a_mixed_switch_gives_each_role_its_own_tool(client, tmp_path, monkeypatch):
    install_fake_cli(tmp_path, monkeypatch, phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    run_id, waiting = _stop_at_chatgpt(client, goal, {"RD": "chatgpt", "REVIEW": "chatgpt"})
    task_id = waiting["chatgpt_handoff"]["task_id"]
    base = f"/api/projects/demo/goal-runs/{run_id}"
    codex, claude = {"provider": "codex"}, {"provider": "claude", "effort": "high"}
    for bad in ({"RD": codex}, {"RD": codex, "REVIEW": claude, "SA": codex},          # one missing, one extra
                {"RD": codex, "REVIEW": {"provider": "chatgpt"}}, {"RD": "codex", "REVIEW": claude}):
        assert client.post(base + "/automate", json={"tool": "mixed", "roles": bad}).status_code == 400, bad
    assert client.post(base + "/automate", json={"tool": "codex", "scope": "week"}).status_code == 400
    switched = client.post(base + "/automate", json={"tool": "mixed", "roles": {"RD": codex, "REVIEW": claude}})
    assert switched.status_code == 200, switched.text

    done = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "EXHAUSTED", "FAILED") or (
        r["status"] == "WAITING_USER" and r["reason"] != "CHATGPT_HANDOFF"), timeout=90)
    assert done["status"] == "PASSED", done
    ran = {(r["role"], r["agent"]) for r in service.store.all(
        "SELECT role,agent FROM agent_executions WHERE task_id=? AND status='SUCCEEDED'", (task_id,))}
    assert ("RD", "codex") in ran and ("REVIEW", "claude") in ran, ran


def test_a_local_developer_that_asks_for_a_decision_stops_for_the_person_instead_of_hanging(
        client, tmp_path, monkeypatch):
    install_fake_cli(tmp_path, monkeypatch, flags=["RD"],
                     phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]

    asked = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=60)
    assert asked["status"] == "WAITING_USER", asked
    assert asked["detail"]["phase_reason"] == "TASK_NEEDS_DECISION" and asked["detail"]["asked_role"] == "RD", asked
    assert "resume" in asked["actions"] and not asked["stalled"]
    # what it said travels with the stop, so the page can show it without the conversation
    assert asked["detail"]["said"] and asked["detail"]["next_action"] == "1. Which name should it use?", asked["detail"]
    assert "risks" in asked["detail"] and "done" in asked["detail"]
    # answering lets the same stage carry on to the end
    assert client.post(f"/api/projects/demo/goal-runs/{run_id}/resume", json={"note": "Keep it simple."}).status_code == 200
    done = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "FAILED", "EXHAUSTED"), timeout=90)
    assert done["status"] == "PASSED", done
    task = service.store.one("SELECT task_id FROM goal_phase_runs WHERE goal_id=?", (goal,))["task_id"]
    developer = service.store.all(
        "SELECT id FROM agent_executions WHERE task_id=? AND role='RD' ORDER BY created", (task,))
    assert len(developer) == 2


def test_earlier_replies_and_the_persons_own_checks_reach_every_later_step(client, tmp_path, monkeypatch):
    """The person developed on one system, the plan asked for evidence from another, and each reply was
    forgotten as soon as the next one was written: the stage could never finish."""
    install_fake_cli(tmp_path, monkeypatch, flags=["RD"],
                     phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    service.authorize_project_local("demo")
    service.configure_test_command("demo", PYTEST)
    goal = service.create_goal("demo", "Build a slug tool")["id"]
    plan = plan_dict(PYTEST, 1)
    plan["phases"][0]["acceptance"].append({
        "id": "P1-A9", "statement": "It starts on a clean Windows machine.",
        "verify": {"kind": "manual", "description": "Try it on Windows."}})
    service.import_goal_plan("demo", goal, plan, 0)
    shown = client.get(f"/api/projects/demo/goals/{goal}").json()["plan"]
    assert client.post(f"/api/projects/demo/goals/{goal}/approve", json={
        "version": shown["version"], "sha256": shown["sha256"],
        "confirm": f"APPROVE {goal} v{shown['version']}"}).status_code == 200
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=60)
    task = service.store.one("SELECT task_id FROM goal_phase_runs WHERE goal_id=?", (goal,))["task_id"]
    with service.store.transaction() as conn:
        service._record_intervention(conn, "demo", task, "user_message", "Skip the installer for now.")
    assert client.post(f"/api/projects/demo/goal-runs/{run_id}/resume",
                       json={"note": "I will try Windows myself."}).status_code == 200
    wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED") and (
        r["reason"] != "PHASE_NEEDS_PERSON"), timeout=90)
    steps = service.store.all(
        "SELECT role,instruction FROM agent_executions WHERE task_id=? ORDER BY created", (task,))
    redo = [s["instruction"] for s in steps if s["role"] == "RD"][-1]
    review = [s["instruction"] for s in steps if s["role"] == "REVIEW"][-1]
    for text in (redo, review):
        assert "1. Skip the installer for now." in text and "2. I will try Windows myself." in text, text[-900:]
        assert "- It starts on a clean Windows machine." in text
    assert "in this one turn" in redo and "in this one turn" not in review


def test_the_person_can_take_unfinished_work_on_to_test_and_review(client, tmp_path, monkeypatch):
    """A developer that keeps reporting "not done" made the person press the same button for ever."""
    install_fake_cli(tmp_path, monkeypatch, flags=["RD"],
                     phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    asked = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=60)
    assert asked["detail"]["asked_role"] == "RD", asked
    task = service.store.one("SELECT task_id FROM goal_phase_runs WHERE goal_id=?", (goal,))["task_id"]
    with pytest.raises(PermissionDenied):          # never by ChatGPT or any caller that is not the person
        service.resume_goal_run("demo", run_id, "", "take-as-is", by_person=False)

    taken = client.post(f"/api/projects/demo/goal-runs/{run_id}/resume",
                        json={"acknowledge": "take-as-is", "note": "Windows later."})
    assert taken.status_code == 200, taken.text
    done = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "FAILED", "EXHAUSTED"), timeout=90)
    assert done["status"] == "PASSED", done
    steps = service.store.all(
        "SELECT role,instruction FROM agent_executions WHERE task_id=? ORDER BY created", (task,))
    assert [s["role"] for s in steps].count("RD") == 1          # the developer was not asked again
    review = [s["instruction"] for s in steps if s["role"] == "REVIEW"][-1]
    assert "is put off" in review or "先延後" in review or "先延后" in review
    assert "Windows later." in review
    assert service.store.one("SELECT COUNT(*) AS n FROM host_test_runs WHERE task_id=?", (task,))["n"] >= 1
    events = [e["kind"] for e in service.store.all("SELECT kind FROM goal_events WHERE goal_id=?", (goal,))]
    assert "phase_step_taken_as_is" in events


@pytest.mark.parametrize("body,analyses", [({"note": "Use the approved scope."}, 2),
                                           ({"acknowledge": "take-as-is"}, 1)])
def test_an_analyst_that_asks_before_planning_is_shown_and_can_be_got_past(
        client, tmp_path, monkeypatch, body, analyses):
    """The card said only "a phase needs a person", without the questions, and resuming read the same
    report again and stopped on the same spot."""
    install_fake_cli(tmp_path, monkeypatch, flags=["SA"],
                     phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    asked = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=60)
    assert asked["detail"]["phase_reason"] == "PLAN_REVIEW_NEEDED", asked
    assert asked["detail"]["asked_role"] == "SA" and asked["detail"]["next_action"], asked["detail"]

    assert client.post(f"/api/projects/demo/goal-runs/{run_id}/resume", json=body).status_code == 200
    done = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "FAILED", "EXHAUSTED"), timeout=90)
    assert done["status"] == "PASSED", done
    task = service.store.one("SELECT task_id FROM goal_phase_runs WHERE goal_id=?", (goal,))["task_id"]
    roles = [r["role"] for r in service.store.all(
        "SELECT role FROM agent_executions WHERE task_id=? ORDER BY created", (task,))]
    assert roles.count("SA") == analyses, roles


def test_the_person_can_change_which_ai_runs_a_stopped_goal_as_often_as_needed(client, tmp_path, monkeypatch):
    """After one switch away from ChatGPT the database refused any other: no way to move to Claude or back."""
    install_fake_cli(tmp_path, monkeypatch, flags=["RD"],
                     phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    asked = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=60)
    assert "switch_tools" in asked["actions"] and {r["id"] for r in asked["run_roles"]} >= {"RD", "REVIEW"}, asked
    url = f"/api/projects/demo/goal-runs/{run_id}/tools"
    for bad in ({}, {"RD": {"provider": "nobody"}}, {"NOPE": {"provider": "claude"}}):
        assert client.post(url, json={"roles": bad}).status_code == 400, bad
    for tool in ("claude", "chatgpt", "claude"):                       # again and again, ChatGPT included
        changed = client.post(url, json={"roles": {"RD": {"provider": tool}, "REVIEW": {"provider": "claude"}}})
        assert changed.status_code == 200, changed.text
        assert {r["id"]: r["provider"] for r in changed.json()["run_roles"]}["RD"] == tool
    assert changed.json()["status"] == "WAITING_USER"                  # what it stopped for is still to be answered
    task = service.store.one("SELECT task_id FROM goal_phase_runs WHERE goal_id=?", (goal,))["task_id"]
    assert client.post(f"/api/projects/demo/goal-runs/{run_id}/resume", json={"note": "Go on."}).status_code == 200
    done = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "FAILED", "EXHAUSTED"), timeout=90)
    assert done["status"] == "PASSED", done
    ran = [(r["role"], r["agent"]) for r in service.store.all(
        "SELECT role,agent FROM agent_executions WHERE task_id=? ORDER BY created", (task,))]
    assert ran[-2:] == [("RD", "claude"), ("REVIEW", "claude")], ran
    events = [e["kind"] for e in service.store.all("SELECT kind FROM goal_events WHERE goal_id=?", (goal,))]
    assert events.count("goal_run_tools_switched") == 3
    assert client.post(url, json={"roles": {"RD": {"provider": "codex"}}}).status_code == 400    # finished


def test_a_delivery_pm_out_of_usage_is_named_and_can_be_moved_to_another_tool(client, tmp_path, monkeypatch):
    """Codex ran out: the roles could be moved but the Delivery PM could not, so pressing "let the team
    fix it" called the same exhausted tool and came back to the same card, for ever."""
    install_fake_cli(tmp_path, monkeypatch, pm_out_of_quota=["codex"],
                     pm_fix={"file": "app.py", "old": 'return text.lower().replace(" ", "-")',
                             "new": 'return "-".join(text.lower().split())'},
                     phases={"P1": {"initial": [{"file": "app.py", "content": BUGGY}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    stopped = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=90)
    assert stopped["detail"]["phase_reason"] == "PM_QUOTA", stopped
    assert "usage limit" in stopped["detail"]["error"] and stopped["pm_tool"]["provider"] == "codex", stopped
    url = f"/api/projects/demo/goal-runs/{run_id}/tools"
    for bad in ({"pm": {"provider": "nobody"}}, {"pm": "claude"}, {"pm": {}}, {"roles": {}}):
        assert client.post(url, json=bad).status_code == 400, bad
    changed = client.post(url, json={"roles": {}, "pm": {"provider": "claude"}})
    assert changed.status_code == 200, changed.text
    assert changed.json()["pm_tool"]["provider"] == "claude"
    assert client.post(f"/api/projects/demo/goal-runs/{run_id}/resume", json={"note": ""}).status_code == 200
    done = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "FAILED", "EXHAUSTED") or (
        r["status"] == "WAITING_USER" and r["reason"] != "PHASE_NEEDS_PERSON"), timeout=90)
    assert done["status"] == "PASSED", done
    analyses = [json.loads(r["invocation"] or "{}").get("provider") for r in service.store.all(
        "SELECT invocation FROM goal_phase_repairs WHERE goal_id=? ORDER BY seq", (goal,))]
    assert analyses[-1] == "claude", analyses


def test_with_chatgpt_as_delivery_pm_the_failure_goes_straight_to_the_writer(client, tmp_path, monkeypatch):
    """Someone with only ChatGPT could not get past a failure: the Delivery PM offered Codex and Claude
    only, and "change every role to ChatGPT" left it where it was ("nothing was changed")."""
    _, log = install_fake_cli(tmp_path, monkeypatch, pm_out_of_quota=["codex"],
                              phases={"P1": {"initial": [{"file": "app.py", "content": BUGGY}]}})
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    stopped = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=90)
    assert stopped["detail"]["phase_reason"] == "PM_QUOTA", stopped
    changed = client.post(f"/api/projects/demo/goal-runs/{run_id}/tools", json={"pm": {"provider": "chatgpt"}})
    assert changed.status_code == 200 and changed.json()["pm_tool"]["provider"] == "chatgpt", changed.text
    # The stand-in developer does what the person's note says; the note must reach it.
    note = 'REPLACE_IN app.py: return text.lower().replace(" ", "-") -> return "-".join(text.lower().split())'
    assert client.post(f"/api/projects/demo/goal-runs/{run_id}/resume", json={"note": note}).status_code == 200
    done = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "FAILED", "EXHAUSTED"), timeout=90)
    assert done["status"] == "PASSED", done
    calls = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
    assert [c["schema"] for c in calls].count("goal_repair") == 1          # only the one that ran out
    repair = [c["instruction"] for c in calls if c["role"] == "RD" and "REPAIR (attempt" in c["instruction"]]
    assert repair and "No separate analysis was made" in repair[-1], repair
    assert "What the host test printed" in repair[-1] and "test_extra_spaces" in repair[-1], repair[-1]
    assert "Never delete a test" in repair[-1]                             # the fixed rules still apply


def test_codex_runs_at_the_persons_own_thinking_level_and_unfinished_work_is_named_as_such(
        client, tmp_path, monkeypatch):
    """With no level chosen, --ignore-user-config left Codex on the model's own default (low): each turn
    wrote a small piece and stopped, and the page called that "something it cannot decide"."""
    (tmp_path / "home").mkdir(exist_ok=True)
    (tmp_path / "home" / ".codex").mkdir(exist_ok=True)
    (tmp_path / "home" / ".codex" / "config.toml").write_text('model_reasoning_effort = "high"\n', encoding="utf-8")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))            # the worker processes read it from here
    _, log = install_fake_cli(tmp_path, monkeypatch, unfinished=9,
                              phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    goal = ready(client, phases=1)
    assert client.post(f"/api/projects/demo/goals/{goal}/role-settings", json={
        "planner": "codex", "roles": {"RD": "codex"}}).status_code == 200
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    asked = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=90)
    detail = asked["detail"]
    assert detail["phase_reason"] == "TASK_NEEDS_DECISION" and detail["unfinished"] and detail["times"] == 2 and detail["auto"] == 1, detail
    calls = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
    developer = [c for c in calls if c["role"] == "RD"]
    assert len(developer) == 2, len(developer)                 # one turn and one automatic one
    assert "CONTINUE (automatic 1 of 1)" in developer[-1]["instruction"]
    assert "Keep writing the rest." in developer[-1]["instruction"]
    assert all("model_reasoning_effort=high" in c["argv"] for c in developer), developer[0]["argv"]
    assert "that machine is the reference" in developer[0]["instruction"]
    client.post(f"/api/projects/demo/goal-runs/{run_id}/cancel", json={})


def test_unfinished_work_carries_on_by_itself_and_passes_without_the_person(client, tmp_path, monkeypatch):
    _, log = install_fake_cli(tmp_path, monkeypatch, unfinished=1,
                              phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    done = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=90)
    assert done["status"] == "PASSED", done
    calls = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
    assert [c["role"] for c in calls].count("RD") == 2
    # What ccc-mcp sent is never handed on as the person's own decision.
    assert "The person has already decided" not in calls[-1]["instruction"]


def test_a_developer_that_changes_nothing_is_not_sent_on_again(client, tmp_path, monkeypatch):
    _, log = install_fake_cli(tmp_path, monkeypatch, unfinished=9, idle=True,
                              phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    asked = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=90)
    assert asked["detail"]["phase_reason"] == "TASK_NEEDS_DECISION" and asked["detail"]["auto"] == 1, asked
    calls = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
    assert [c["role"] for c in calls].count("RD") == 2                # one try at carrying on, then ask
    client.post(f"/api/projects/demo/goal-runs/{run_id}/cancel", json={})


def test_a_persons_reply_is_not_refused_because_the_stage_used_up_its_tries(client, tmp_path, monkeypatch):
    install_fake_cli(tmp_path, monkeypatch, flags=["RD"],
                     phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    service.authorize_project_local("demo")
    service.configure_test_command("demo", PYTEST)
    goal = service.create_goal("demo", "Build a slug tool")["id"]
    plan = plan_dict(PYTEST, 1, budget={"max_attempts_per_phase": 1})      # the first developer run uses it up
    service.import_goal_plan("demo", goal, plan, 0)
    shown = client.get(f"/api/projects/demo/goals/{goal}").json()["plan"]
    assert client.post(f"/api/projects/demo/goals/{goal}/approve", json={
        "version": shown["version"], "sha256": shown["sha256"],
        "confirm": f"APPROVE {goal} v{shown['version']}"}).status_code == 200
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]

    asked = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=60)
    assert asked["detail"]["phase_reason"] == "TASK_NEEDS_DECISION", asked
    assert asked["phases"][0]["attempts"]["left"] == 0, asked["phases"][0]["attempts"]
    replied = client.post(f"/api/projects/demo/goal-runs/{run_id}/resume", json={"note": "Do what you can."})
    assert replied.status_code == 200, replied.text                       # it used to say "3 of 3 attempts used"
    done = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "FAILED", "EXHAUSTED"), timeout=90)
    assert done["status"] == "PASSED", done
    events = [e["kind"] for e in service.store.all("SELECT kind FROM goal_events WHERE goal_id=?", (goal,))]
    assert events.count("phase_attempts_granted") == 1 and "phase_dispatch_refused" not in events


def test_a_reply_that_was_already_refused_leaves_the_stage_waiting_not_ended(client, tmp_path, monkeypatch):
    """The state a build without grants left behind: the person asked, the limit refused, nothing ran."""
    install_fake_cli(tmp_path, monkeypatch, flags=["RD"],
                     phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=60)
    phase = service.store.one("SELECT * FROM goal_phase_runs WHERE goal_id=?", (goal,))
    monkeypatch.setattr(type(service), "wake_phase_run", lambda *args: None)
    with service.store.transaction() as conn:
        service._event(conn, "demo", goal, "phase_run_resumed", "user",
                       {"run_id": phase["id"], "detail": {"answered": "RD"}})
        service._event(conn, "demo", goal, "phase_dispatch_refused", "system",
                       {"run_id": phase["id"], "code": "ATTEMPTS_EXHAUSTED", "message": "3 of 3", "role": "RD"})
    service._set_status(phase["id"], "RUNNING", expect=("NEEDS_HUMAN",))
    step = service.step_phase_run(phase["id"])
    assert step["status"] == "NEEDS_HUMAN", step                           # not EXHAUSTED
    assert service._phase_run(phase["id"])["reason"] == "ATTEMPTS_EXHAUSTED"


def test_a_goal_whose_stage_spent_its_tries_asks_and_goes_on_when_answered(client, tmp_path, monkeypatch):
    wrong = {"file": "app.py", "content": 'def slugify(text):\n    return text.lower()\n'}
    install_fake_cli(tmp_path, monkeypatch, variants=[wrong, {"file": "app.py", "content": FIXED}], pm_fix=FIX)
    service = client.app.state.bridge
    service.authorize_project_local("demo")
    service.configure_test_command("demo", PYTEST)
    goal = service.create_goal("demo", "Build a slug tool")["id"]
    service.import_goal_plan("demo", goal, plan_dict(PYTEST, 1, budget={"max_attempts_per_phase": 1}), 0)
    shown = client.get(f"/api/projects/demo/goals/{goal}").json()["plan"]
    assert client.post(f"/api/projects/demo/goals/{goal}/approve", json={
        "version": shown["version"], "sha256": shown["sha256"],
        "confirm": f"APPROVE {goal} v{shown['version']}"}).status_code == 200
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]

    stopped = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED", "EXHAUSTED"),
                       timeout=60)
    assert stopped["status"] == "WAITING_USER", stopped
    detail = stopped["detail"]
    assert detail["phase_reason"] == "ATTEMPTS_EXHAUSTED" and detail["tries"] == 1 and detail["failing_lines"], detail
    assert "resume" in stopped["actions"] and not stopped["stalled"]
    # the assistant's own tool cannot hand the stage more tries; only the person can
    with pytest.raises(Exception, match="Only the person"):
        service.control_goal("demo", goal, "resume", note="try again")
    assert service.get_goal_run("demo", run_id)["status"] == "WAITING_USER"
    assert not service.store.all("SELECT 1 FROM goal_events WHERE goal_id=? AND kind='phase_attempts_granted'", (goal,))
    reply = client.post(f"/api/projects/demo/goal-runs/{run_id}/resume", json={"note": "Join words with hyphens"})
    assert reply.status_code == 200, reply.text
    done = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "FAILED", "EXHAUSTED"), timeout=90)
    assert done["status"] == "PASSED", done


def test_a_reviewer_sending_work_back_with_no_tries_left_asks_and_goes_on_when_answered(client, tmp_path, monkeypatch):
    install_fake_cli(tmp_path, monkeypatch, flags=["REVIEW"],
                     phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    service.authorize_project_local("demo")
    service.configure_test_command("demo", PYTEST)
    goal = service.create_goal("demo", "Build a slug tool")["id"]
    service.import_goal_plan("demo", goal, plan_dict(PYTEST, 1, budget={"max_attempts_per_phase": 1}), 0)
    shown = client.get(f"/api/projects/demo/goals/{goal}").json()["plan"]
    assert client.post(f"/api/projects/demo/goals/{goal}/approve", json={
        "version": shown["version"], "sha256": shown["sha256"],
        "confirm": f"APPROVE {goal} v{shown['version']}"}).status_code == 200
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]

    stopped = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED", "EXHAUSTED"),
                       timeout=90)
    assert stopped["status"] == "WAITING_USER", stopped
    assert stopped["detail"]["phase_reason"] == "ATTEMPTS_EXHAUSTED", stopped["detail"]
    reply = client.post(f"/api/projects/demo/goal-runs/{run_id}/resume", json={"note": "Add the retry"})
    assert reply.status_code == 200, reply.text
    done = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "FAILED", "EXHAUSTED") or r["stalled"] or (
        r["status"] == "WAITING_USER"), timeout=120)
    assert done["status"] == "PASSED", (done["status"], done["reason"], done.get("detail"))


def replan_for(first):
    """The one-stage plan with that stage replaced by two smaller ones."""
    plan = plan_dict(PYTEST, 2)
    for number, item in enumerate(plan["phases"]):
        item.update(id=f"P1{'AB'[number]}", depends_on=["P1A"] if number else [])
    assert first != "P1"
    return plan


def test_a_developer_that_still_cannot_finish_gets_the_stage_split_into_smaller_ones(
        client, tmp_path, monkeypatch):
    """Sending it on again only repeats the round: smaller stages are asked for instead, and what the person
    had already decided in the stuck stage still reaches the new ones."""
    _, log = install_fake_cli(tmp_path, monkeypatch, unfinished=2, replan=replan_for("P1A"),
                              phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    task = None
    stopped = wait_for(client, run_id, lambda r: bool(r.get("split")) and r.get("revision"), timeout=120)
    assert stopped["status"] == "WAITING_USER" and stopped["split"] == {"phase_id": "P1", "asked": True, "error": None}
    assert stopped["revision"]["problems"] == [], stopped["revision"]
    planning = [c for c in map(json.loads, log.read_text().splitlines()) if c["schema"] == "goal_plan"]
    assert len(planning) == 1
    asked = planning[0]["content"]["change_request"]
    assert "Replace P1 with 2 to 5 small stages" in asked and "Keep writing the rest." in asked
    task = service.store.one("SELECT task_id FROM goal_phase_runs WHERE goal_id=?", (goal,))["task_id"]
    with service.store.transaction() as conn:        # something the person had said in the stuck stage
        service._record_intervention(conn, "demo", task, "user_message", "Only macOS for now.")

    shown = client.get(f"/api/projects/demo/goals/{goal}").json()["plan"]
    assert client.post(f"/api/projects/demo/goals/{goal}/approve", json={
        "version": shown["version"], "sha256": shown["sha256"],
        "confirm": f"APPROVE {goal} v{shown['version']}"}).status_code == 200
    assert client.post(f"/api/projects/demo/goal-runs/{run_id}/resume", json={}).status_code == 200
    done = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "FAILED", "EXHAUSTED") or (
        r["status"] == "WAITING_USER" and r["detail"].get("phase_id") != "P1"), timeout=120)
    assert done["status"] == "PASSED", done
    calls = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
    assert "Only macOS for now." in [c for c in calls if c["role"] == "RD"][-1]["instruction"]


def test_a_piece_of_a_split_stage_that_cannot_finish_is_not_split_again_by_itself(client, tmp_path, monkeypatch):
    _, log = install_fake_cli(tmp_path, monkeypatch, unfinished=99, replan=replan_for("P1A"),
                              phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    wait_for(client, run_id, lambda r: bool(r.get("revision")), timeout=120)
    shown = client.get(f"/api/projects/demo/goals/{goal}").json()["plan"]
    assert client.post(f"/api/projects/demo/goals/{goal}/approve", json={
        "version": shown["version"], "sha256": shown["sha256"],
        "confirm": f"APPROVE {goal} v{shown['version']}"}).status_code == 200
    assert client.post(f"/api/projects/demo/goal-runs/{run_id}/resume", json={}).status_code == 200
    again = wait_for(client, run_id, lambda r: r["status"] == "WAITING_USER"
                     and r["detail"].get("phase_id") == "P1A", timeout=120)
    assert again["detail"]["auto"] == 1 and again["detail"]["can_split"] is False, again["detail"]
    assert "split" not in again, again["split"]
    planning = [c for c in map(json.loads, log.read_text().splitlines()) if c["schema"] == "goal_plan"]
    assert len(planning) == 1, "it must not keep splitting by itself"
    client.post(f"/api/projects/demo/goal-runs/{run_id}/cancel", json={})


def test_the_tool_can_be_changed_while_a_role_is_working_and_applies_from_the_next_step(
        client, tmp_path, monkeypatch):
    """Roles take turns with hardly a gap, so refusing while one worked meant it could never be changed."""
    install_fake_cli(tmp_path, monkeypatch, sleep={"RD": 6},
                     phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    deadline = time.time() + 60
    while not service.store.one("SELECT 1 FROM agent_executions WHERE role='RD' AND status='RUNNING'"):
        assert time.time() < deadline, "the developer never started"
        time.sleep(0.2)
    first = service.store.one("SELECT agent FROM agent_executions WHERE role='RD'")["agent"]
    other = "codex" if first == "claude" else "claude"
    changed = client.post(f"/api/projects/demo/goal-runs/{run_id}/tools",
                          json={"roles": {"RD": {"provider": other}, "REVIEW": {"provider": other}}})
    assert changed.status_code == 200, changed.text
    assert changed.json()["running_role"] == "RD"
    done = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=90)
    assert done["status"] == "PASSED", done
    ran = [(r["role"], r["agent"]) for r in service.store.all(
        "SELECT role,agent FROM agent_executions ORDER BY created")]
    assert ran[-2:] == [("RD", first), ("REVIEW", other)], ran       # the working step kept its tool


@pytest.mark.parametrize("who_records_first", ["the console", "the step's own worker"])
def test_the_person_can_have_the_working_step_redone_at_once_with_the_new_tool(
        client, tmp_path, monkeypatch, who_records_first):
    """A change saved while a step works applies from the next step; "redo it now" stops that step and does it again.

    Stopping the tool makes the step's worker record a failure of its own. Which of the two writes first differs from
    one system to another (seen only on Linux), and the outcome must be the same either way."""
    if who_records_first == "the step's own worker":
        from ccc_mcp.core import goal_orchestrator
        stop = goal_orchestrator.stop_process

        def slow_to_return(child):
            said = stop(child)
            deadline = time.time() + 30                      # until the worker has written what it saw
            while client.app.state.bridge.store.one(
                    "SELECT 1 FROM agent_executions WHERE role='RD' AND status='RUNNING'") and time.time() < deadline:
                time.sleep(0.1)
            return said

        monkeypatch.setattr(goal_orchestrator, "stop_process", slow_to_return)
    install_fake_cli(tmp_path, monkeypatch, sleep={"RD": 15},
                     phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    deadline = time.time() + 60
    while not service.store.one("SELECT 1 FROM agent_executions WHERE role='RD' AND status='RUNNING'"):
        assert time.time() < deadline, "the developer never started"
        time.sleep(0.2)
    first = service.store.one("SELECT agent FROM agent_executions WHERE role='RD'")["agent"]
    other = "codex" if first == "claude" else "claude"
    change = {"RD": {"provider": other}, "REVIEW": {"provider": other}}

    # saving says the working step is still on the old tool
    saved = client.post(f"/api/projects/demo/goal-runs/{run_id}/tools", json={"roles": change})
    assert saved.status_code == 200 and saved.json()["stale"] is True and saved.json()["redone"] is None

    again = client.post(f"/api/projects/demo/goal-runs/{run_id}/tools", json={"roles": change, "redo_now": True})
    assert again.status_code == 200, again.text
    assert again.json()["redone"] is True

    done = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=150)
    assert done["status"] == "PASSED", done
    ran = [(r["role"], r["agent"], r["status"]) for r in service.store.all(
        "SELECT role,agent,status FROM agent_executions ORDER BY created")]
    developers = [item for item in ran if item[0] == "RD"]
    # the stopped step is on record as interrupted (not as the person stopping the task), and the next one used the new tool
    assert developers[0][1:] == (first, "FAILED") and developers[-1][1:] == (other, "SUCCEEDED"), ran
    assert "Interrupted worker" in service.store.one(
        "SELECT error FROM agent_executions WHERE role='RD' ORDER BY created")["error"]


def test_what_only_the_environment_can_settle_never_holds_a_stage_and_is_listed_by_urgency(
        client, tmp_path, monkeypatch):
    """Blocked again and again over another machine: that is passed, however urgent, but never hidden."""
    _, log = install_fake_cli(tmp_path, monkeypatch, env_only=["REVIEW"],
                              phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    done = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=120)
    assert done["status"] == "PASSED", done
    calls = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
    assert [c["role"] for c in calls].count("RD") == 1 and [c["role"] for c in calls].count("REVIEW") == 1
    assert "[severity] [env]" in [c for c in calls if c["role"] == "REVIEW"][0]["instruction"]
    assert [(i["urgency"], i["environment"], i["state"], i["text"]) for i in done["issues"]] == [
        (4, True, "passed", "Not run on Windows"), (2, True, "passed", "No company network here")], done["issues"]


def test_what_can_be_fixed_keeps_holding_the_stage_until_the_person_says_otherwise(client, tmp_path, monkeypatch):
    _, log = install_fake_cli(tmp_path, monkeypatch, always_revises=["REVIEW"],
                              phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    stopped = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=150)
    # Sent back to be fixed again and again, then the person is asked: it is never passed by itself.
    assert stopped["status"] == "WAITING_USER" and stopped["reason"] == "PHASE_NEEDS_PERSON", stopped
    assert stopped["detail"]["review_can_go_on"], stopped["detail"]
    assert [(i["environment"], i["state"]) for i in stopped["issues"]] == [(False, "open")], stopped["issues"]
    calls = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
    assert [c["role"] for c in calls].count("RD") >= 3
    row = service.store.one("SELECT id FROM goal_phase_runs WHERE goal_id=?", (goal,))
    with pytest.raises(PermissionDenied):                            # never something an agent can do
        service.resume_phase_run("demo", row["id"], acknowledge="let-review-through", by_person=False)
    assert client.post(f"/api/projects/demo/goal-runs/{run_id}/resume",
                       json={"acknowledge": "let-review-through"}).status_code == 200
    done = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "FAILED") or r["reason"] ==
                    "VERIFICATION_NEEDS_PERSON", timeout=120)
    assert done["reason"] == "VERIFICATION_NEEDS_PERSON" and "accept" in done["actions"], done
    assert [(i["environment"], i["state"]) for i in done["issues"]] == [(False, "let_through")], done["issues"]


def test_the_person_can_accept_an_item_so_it_no_longer_holds_the_stage(client, tmp_path, monkeypatch):
    """The person had said how a risk was to be treated, and the work was held over it all the same."""
    install_fake_cli(tmp_path, monkeypatch, always_revises=["REVIEW"],
                     phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]},
                             "P2": {"initial": [{"file": "extra.py", "content": "VALUE = 1\n"}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=2)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    stopped = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=150)
    [item] = stopped["issues"]
    url = f"/api/projects/demo/goal-runs/{run_id}/accept-issue"
    taken = client.post(url, json={"id": item["id"]})
    assert taken.status_code == 200 and taken.json()["went_on"], taken.text
    done = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "FAILED") or (
        r["status"] == "WAITING_USER" and r["detail"].get("phase_id") == "P2"), timeout=180)
    assert done["detail"].get("phase_id") == "P2", done           # the first stage went past its reviewer
    assert [i["id"] for i in done["accepted"]] == [item["id"]], done
    # accepted is neither still open nor claimed to be solved
    assert item["id"] not in [i["id"] for i in done["issues"] + done["resolved"]], done
    later = service.store.one(
        "SELECT instruction FROM agent_executions WHERE task_id LIKE '%-P2' AND role='RD' ORDER BY created LIMIT 1")
    told = later["instruction"]
    assert "ACCEPTED" in told and item["id"] in told and item["text"] in told, told
    assert client.post(url, json={"id": item["id"], "withdraw": True}).json()["accepted"] == []
    assert client.post(url, json={"id": "nope"}).status_code >= 400
    client.post(f"/api/projects/demo/goal-runs/{run_id}/cancel", json={})


def test_failing_tests_are_never_let_through_as_a_review_would_be(client, tmp_path, monkeypatch):
    install_fake_cli(tmp_path, monkeypatch, always_revises=["REVIEW"],
                     phases={"P1": {"initial": [{"file": "app.py", "content": BUGGY}]}})
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    stopped = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=120)
    assert stopped["status"] == "WAITING_USER" and stopped["reason"] == "PHASE_NEEDS_PERSON", stopped
    assert not stopped["detail"].get("review_can_go_on") and not [i for i in stopped["issues"] if i["state"] == "let_through"], stopped
    client.post(f"/api/projects/demo/goal-runs/{run_id}/cancel", json={})


def test_a_chosen_model_is_shown_again_and_becomes_the_projects_default(client, tmp_path, monkeypatch):
    """It was used, but every dialog showed Default again and the next piece of work started without it."""
    install_fake_cli(tmp_path, monkeypatch, flags=["RD"],
                     phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    wait_for(client, run_id, lambda r: r["status"] == "WAITING_USER", timeout=60)
    url = f"/api/projects/demo/goal-runs/{run_id}/tools"
    changed = client.post(url, json={"roles": {"RD": {"provider": "codex", "model": "gpt-x", "effort": "high"}}})
    assert changed.status_code == 200, changed.text
    developer = next(r for r in changed.json()["run_roles"] if r["id"] == "RD")
    assert (developer["provider"], developer["model"], developer["effort"]) == ("codex", "gpt-x", "high")
    kept = service.get_project_settings("demo")["roles"]["RD"]
    assert (kept["provider"], kept["model"], kept["effort"]) == ("codex", "gpt-x", "high")
    # Back to Default is a choice too, and is remembered as one.
    cleared = client.post(url, json={"roles": {"RD": {"provider": "codex", "model": None, "effort": None}}})
    developer = next(r for r in cleared.json()["run_roles"] if r["id"] == "RD")
    assert (developer["model"], developer["effort"]) == (None, None), developer
    assert service.get_project_settings("demo")["roles"]["RD"]["model"] is None
    client.post(f"/api/projects/demo/goal-runs/{run_id}/cancel", json={})


def test_a_cancelled_goal_does_not_hold_up_the_next_one(client, tmp_path, monkeypatch):
    """The report of the developer that was cancelled stayed waiting for a PM, and the next goal of the same
    project stopped as if its analyst had a question."""
    install_fake_cli(tmp_path, monkeypatch, flags=["RD"],
                     phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    first = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{first}/run", json={}).json()["id"]
    wait_for(client, run_id, lambda r: r["status"] == "WAITING_USER", timeout=60)
    assert client.post(f"/api/projects/demo/goal-runs/{run_id}/cancel", json={}).status_code == 200
    service = client.app.state.bridge
    assert service.context_sync_status("demo")["pending_reports"] == []
    second = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{second}/run", json={}).json()["id"]
    done = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=90)
    assert done["status"] == "PASSED", done


def test_the_answer_and_the_chosen_cards_go_in_one_send_and_an_answer_alone_is_enough(client, tmp_path, monkeypatch):
    _, log = install_fake_cli(tmp_path, monkeypatch, flags=["RD"],
                              phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    wait_for(client, run_id, lambda r: r["status"] == "WAITING_USER", timeout=60)
    task = service.store.one("SELECT task_id FROM goal_phase_runs WHERE goal_id=?", (goal,))["task_id"]
    row = service.store.one("SELECT id,result FROM agent_executions WHERE task_id=? AND role='RD'", (task,))
    result = json.loads(row["result"])
    result["report"]["risks"] = ["[blocker] The retry is missing"]
    service.store.execute("UPDATE agent_executions SET result=? WHERE id=?", (json.dumps(result), row["id"]))
    shown = client.get(f"/api/projects/demo/goal-runs/{run_id}").json()["issues"]
    url = f"/api/projects/demo/goal-runs/{run_id}/solve"

    assert client.post(url, json={"answers": [], "note": " "}).status_code == 400, "nothing at all is refused"
    sent = client.post(url, json={"answers": [{"id": shown[0]["id"], "mode": "ai"}],
                                  "note": "Use bearer sessions that expire after a day."})

    assert sent.status_code == 200, sent.text
    wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "FAILED"), timeout=90)
    developer = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
    redo = [c for c in developer if c["role"] == "RD"][-1]["instruction"]
    assert "The person's answer:\nUse bearer sessions that expire after a day." in redo
    assert "The retry is missing" in redo, "the card came in the same message as the answer"


def test_cards_are_solved_in_one_send_each_with_its_own_way(client, tmp_path, monkeypatch):
    _, log = install_fake_cli(tmp_path, monkeypatch, flags=["RD"],
                              phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    stopped = wait_for(client, run_id, lambda r: r["status"] == "WAITING_USER", timeout=60)
    task = service.store.one("SELECT task_id FROM goal_phase_runs WHERE goal_id=?", (goal,))["task_id"]
    url = f"/api/projects/demo/goal-runs/{run_id}/solve"
    # What the developer says is missing is listed even though no reviewer has looked yet.
    row = service.store.one("SELECT id,result FROM agent_executions WHERE task_id=? AND role='RD'", (task,))
    result = json.loads(row["result"])
    result["report"]["risks"] = ["[blocker] The retry is missing", "[minor] [env] Not run on Windows"]
    service.store.execute("UPDATE agent_executions SET result=? WHERE id=?", (json.dumps(result), row["id"]))
    shown = client.get(f"/api/projects/demo/goal-runs/{run_id}").json()["issues"]
    assert [(i["urgency"], i["environment"], i["text"]) for i in shown] == [
        (4, False, "The retry is missing"), (2, True, "Not run on Windows")], (shown, stopped["issues"])
    for bad in ([], [{"id": "nope", "mode": "ai"}], [{"id": shown[0]["id"], "mode": "mine", "text": " "}]):
        assert client.post(url, json={"answers": bad}).status_code == 400, bad
    sent = client.post(url, json={"answers": [
        {"id": shown[0]["id"], "mode": "mine", "text": "Retry three times."}, {"id": shown[1]["id"], "mode": "ai"}]})
    assert sent.status_code == 200 and sent.json()["sent"] == "stage", sent.text
    done = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "FAILED"), timeout=90)
    assert done["status"] == "PASSED", done
    developer = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
    redo = [c for c in developer if c["role"] == "RD"][-1]["instruction"]
    assert "The retry is missing" in redo and "Do it this way: Retry three times." in redo, redo[-1500:]
    assert "Not run on Windows" in redo and "list what cannot in risks" in redo
    assert "[blocker|major|minor]" in redo


def test_current_problems_can_be_passed_for_now_and_solved_later(client, tmp_path, monkeypatch):
    _, log = install_fake_cli(tmp_path, monkeypatch, always_revises=["REVIEW"],
                              phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    stopped = wait_for(client, run_id, lambda r: r["status"] == "WAITING_USER", timeout=150)
    assert stopped["can_defer"] == {"ok": True, "count": 1, "reason": None}, stopped["can_defer"]
    assert client.get("/api/deferred-issues").json() == []
    passed = client.post(f"/api/projects/demo/goal-runs/{run_id}/defer", json={})
    assert passed.status_code == 200 and passed.json()["deferred"] == 1, passed.text
    done = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "FAILED") or r["reason"] ==
                    "VERIFICATION_NEEDS_PERSON", timeout=120)
    assert done["reason"] == "VERIFICATION_NEEDS_PERSON", done
    waiting = client.get("/api/deferred-issues").json()
    assert [(i["state"], i["goal_id"], i["urgency"]) for i in waiting] == [("waiting", goal, 3)], waiting
    url = "/api/projects/demo/deferred-issues"
    for bad in ([], [{"id": "nope", "mode": "ai"}], [{"id": waiting[0]["id"], "mode": "mine"}]):
        assert client.post(f"{url}/solve", json={"answers": bad}).status_code == 400, bad
    made = client.post(f"{url}/solve", json={"answers": [
        {"id": waiting[0]["id"], "mode": "mine", "text": "Add the retry."}]}).json()["goal_id"]
    requirement = service.get_goal("demo", made)["requirement"]
    assert "Add the retry." in requirement and "is not handled" in requirement and goal in requirement
    now = client.get("/api/deferred-issues").json()
    assert [(i["state"], i["solver"]) for i in now] == [("in_progress", made)], now
    assert client.post(f"{url}/dismiss", json={"ids": [waiting[0]["id"]]}).status_code == 400   # not waiting
    assert client.post(f"/api/projects/demo/goals/{made}/cancel", json={}).status_code == 200
    assert [i["state"] for i in client.get("/api/deferred-issues").json()] == ["waiting"]
    assert client.post(f"{url}/dismiss", json={"ids": [waiting[0]["id"]]}).status_code == 200
    assert client.get("/api/deferred-issues").json() == []


def test_a_failed_host_test_can_never_be_passed_for_now(client, tmp_path, monkeypatch):
    install_fake_cli(tmp_path, monkeypatch, phases={"P1": {"initial": [{"file": "app.py", "content": BUGGY}]}})
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    stopped = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=150)
    assert stopped["status"] == "WAITING_USER" and not stopped["can_defer"]["ok"], stopped["can_defer"]
    assert client.post(f"/api/projects/demo/goal-runs/{run_id}/defer", json={}).status_code == 400
    client.post(f"/api/projects/demo/goal-runs/{run_id}/cancel", json={})


def test_saving_another_tool_starts_nothing_until_the_person_presses_the_next_step(client, tmp_path, monkeypatch):
    """"I saved a model and it went off and ran the next step by itself." """
    _, log = install_fake_cli(tmp_path, monkeypatch, flags=["RD"],
                              phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    stopped = wait_for(client, run_id, lambda r: r["status"] == "WAITING_USER", timeout=60)
    assert stopped["detail"]["tools_changed"] is False
    before = len(log.read_text().splitlines())
    saved = client.post(f"/api/projects/demo/goal-runs/{run_id}/tools",
                        json={"roles": {"RD": {"provider": "codex", "model": "gpt-x"}}})
    assert saved.status_code == 200, saved.text
    time.sleep(3)
    after = client.get(f"/api/projects/demo/goal-runs/{run_id}").json()
    assert after["status"] == "WAITING_USER" and after["detail"]["tools_changed"] is True, after
    assert len(log.read_text().splitlines()) == before                      # no tool was run
    client.post(f"/api/projects/demo/goal-runs/{run_id}/cancel", json={})


def test_solved_problems_are_kept_and_say_what_shows_they_are_solved(client, tmp_path, monkeypatch):
    install_fake_cli(tmp_path, monkeypatch, flags=["REVIEW"],
                     phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    done = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=90)
    assert done["status"] == "PASSED", done
    assert done["issues"] == []
    assert [(i["how"], i["urgency"], i["state"], i["text"]) for i in done["resolved"]] == [
        ("review", 3, "solved", "The retry is missing")], done["resolved"]
    assert done["resolved"][0]["at"]


def test_what_was_sent_to_be_solved_counts_only_once_its_stage_passed(client, tmp_path, monkeypatch):
    install_fake_cli(tmp_path, monkeypatch, flags=["RD"], sleep={"REVIEW": 4},
                     phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    wait_for(client, run_id, lambda r: r["status"] == "WAITING_USER", timeout=60)
    row = service.store.one("SELECT e.id,e.result FROM agent_executions e WHERE e.role='RD'")
    result = json.loads(row["result"])
    result["report"]["risks"] = ["[blocker] The retry is missing"]
    service.store.execute("UPDATE agent_executions SET result=? WHERE id=?", (json.dumps(result), row["id"]))
    shown = client.get(f"/api/projects/demo/goal-runs/{run_id}").json()["issues"]
    sent = client.post(f"/api/projects/demo/goal-runs/{run_id}/solve", json={"answers": [
        {"id": shown[0]["id"], "mode": "mine", "text": "Retry three times."}]})
    assert sent.status_code == 200 and sent.json()["resolved"] == [], sent.text        # not solved by being sent
    done = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "FAILED"), timeout=90)
    assert done["status"] == "PASSED", done
    assert [(i["how"], i["note"], i["text"]) for i in done["resolved"]] == [
        ("sent", "Retry three times.", "The retry is missing")], done["resolved"]


def stopped_on_unchecked_files(client, tmp_path, monkeypatch):
    """A developer that changes an existing file whose comments cannot be checked (neither Python nor Go)."""
    repo = tmp_path / "repo"
    (repo / "notes.xyz").write_text("// keep me\nconst x = 0\n", encoding="utf-8")
    for args in (["add", "notes.xyz"], ["-c", "user.name=T", "-c", "user.email=t@example.invalid",
                                       "commit", "-q", "-m", "notes"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    install_fake_cli(tmp_path, monkeypatch, phases={"P1": {"initial": [
        {"file": "app.py", "content": FIXED}, {"file": "notes.xyz", "content": "// keep me\nconst x = 0\n\n"
                                                                              "const A = 1\n"}]}})
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    stopped = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=90)
    assert stopped["detail"]["phase_reason"] == "COMMENT_REVIEW_NEEDED", stopped
    assert stopped["detail"]["files"] == ["notes.xyz"], stopped["detail"]
    return goal, run_id


def accept_the_files(client, run_id):
    answered = client.post(f"/api/projects/demo/goal-runs/{run_id}/resume", json={"acknowledge": "comment-review"})
    assert answered.status_code == 200, answered.text
    done = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=90)
    assert done["status"] == "PASSED", done


def test_looking_at_the_changed_files_and_accepting_them_carries_the_stage_on(client, tmp_path, monkeypatch):
    """The button answered "Internal Server Error": it rewrote a closed attempt, which the database refuses."""
    goal, run_id = stopped_on_unchecked_files(client, tmp_path, monkeypatch)
    accept_the_files(client, run_id)
    service = client.app.state.bridge
    attempts = [(a["number"], a["status"], a["outcome"]) for a in service.store.all(
        "SELECT number,status,outcome FROM goal_phase_attempts WHERE goal_id=? ORDER BY number", (goal,))]
    # What happened stays on record, and the attempt that carried on says it passed.
    assert attempts == [(1, "FAILED", "comment_review_needed"), (2, "PASSED", "tests and review passed")], attempts
    developers = service.store.all("SELECT id FROM agent_executions WHERE role='RD'")
    assert len(developers) == 1                                            # its work was kept, not redone


def test_files_a_person_accepted_are_not_asked_about_again_while_unchanged(client, tmp_path, monkeypatch):
    """The same untouched README stopped every later developer step."""
    repo = tmp_path / "repo"
    (repo / "notes.xyz").write_text("// keep me\nconst x = 0\n", encoding="utf-8")
    for args in (["add", "notes.xyz"], ["-c", "user.name=T", "-c", "user.email=t@example.invalid",
                                       "commit", "-q", "-m", "notes"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    install_fake_cli(tmp_path, monkeypatch, phases={
        "P1": {"initial": [{"file": "app.py", "content": FIXED},
                           {"file": "notes.xyz", "content": "// keep me\nconst x = 1\n"}]},
        "P2": {"initial": [{"file": "extra.py", "content": "VALUE = 1\n"}]}})
    goal = ready(client, phases=2)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    stopped = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=90)
    assert stopped["detail"]["files"] == ["notes.xyz"], stopped
    client.post(f"/api/projects/demo/goal-runs/{run_id}/resume", json={"acknowledge": "comment-review"})
    done = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "FAILED") or (
        r["status"] == "WAITING_USER" and r["detail"].get("phase_id") != "P1"), timeout=150)
    assert done["detail"].get("phase_reason") != "COMMENT_REVIEW_NEEDED", done
    checks = [json.loads(row["result"])["comment_check"] for row in client.app.state.bridge.store.all(
        "SELECT result FROM agent_executions WHERE role='RD' ORDER BY created")]
    assert checks[-1]["ok"] and checks[-1]["already_accepted"] == ["notes.xyz"], checks


def test_files_accepted_by_a_press_that_then_failed_can_still_be_carried_on(client, tmp_path, monkeypatch):
    """The first press accepted the files and then crashed, leaving the stage stopped: pressing again
    said there was nothing to look at, for ever."""
    _, run_id = stopped_on_unchecked_files(client, tmp_path, monkeypatch)
    service = client.app.state.bridge
    task = service.store.one("SELECT task_id FROM goal_phase_runs")["task_id"]
    service.accept_unchecked_comments("demo", task)                       # as far as the broken press got
    accept_the_files(client, run_id)


def test_a_go_file_that_keeps_its_comments_goes_straight_on_and_one_that_lost_one_names_it(
        client, tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / "kept.go").write_text("// keep me\npackage kept\n", encoding="utf-8")
    (repo / "lost.go").write_text("// keep me\n// and me too\npackage lost\n", encoding="utf-8")
    for args in (["add", "."], ["-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "go"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    install_fake_cli(tmp_path, monkeypatch, phases={"P1": {"initial": [
        {"file": "app.py", "content": FIXED},
        {"file": "kept.go", "content": "//   keep me\npackage kept\n\nconst A = 1\n"},
        {"file": "lost.go", "content": "// keep me\npackage lost\n"}]}})
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    stopped = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=90)
    assert stopped["detail"]["phase_reason"] == "COMMENT_REVIEW_NEEDED", stopped
    assert stopped["detail"]["files"] == ["lost.go"], stopped["detail"]       # kept.go needs nobody
    assert stopped["detail"]["removed"] == ["lost.go: and me too"], stopped["detail"]
    accept_the_files(client, run_id)


@pytest.mark.parametrize("how", ["take-as-is", "defer"])
def test_unfinished_work_whose_files_a_person_accepted_can_still_be_taken_on(client, tmp_path, monkeypatch, how):
    """The developer said it was not done and had also changed a file nobody can check for comments.
    After the person accepted the file, "let these through" answered that no such step existed."""
    repo = tmp_path / "repo"
    (repo / "run.xyz").write_text("# keep me\necho one\n", encoding="utf-8")
    for args in (["add", "."], ["-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "sh"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    install_fake_cli(tmp_path, monkeypatch, flags=["RD"], risks=["[major] The second half is not written"],
                     phases={"P1": {"initial": [
                         {"file": "app.py", "content": FIXED},
                         {"file": "run.xyz", "content": "# keep me\necho two\n"}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    stopped = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=90)
    assert stopped["detail"]["phase_reason"] == "COMMENT_REVIEW_NEEDED", stopped
    accepted = client.post(f"/api/projects/demo/goal-runs/{run_id}/resume", json={"acknowledge": "comment-review"})
    assert accepted.status_code == 200, accepted.text
    asked = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "FAILED")
                     or (r["status"] == "WAITING_USER" and r["detail"].get("phase_reason") == "TASK_NEEDS_DECISION"),
                     timeout=90)
    assert asked["status"] == "WAITING_USER", asked

    if how == "defer":
        assert asked["can_defer"]["ok"], asked["can_defer"]
        answered = client.post(f"/api/projects/demo/goal-runs/{run_id}/defer", json={})
    else:
        answered = client.post(f"/api/projects/demo/goal-runs/{run_id}/resume", json={"acknowledge": "take-as-is"})

    assert answered.status_code == 200, answered.text
    done = wait_for(client, run_id, lambda r: r["status"] in ("PASSED", "FAILED", "EXHAUSTED"), timeout=90)
    assert done["status"] == "PASSED", done
    task = service.store.one("SELECT task_id FROM goal_phase_runs WHERE goal_id=?", (goal,))["task_id"]
    roles = [r["role"] for r in service.store.all(
        "SELECT role FROM agent_executions WHERE task_id=? ORDER BY created", (task,))]
    assert roles.count("RD") == 1, roles                      # taken on, not asked again


def test_a_card_the_person_writes_is_sent_like_any_other_and_solved_when_its_stage_passes(client, tmp_path, monkeypatch):
    install_fake_cli(tmp_path, monkeypatch, always_revises=["REVIEW"],
                     phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    goal = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    wait_for(client, run_id, lambda r: r["status"] == "WAITING_USER", timeout=150)
    url = f"/api/projects/demo/goal-runs/{run_id}/own-issue"
    for bad in ({"text": "  "}, {"text": "x", "urgency": 9}, {"remove": "nope"}):
        assert client.post(url, json=bad).status_code >= 400, bad

    made = client.post(url, json={"text": "登入頁沒有錯誤訊息", "urgency": 4})
    assert made.status_code == 200 and made.json()["went"] == "card", made.text
    card = made.json()["issues"][0]                                   # the most urgent comes first
    assert (card["id"], card["role"], card["state"], card["phase_id"]) == (made.json()["added"], "person", "yours", "P1")
    assert service.deferred_issues() == []

    other = client.post(url, json={"text": "寫錯了的卡"}).json()["added"]
    assert other not in [i["id"] for i in client.post(url, json={"remove": other}).json()["issues"]]

    sent = client.post(f"/api/projects/demo/goal-runs/{run_id}/solve",
                       json={"answers": [{"id": card["id"], "mode": "ai"}]})
    assert sent.status_code == 200, sent.text
    again = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=180)
    told = service.store.one("SELECT instruction FROM agent_executions WHERE role='RD' ORDER BY created DESC LIMIT 1")
    assert "登入頁沒有錯誤訊息" in told["instruction"], told
    mine = [i for i in again["issues"] + again["resolved"] if i["id"] == card["id"]]
    assert [i["state"] for i in mine] == (["solved"] if again["status"] == "PASSED" else ["tried"]), again

    client.post(f"/api/projects/demo/goal-runs/{run_id}/cancel", json={})
    # written on work that is over: it goes to the list to be solved later
    late = client.post(url, json={"text": "上線後才發現的問題", "urgency": 2}).json()
    assert late["went"] == "backlog" and late["added"] not in [i["id"] for i in late["issues"]]
    waiting = {i["id"]: i for i in service.deferred_issues()}
    assert waiting[late["added"]]["state"] == "waiting" and waiting[late["added"]]["role"] == "person"
    service.dismiss_deferred_issues("demo", [late["added"]])
    assert late["added"] not in [i["id"] for i in service.deferred_issues()]


def test_sending_a_card_at_the_file_review_stop_does_not_forbid_changing_existing_files(
        client, tmp_path, monkeypatch):
    """The person asked for every stray space to be removed; ccc-mcp itself then told the developer, last, not to
    touch existing files, so the old files kept their spaces."""
    _, run_id = stopped_on_unchecked_files(client, tmp_path, monkeypatch)
    service = client.app.state.bridge
    card = client.post(f"/api/projects/demo/goal-runs/{run_id}/own-issue",
                       json={"text": "請把舊檔案裡的空白也清掉"}).json()["added"]
    sent = client.post(f"/api/projects/demo/goal-runs/{run_id}/solve", json={"answers": [{"id": card, "mode": "ai"}]})
    assert sent.status_code == 200, sent.text
    if sent.json()["status"] == "RUNNING":          # while it works, the card says so
        assert [i["state"] for i in sent.json()["issues"] if i["id"] == card] == ["sent"], sent.json()["issues"]
    again = wait_for(client, run_id, lambda r: r["status"] in ("WAITING_USER", "PASSED", "FAILED"), timeout=150)
    told = [row["content"] for row in service.store.all(
        "SELECT content FROM task_interventions WHERE action='user_message' ORDER BY seq")]
    assert told[-1].startswith("Your previous result was kept"), told
    assert "replaces any earlier instruction" in told[-1] and "do not change existing" not in told[-1], told
    if again["status"] == "WAITING_USER" and again["detail"].get("phase_reason") == "COMMENT_REVIEW_NEEDED":
        assert again["detail"]["said"]                      # the page can say what the developer just did
    client.post(f"/api/projects/demo/goal-runs/{run_id}/cancel", json={})


def test_a_card_sent_into_a_new_plan_says_where_it_stands_the_whole_way(client, tmp_path, monkeypatch):
    """Sent through "ask for a new plan", the card kept looking untouched, and a plan that failed said nothing
    on it."""
    _, run_id = stopped_on_unchecked_files(client, tmp_path, monkeypatch)
    service = client.app.state.bridge
    run = service.store.one("SELECT * FROM goal_runs WHERE id=?", (run_id,))
    card = client.post(f"/api/projects/demo/goal-runs/{run_id}/own-issue",
                       json={"text": "路徑多了空格"}).json()["added"]
    item = {"id": card, "phase_id": "P1", "role": "person", "text": "路徑多了空格", "urgency": 3, "rated": True,
            "environment": False, "answer": "統一路徑規則", "target": None}
    service._event_now(dict(run), "goal_issues_sent", {"goal_run_id": run_id, "sent": "plan", "answers": [],
                                                       "items": [item]})
    service.store.execute(
        "INSERT INTO goal_plan_runs(id,project_id,goal_id,seq,base_version,provider,adapter,settings,timeout,status,"
        "created) VALUES('GRUN-t','demo',?,99,1,'codex','fake','{}',60,'RUNNING','now')", (run["goal_id"],))

    def mine():
        return next(i for i in client.get(f"/api/projects/demo/goal-runs/{run_id}").json()["issues"] if i["id"] == card)

    assert (mine()["state"], mine()["last_answer"]) == ("sent", "統一路徑規則")
    service.store.execute("UPDATE goal_plan_runs SET status='SUCCEEDED' WHERE id='GRUN-t'")
    assert mine()["state"] == "planned"
    service.store.execute(                                          # planning history is never rewritten
        "INSERT INTO goal_plan_runs(id,project_id,goal_id,seq,base_version,provider,adapter,settings,timeout,status,"
        "created) VALUES('GRUN-u','demo',?,100,1,'codex','fake','{}',60,'FAILED','now')", (run["goal_id"],))
    assert (mine()["state"], mine()["last_answer"]) == ("send_failed", "統一路徑規則")
    client.post(f"/api/projects/demo/goal-runs/{run_id}/cancel", json={})


def test_a_card_on_a_finished_stage_goes_straight_back_to_its_developer_without_a_new_plan(
        client, tmp_path, monkeypatch):
    """The stage waited for the person's acceptance; their card ended it, asked for a new plan, and the plan
    failed. Nothing they had asked for was done."""
    install_fake_cli(tmp_path, monkeypatch, phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    service.authorize_project_local("demo")
    service.configure_test_command("demo", PYTEST)
    goal = service.create_goal("demo", "Build a slug tool")["id"]
    service.import_goal_plan("demo", goal, plan_dict(PYTEST, 1, manual_in=1), 0)
    saved = service.get_goal("demo", goal)["plan"]
    service.approve_goal_web("demo", goal, saved["version"], saved["sha256"], f"APPROVE {goal} v1")
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    waiting = wait_for(client, run_id, lambda r: r["status"] == "WAITING_USER", timeout=150)
    assert waiting["reason"] == "PHASE_AWAITING_ACCEPTANCE", (waiting, waiting["detail"])
    card = client.post(f"/api/projects/demo/goal-runs/{run_id}/own-issue",
                       json={"text": "請修正路徑"}).json()["added"]

    sent = client.post(f"/api/projects/demo/goal-runs/{run_id}/solve",
                       json={"answers": [{"id": card, "mode": "mine", "text": "統一路徑規則"}]})
    assert sent.status_code == 200 and sent.json()["sent"] == "stage", sent.text
    again = wait_for(client, run_id, lambda r: r["status"] == "WAITING_USER", timeout=150)
    assert again["reason"] == "PHASE_AWAITING_ACCEPTANCE", again       # done, reviewed, tested: back to accept
    # the stage passed everything that can be checked: the person's card is settled, not "worked on, not checked yet"
    assert card not in [item["id"] for item in again["issues"]], again["issues"]
    assert [(item["id"], item["how"]) for item in again["resolved"]] == [(card, "sent")], again["resolved"]
    assert service.store.one("SELECT COUNT(*) AS n FROM goal_plan_runs")["n"] == 0
    assert service.store.one("SELECT COUNT(*) AS n FROM goal_phase_runs")["n"] == 1
    told = service.store.all("SELECT instruction FROM agent_executions WHERE role='RD' ORDER BY created")
    assert len(told) == 2 and "統一路徑規則" in told[-1]["instruction"], told
    client.post(f"/api/projects/demo/goal-runs/{run_id}/cancel", json={})


def test_what_a_developer_lists_as_unfinished_does_not_hold_a_stage_that_only_waits_for_acceptance(
        client, tmp_path, monkeypatch):
    """Seen: "tests passed, reviewers passed" beside a card saying "holds the stage until it is fixed"."""
    install_fake_cli(tmp_path, monkeypatch, risks=["[major] The handoff cannot be proven safe"],
                     risks_for=["RD", "REVIEW", "PM", "SD", "SA"],
                     phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    service.authorize_project_local("demo")
    service.configure_test_command("demo", PYTEST)
    goal = service.create_goal("demo", "Build a slug tool")["id"]
    service.import_goal_plan("demo", goal, plan_dict(PYTEST, 1, manual_in=1), 0)
    saved = service.get_goal("demo", goal)["plan"]
    service.approve_goal_web("demo", goal, saved["version"], saved["sha256"], f"APPROVE {goal} v1")
    run_id = client.post(f"/api/projects/demo/goals/{goal}/run", json={}).json()["id"]
    waiting = wait_for(client, run_id, lambda r: r["status"] == "WAITING_USER", timeout=150)
    assert waiting["reason"] == "PHASE_AWAITING_ACCEPTANCE", waiting
    cards = [(i["kind"], i["state"], i["environment"], i["text"]) for i in waiting["issues"]]
    assert cards == [("heads_up", "passed", False, "The handoff cannot be proven safe")], cards
    client.post(f"/api/projects/demo/goal-runs/{run_id}/cancel", json={})


def test_a_goal_that_is_only_waiting_blocks_the_next_one_by_name_and_can_be_stopped_from_the_start_page(
        client, tmp_path, monkeypatch):
    install_fake_cli(tmp_path, monkeypatch, flags=["RD"], phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    first = ready(client, phases=1)
    run_id = client.post(f"/api/projects/demo/goals/{first}/run", json={}).json()["id"]
    wait_for(client, run_id, lambda r: r["status"] == "WAITING_USER", timeout=60)
    second = ready(client, phases=1)

    # starting says which goal is in the way, and the start page lists it with a way to stop it
    refused = client.post(f"/api/projects/demo/goals/{second}/run", json={})
    assert refused.status_code >= 400 and first in refused.text and "Build a slug tool" in refused.text
    monkeypatch.setattr(type(service), "goal_adapter_default", "real")
    monkeypatch.setattr(type(service), "_tool_installed", staticmethod(lambda provider: True))
    problems = client.get(f"/api/projects/demo/goals/{second}").json()["role_settings"]["start_problems"]
    other = [p for p in problems if p["code"] == "other_goal_open"]
    assert other and other[0]["goal_id"] == first and other[0]["run_id"] == run_id and other[0]["status"] == "WAITING_USER"

    # stopping it clears the problem
    assert client.post(f"/api/projects/demo/goal-runs/{run_id}/cancel", json={}).status_code == 200
    problems = client.get(f"/api/projects/demo/goals/{second}").json()["role_settings"]["start_problems"]
    assert not [p for p in problems if p["code"] == "other_goal_open"]


def _waiting_for_acceptance(client, tmp_path, monkeypatch, tools):
    """A one-stage goal with a criterion only a person can judge, run until it waits to be accepted."""
    install_fake_cli(tmp_path, monkeypatch, phases={"P1": {"initial": [{"file": "app.py", "content": FIXED}]}})
    service = client.app.state.bridge
    service.authorize_project_local("demo")
    service.configure_test_command("demo", PYTEST)
    goal = service.create_goal("demo", "Build a slug tool")["id"]
    service.import_goal_plan("demo", goal, plan_dict(PYTEST, 1, manual_in=1), 0)
    saved = service.get_goal("demo", goal)["plan"]
    service.approve_goal_web("demo", goal, saved["version"], saved["sha256"], f"APPROVE {goal} v1")
    path = f"/api/projects/demo/goals/{goal}"
    roles = {"SA": "codex", "SD": "codex", "RD": "codex", "REVIEW": "codex", **tools}
    assert client.post(path + "/role-settings", json={"planner": "codex", "roles": roles}).status_code == 200
    run_id = client.post(path + "/run", json={"allow_chatgpt": "chatgpt" in roles.values()}).json()["id"]
    return service, run_id


def test_changing_the_tool_while_a_stage_waits_for_acceptance_reaches_that_stage(client, tmp_path, monkeypatch):
    """Seen: ChatGPT was changed to Codex while the stage waited for acceptance, then a card was sent. The stage
    still had ChatGPT, nothing could start, and the page showed the card "being worked on" for good."""
    service, run_id = _waiting_for_acceptance(client, tmp_path, monkeypatch, {"REVIEW": "chatgpt"})
    handed = wait_for(client, run_id, lambda r: r["reason"] == "CHATGPT_HANDOFF" and r["chatgpt_handoff"], timeout=90)
    report = AgentReport(summary="Reviewed", next_action="Continue the phase").model_dump()
    service.submit_agent_report("demo", handed["chatgpt_handoff"]["execution_id"], report)
    wait_for(client, run_id, lambda r: r["reason"] == "PHASE_AWAITING_ACCEPTANCE", timeout=90)
    base = f"/api/projects/demo/goal-runs/{run_id}"
    switched = client.post(base + "/tools", json={"roles": {"REVIEW": {"provider": "codex"}}})
    assert switched.status_code == 200, switched.text
    sent = client.post(base + "/solve", json={"answers": [], "note": "Look at the test again."})
    assert sent.status_code == 200, sent.text
    task_id = service._phase_run(sent.json()["phases"][0]["phase_run_id"])["task_id"]

    def reviewed_by_codex():
        return bool(service.store.all("SELECT id FROM agent_executions WHERE task_id=? AND role='REVIEW' "
                                      "AND agent='codex' AND status='SUCCEEDED'", (task_id,)))

    again = wait_for(client, run_id, lambda r: r["status"] == "WAITING_USER" and (
        r["reason"] == "PHASE_NEEDS_PERSON" or reviewed_by_codex()), timeout=120)
    assert again["reason"] == "PHASE_AWAITING_ACCEPTANCE" and reviewed_by_codex(), again
    client.post(base + "/cancel", json={})


def test_a_stage_sent_back_that_cannot_start_does_not_still_read_as_waiting_for_acceptance(
        client, tmp_path, monkeypatch):
    service, run_id = _waiting_for_acceptance(client, tmp_path, monkeypatch, {})
    wait_for(client, run_id, lambda r: r["reason"] == "PHASE_AWAITING_ACCEPTANCE", timeout=90)

    def refuse(*args, **kwargs):
        raise BridgeError("The tool cannot be started")

    monkeypatch.setattr(type(service), "restart_from_step", refuse)
    base = f"/api/projects/demo/goal-runs/{run_id}"
    assert client.post(base + "/solve", json={"answers": [], "note": "Look again."}).status_code == 200
    stopped = wait_for(client, run_id, lambda r: r["reason"] == "PHASE_NEEDS_PERSON", timeout=60)
    assert (stopped["status"], stopped["reason"]) == ("WAITING_USER", "PHASE_NEEDS_PERSON"), stopped
    assert stopped["detail"]["phase_reason"] == "PROVIDER_UNAVAILABLE", stopped
    client.post(base + "/cancel", json={})


def test_asking_for_a_new_plan_at_acceptance_leaves_nothing_of_the_old_stop_and_the_goal_can_go_on(
        client, tmp_path, monkeypatch):
    """Seen: the stage was withdrawn for a new plan, and the page still said "done, only your acceptance is
    left", kept a card spinning as "being worked on" and counted 2 of 2 stages passed."""
    service, run_id = _waiting_for_acceptance(client, tmp_path, monkeypatch, {})
    wait_for(client, run_id, lambda r: r["reason"] == "PHASE_AWAITING_ACCEPTANCE", timeout=90)
    base = f"/api/projects/demo/goal-runs/{run_id}"
    card = client.post(base + "/own-issue", json={"text": "請修正路徑"}).json()["added"]

    # as it was found: the card had been sent to the stage, and then a new plan was asked for
    run = dict(service.store.one("SELECT * FROM goal_runs WHERE id=?", (run_id,)))
    item = {"id": card, "phase_id": "P1", "role": "person", "text": "請修正路徑", "urgency": 3, "rated": True,
            "environment": False, "answer": "", "target": "P1"}
    service._event_now(run, "goal_issues_sent", {"goal_run_id": run_id, "sent": "stage", "answers": [], "items": [item]})
    # the plan comes the way a person's own tool would bring it, with a new name for the withdrawn stage
    monkeypatch.setattr(type(service), "request_goal_plan", lambda self, *args, **kwargs: {"id": "GRUN-none"})
    assert client.post(base + "/revise", json={}).status_code == 200
    goal = service.get_goal_run("demo", run_id)["goal_id"]
    plan = plan_dict(PYTEST, 1, manual_in=1)
    plan["phases"][0]["id"] = "P1A"
    service.import_goal_plan("demo", goal, plan, 1)
    view = client.get(base).json()

    assert (view["status"], view["reason"]) == ("WAITING_USER", "STAGE_REPLACED") and view["stage_replaced"], view
    assert "finished" not in view["detail"] and not view["plain"], view
    assert [i["state"] for i in view["issues"] if i["id"] == card] in (["yours"], ["open"]), view["issues"]
    assert not [i for i in view["issues"] if i["state"] in ("sent", "tried")], view["issues"]

    # and from here the goal goes on: approve that version, resume, and the new stage is done
    saved = service.get_goal("demo", goal)["plan"]
    service.approve_goal_web("demo", goal, saved["version"], saved["sha256"], f"APPROVE {goal} v2")
    resumed = client.post(base + "/resume", json={})
    assert resumed.status_code == 200, resumed.text
    again = wait_for(client, run_id, lambda r: r["status"] == "WAITING_USER" and r["plan_version"] == 2, timeout=120)
    assert again["reason"] == "PHASE_AWAITING_ACCEPTANCE" and again["detail"]["phase_id"] == "P1A", again
    client.post(base + "/cancel", json={})
