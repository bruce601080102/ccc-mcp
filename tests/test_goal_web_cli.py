"""Stage A through its two operator entry points: the local console's API and the CLI.

The console is token-gated like every other route, and approving a plan is the one request that
also needs the operator's typed phrase. The scripted fake PM stands in for a model.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from typer.testing import CliRunner

from ccc_mcp.core.goals import GoalHub
from ccc_mcp.interfaces.cli import app as cli_app
from ccc_mcp.interfaces.web import create_app

TOKEN = "goal-session-token"
REQUIREMENT = "Build a slug tool: a slugify function with tests, and a small command line."
STATIC = Path(__file__).parents[1] / "src/ccc_mcp/interfaces/webui_static"


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / "home", token=TOKEN)
    service = app.state.bridge
    service.planning_adapter_default = "fake"
    # The worker process is replaced by running the planning inline, so a request returns finished.
    service.spawn_planning_worker = lambda run_id: service.execute_planning_run(run_id)
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text("x", encoding="utf-8")
    test_client = TestClient(app, headers={"X-CCC-UI-Token": TOKEN})
    assert test_client.post("/api/projects/add", json={"path": str(repo), "id": "demo"}).status_code == 200
    return test_client


def goal_path(goal_id=""):
    return "/api/projects/demo/goals" + (f"/{goal_id}" if goal_id else "")


CREATE = "/api/projects/demo/work/goals"
WORK = "/api/projects/demo/work"


def make_goal(client, **extra):
    """A draft goal, as a person who asked ChatGPT (or the CLI) for one would have: no plan yet."""
    return client.app.state.bridge.create_goal("demo", REQUIREMENT, **extra)


# The API ---------------------------------------------------------------------------------------------


def test_every_goal_route_is_behind_the_session_token(client, tmp_path):
    anonymous = TestClient(client.app)
    for method, path in [("get", WORK), ("post", CREATE), ("get", goal_path("GOAL-0001")),
                         ("get", goal_path("GOAL-0001") + "/usage"),
                         ("post", goal_path("GOAL-0001") + "/role-settings"),
                         ("post", goal_path("GOAL-0001") + "/plan"),
                         ("post", goal_path("GOAL-0001") + "/approve"),
                         ("post", goal_path("GOAL-0001") + "/cancel")]:
        assert getattr(anonymous, method)(path).status_code == 401, (method, path)


def test_the_console_creates_plans_revises_and_approves_a_goal(client):
    goal = make_goal(client, title="Slug tool")
    assert goal["state"] == "DRAFT" and goal["id"] == "GOAL-0001" and goal["title"] == "Slug tool"

    planned = client.post(goal_path(goal["id"]) + "/plan", json={})
    assert planned.status_code == 200 and planned.json()["status"] == "SUCCEEDED"
    shown = client.get(goal_path(goal["id"])).json()
    assert shown["state"] == "AWAITING_APPROVAL" and len(shown["plan"]["plan"]["phases"]) == 2
    assert shown["plan"]["message"] and shown["plan"]["sha256"]
    assert [e["kind"] for e in shown["events"]] == [
        "goal_created", "plan_requested", "plan_version_created"]

    revised = client.post(goal_path(goal["id"]) + "/plan", json={
        "change_request": "Add a security review", "base_version": 1})
    assert revised.status_code == 200
    second = client.get(goal_path(goal["id"])).json()
    assert second["current_version"] == 2 and second["plan"]["change_request"] == "Add a security review"
    assert [v["version"] for v in second["versions"]] == [1, 2]

    stale = client.post(goal_path(goal["id"]) + "/plan", json={"base_version": 1})
    assert stale.status_code == 400 and "changed" in stale.json()["error"]

    version, sha = second["plan"]["version"], second["plan"]["sha256"]
    wrong = client.post(goal_path(goal["id"]) + "/approve",
                        json={"version": version, "sha256": sha, "confirm": "approve"})
    assert wrong.status_code == 400
    assert client.get(goal_path(goal["id"])).json()["approval"] is None

    phrase = f"APPROVE {goal['id']} v{version}"
    old = client.post(goal_path(goal["id"]) + "/approve", json={
        "version": 1, "sha256": shown["plan"]["sha256"], "confirm": f"APPROVE {goal['id']} v1"})
    assert old.status_code == 400 and "no longer the current plan" in old.json()["error"]

    done = client.post(goal_path(goal["id"]) + "/approve",
                       json={"version": version, "sha256": sha, "confirm": phrase})
    assert done.status_code == 200 and done.json()["already_approved"] is False
    again = client.post(goal_path(goal["id"]) + "/approve",
                        json={"version": version, "sha256": sha, "confirm": phrase})
    assert again.json()["already_approved"] is True
    ready = client.get(goal_path(goal["id"])).json()
    assert ready["state"] == "READY" and ready["approval"]["identity"]
    assert ready["execution"]["available"] is True and ready["phase_runs"] == []
    assert [e["kind"] for e in ready["events"]].count("approved") == 1


def test_creating_a_goal_twice_with_one_key_returns_the_same_goal(client):
    first = make_goal(client, request_key="ui-key-one-goal")
    again = make_goal(client, request_key="ui-key-one-goal")
    assert first["id"] == again["id"] and again["created_now"] is False
    assert len(client.get(WORK).json()["groups"]) == 1


def test_the_api_refuses_unknown_and_unsafe_fields(client):
    goal = make_goal(client)
    base = goal_path(goal["id"])
    for path, body in [
        (CREATE, {"requirement": "x", "adapter": "fake"}),
        (base + "/plan", {"adapter": "fake"}),
        (base + "/plan", {"fake_scenario": "success"}),
        (base + "/plan", {"provider": "chatgpt"}),
        (base + "/approve", {"version": "1", "sha256": "x", "confirm": "x"}),
        (base + "/approve", {"version": 1, "sha256": "x", "confirm": "x", "identity": "someone"}),
        (base + "/cancel", {"force": True}),
    ]:
        assert client.post(path, json=body).status_code == 400, (path, body)
    assert client.post(CREATE, json={"requirement": "  "}).status_code == 400
    assert client.get(goal_path("GOAL-9999")).status_code == 400


def test_the_console_imports_and_cancels(client):
    goal = make_goal(client)
    plan_text = json.dumps({
        "summary": "S", "in_scope": ["x"], "out_of_scope": [], "decisions_needed": [],
        "assumptions": [], "risks": [], "phases": [{
            "id": "P1", "title": "One", "scope": "s", "outputs": ["o"], "depends_on": [],
            "acceptance": [{"id": "C1", "statement": "ok", "verify": {
                "kind": "host_test", "command": ["pytest", "-q"]}}],
            "workflow": "standard", "risk": "low"}],
        "final_acceptance": [{"id": "F", "statement": "ok", "verify": {
            "kind": "manual", "description": "look"}}],
    })
    bad = client.post(goal_path(goal["id"]) + "/import", json={"plan": "{nope", "base_version": 0})
    assert bad.status_code == 400
    good = client.post(goal_path(goal["id"]) + "/import",
                       json={"plan": plan_text, "base_version": 0, "note": "from chat"})
    assert good.status_code == 200 and good.json()["goal"]["plan"]["source"] == "manual"
    assert client.post(goal_path(goal["id"]) + "/plan/cancel").status_code == 400
    done = client.post(goal_path(goal["id"]) + "/cancel", json={"reason": "no"})
    assert done.status_code == 200 and done.json()["state"] == "CANCELLED"
    assert client.post(goal_path(goal["id"]) + "/plan", json={}).status_code == 400


def test_a_chatgpt_only_project_can_choose_a_planning_tool_for_one_goal(tmp_path):
    app = create_app(tmp_path / "home", token=TOKEN)
    repo = tmp_path / "repo"
    repo.mkdir()
    client = TestClient(app, headers={"X-CCC-UI-Token": TOKEN})
    client.post("/api/projects/add", json={"path": str(repo), "id": "demo"})
    app.state.bridge.configure_role("demo", "SA", "chatgpt")
    goal = make_goal(client)
    response = client.post(goal_path(goal["id"]) + "/plan", json={})
    assert response.status_code == 400 and "ChatGPT" in response.json()["error"]
    assert client.get(goal_path(goal["id"])).json()["runs"] == []
    service = app.state.bridge
    service.planning_adapter_default = "fake"
    service.spawn_planning_worker = service.execute_planning_run
    path = goal_path(goal["id"])
    # ChatGPT may be the Delivery PM of a run (asking it for a plan is refused above)
    assert client.post(path + "/role-settings", json={"planner": "chatgpt"}).status_code == 200
    assert client.post(path + "/role-settings", json={"planner": "claude"}).status_code == 200
    assert client.get(path).json()["role_settings"]["planner"] == "claude"
    invalid = {"provider": "claude", "model": "opus", "effort": "minimal"}
    assert client.post(path + "/role-settings", json={"planner": invalid}).status_code == 400
    planner = {"provider": "claude", "model": "sonnet", "effort": "high"}
    assert client.post(path + "/role-settings", json={"planner": planner}).status_code == 200
    result = client.post(path + "/plan", json={})
    assert result.status_code == 200 and result.json()["status"] == "SUCCEEDED"
    assert result.json()["provider"] == "claude"
    shown = client.get(path).json()["role_settings"]
    assert shown["planner"] == planner and shown["planner_default"] == "chatgpt"
    recorded = service.store.one("SELECT settings FROM goal_plan_runs WHERE id=?", (result.json()["id"],))
    assert json.loads(recorded["settings"]) == {**planner, "quota_fallback": None}
    other = make_goal(client)
    assert client.get(goal_path(other["id"])).json()["role_settings"]["planner"] is None


def test_the_goals_page_script_is_served_and_loaded_before_the_console(client):
    page = client.get("/")
    assert page.status_code == 200
    assert page.text.index("goals.js") < page.text.index("app.js")
    script = client.get("/goals.js")
    assert script.status_code == 200 and "cccGoals" in script.text


# The CLI -----------------------------------------------------------------------------------------------


@pytest.fixture
def cli(tmp_path, human, monkeypatch):
    monkeypatch.setattr(GoalHub, "planning_adapter_default", "fake")
    monkeypatch.setattr(
        GoalHub, "spawn_planning_worker", lambda self, run_id: self.execute_planning_run(run_id))
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "f.txt").write_text("x", encoding="utf-8")
    runner = CliRunner()
    home = tmp_path / "home"

    def run(*args, ok=True):
        result = runner.invoke(cli_app, ["--home", str(home), "--project", "demo", *args])
        assert (result.exit_code == 0) is ok, result.output
        return json.loads(result.stdout) if ok else result

    first = runner.invoke(cli_app, ["--home", str(home), "project", "add", str(repo), "--id", "demo"])
    assert first.exit_code == 0, first.output
    return run


def test_the_cli_walks_a_goal_from_requirement_to_approval(cli, tmp_path):
    goal = cli("goal", "create", REQUIREMENT, "--request-key", "cli-key-one-goal")
    assert goal["id"] == "GOAL-0001" and goal["state"] == "DRAFT"
    assert cli("goal", "create", REQUIREMENT, "--request-key", "cli-key-one-goal")["created_now"] is False
    assert [g["id"] for g in cli("goal", "list")] == ["GOAL-0001"]

    planned = cli("goal", "plan", "GOAL-0001")
    assert planned["state"] == "AWAITING_APPROVAL" and planned["current_version"] == 1
    revised = cli("goal", "plan", "GOAL-0001", "--change", "Split the first phase")
    assert revised["current_version"] == 2

    approved = cli("goal", "approve", "GOAL-0001")
    assert approved["status"] == "APPROVED" and approved["plan_version"] == 2
    assert cli("goal", "approve", "GOAL-0001")["already_approved"] is True
    shown = cli("goal", "show", "GOAL-0001")
    assert shown["state"] == "READY" and shown["approval"]["plan_version"] == 2

    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(shown["plan"]["plan"]), encoding="utf-8")
    imported = cli("goal", "import", "GOAL-0001", "--file", str(plan_file), "--base-version", "2",
                   "--note", "tweaked")
    assert imported["version"] == 3
    assert cli("goal", "show", "GOAL-0001")["state"] == "AWAITING_APPROVAL"
    assert cli("goal", "cancel", "GOAL-0001", "--reason", "done with it")["state"] == "CANCELLED"


def test_the_cli_reports_a_plan_the_model_got_wrong_instead_of_storing_it(cli, monkeypatch):
    original = GoalHub.request_goal_plan

    def broken(self, *args, **kwargs):
        return original(self, *args, **{**kwargs, "fake_scenario": "cyclic"})

    monkeypatch.setattr(GoalHub, "request_goal_plan", broken)
    cli("goal", "create", REQUIREMENT)
    shown = cli("goal", "plan", "GOAL-0001")
    assert shown["state"] == "DRAFT" and shown["last_run"]["failure_kind"] == "INVALID_OUTPUT"


def test_the_cli_needs_a_real_terminal_to_approve_and_a_choice_of_cli_provider(
    tmp_path, monkeypatch
):
    repo = tmp_path / "repo"
    repo.mkdir()
    runner = CliRunner()
    home = tmp_path / "home"
    runner.invoke(cli_app, ["--home", str(home), "project", "add", str(repo), "--id", "demo"])
    runner.invoke(cli_app, ["--home", str(home), "--project", "demo", "config", "role", "SA",
                            "chatgpt"])
    created = runner.invoke(cli_app, ["--home", str(home), "--project", "demo", "goal", "create", "x y z"])
    assert created.exit_code == 0, created.output
    plan = runner.invoke(cli_app, ["--home", str(home), "--project", "demo", "goal", "plan", "GOAL-0001"])
    assert plan.exit_code != 0 and "ChatGPT" in str(plan.exception or plan.output)
    approve = runner.invoke(cli_app, ["--home", str(home), "--project", "demo", "goal", "approve", "GOAL-0001"])
    assert approve.exit_code != 0


# The page itself (static checks; the behaviour was also exercised in a real browser) ------------------

GOALS_JS = (STATIC / "goals.js").read_text(encoding="utf-8")
I18N = (STATIC / "i18n.js").read_text(encoding="utf-8")


def zh_keys():
    start = I18N.index("const zh = {")
    block = I18N[start:I18N.index("\n  };\n", start)]
    return {m.group(1) for m in re.finditer(r'"((?:[^"\\]|\\.)*)"\s*:\s*"', block)}


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("name", ["goals.js", "app.js", "i18n.js", "phases.js"])
def test_the_console_scripts_still_parse(name):
    result = subprocess.run(
        ["node", "--check", str(STATIC / name)], capture_output=True, check=False)
    assert result.returncode == 0


def test_every_sentence_the_goal_pages_show_has_a_traditional_chinese_entry():
    literals = {m.group(1) for m in re.finditer(r'"((?:[^"\\]|\\.)*)"', GOALS_JS)}
    shown = {text for text in literals if re.fullmatch(r"[A-Z][A-Za-z0-9 ,.'’()\-:?]+", text)}
    # Names that are not prose: protocol words, ids and CSS-like tokens.
    ignore = {"PM", "SA", "RD", "APPROVE", "APPROVE ", "Enter", "POST", "PLANNING", "READY", "VERIFYING", "DRAFT",
              "EXHAUSTED", "EXTEND "}
    missing = sorted(shown - ignore - zh_keys())
    assert not missing, missing


def test_the_goal_pages_never_put_server_text_into_markup_unescaped():
    assert ".innerHTML" not in GOALS_JS and "insertAdjacentHTML" not in GOALS_JS
    bare = re.findall(
        r"\$\{\s*(?:goal|d|v|phase|criterion|plan|body|event|row|verify|decision|option)"
        r"(?:\.[A-Za-z_]+|\[[^\]]+\])+\s*\}", GOALS_JS)
    assert not bare, bare
    assert "${esc(" in GOALS_JS and "${T(" in GOALS_JS


def test_a_goal_opens_from_the_tasks_page_and_has_no_page_of_its_own():
    app_js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "goalsView.renderGoalDetail" in app_js and 'data-nav="goals"' not in app_js
    assert "/tasks/${encodeURIComponent(group.id)}" in (STATIC / "tasks.js").read_text(encoding="utf-8")



def test_the_consoles_start_button_also_asks_the_planner_so_nobody_hunts_for_a_plan_button(client):
    started = client.post(CREATE, json={"requirement": REQUIREMENT, "title": "Slug tool"})
    assert started.status_code == 200, started.text
    body = started.json()
    assert body["planning"] == "started" and body["created_now"] is True
    shown = client.get(goal_path(body["id"])).json()
    assert shown["state"] == "AWAITING_APPROVAL" and shown["approval"] is None   # planned, never approved


def test_save_without_planning_and_required_tool_validation(client):
    bridge = client.app.state.bridge
    saved = client.post(CREATE, json={"requirement": REQUIREMENT, "mode": "quick", "auto_plan": False})
    assert saved.status_code == 200 and saved.json()["state"] == "DRAFT"
    assert bridge.store.all("SELECT * FROM goal_plan_runs") == []
    refused = client.post(CREATE, json={"requirement": "A different project feature", "mode": "standard",
                                        "required": {"mcp": "missing"}})
    assert refused.status_code == 400
    assert len(bridge.list_goals("demo")) == 1


def test_local_goal_policy_defaults_and_overrides(cli):
    cli("goal", "defaults", "auto", "--global-default", "--token-limit", "6000")
    goal = cli("goal", "create", "Fix a typo")
    assert goal["run_policy"] == {"mode": "quick", "required": {}, "token_limit": 6000}
    cli("goal", "defaults", "standard", "--token-limit", "3000")
    assert cli("goal", "create", "Add a page", "--token-limit", "9000")["run_policy"]["token_limit"] == 3000
    assert cli("goal", "show", goal["id"])["run_policy"]["mode"] == "quick"
    cli("goal", "defaults", "inherit")
    assert cli("goal", "create", "Implement a payment system")["run_policy"]["token_limit"] == 6000


def test_different_settings_do_not_silently_reuse_a_goal(client):
    body = {"requirement": REQUIREMENT, "auto_plan": False, "mode": "standard"}
    first = client.post(CREATE, json=body).json()
    body["mode"] = "quick"
    other = client.post(CREATE, json=body).json()
    assert other["reason"] == "different_settings" and other["current"]["mode"] == "standard"
    assert client.post(CREATE, json={**body, "confirm_new": True}).json()["id"] != first["id"]
    assert client.post(CREATE, json={"requirement": "totally unrelated", "token_limit": -1}).status_code == 400


def test_planning_usage_before_approval_includes_prior_calls_and_matches_model(client, monkeypatch):
    bridge = client.app.state.bridge
    monkeypatch.setattr(bridge, "_planning_settings", lambda *a, **kw: {"provider": "codex"})
    goal = make_goal(client, mode="standard", token_limit=5000)
    path = goal_path(goal["id"]) + "/usage"
    assert client.get(path).json()["token_limit"]["used"] == 0
    for number, tokens in enumerate([1000, 1100, 200, 1900]):
        run = bridge.request_goal_plan("demo", goal["id"], adapter="real", provider="codex", spawn=False)
        data = {"requested": {"model": "other" if number == 2 else "model-a"},
                "prior_usage": [{"input_uncached": 100}] if number == 0 else [],
                "usage": {"canonical": {"fields": {"input_uncached": tokens}}}}
        bridge._finish_run(run["id"], "FAILED", "INVALID_OUTPUT", invocation=data)
        report = client.get(path).json()
        if number < 3:
            assert report["reference"] is None
    assert report["token_limit"] == {"used": 4300, "left": 700, "missing": 0, "max": 5000}
    assert report["reference"]["median"] == 1100 and report["reference"]["samples"] == 3
    assert report["spent"]["input"] == 4300
    assert client.get(goal_path("GOAL-9999") + "/usage").status_code == 400


def test_partial_codex_totals_stop_another_plan_including_previous_launches(client):
    from ccc_mcp.core.phase_runner import BudgetExhausted
    from ccc_mcp.infra.telemetry import audit_scope, process_started, record_output

    bridge = client.app.state.bridge
    goal = make_goal(client, mode="standard", token_limit=2400)
    run = bridge.request_goal_plan("demo", goal["id"], adapter="fake", spawn=False)
    audit = {}
    with audit_scope(audit):
        for pid in (1, 2):
            process_started(["codex"], ".", pid)
            record_output("codex", json.dumps({"type": "turn.completed", "usage": {
                "input_tokens": 1000, "cached_input_tokens": 100, "output_tokens": 200}}))
    bridge._finish_run(run["id"], "FAILED", "INVALID_OUTPUT", invocation=audit)
    usage = client.get(goal_path(goal["id"]) + "/usage").json()
    assert usage["token_limit"]["used"] == usage["costs"]["planning"] == 2400
    assert usage["spent"] == {"input": 2000, "output": 400, "cached": 200, "steps": 2, "without": 0}
    with pytest.raises(BudgetExhausted, match="token limit"):
        bridge.request_goal_plan("demo", goal["id"], adapter="fake", spawn=False)


@pytest.mark.parametrize("text,mode", [
    ("Update docs", "quick"), ("更新文件", "quick"), ("請把登入按鈕的錯字改掉", "quick"),
    ("請幫我新增訂單匯出功能，並更新文件", "standard"), ("新增批次刪除所有客戶資料功能，順便寫文件", "standard"),
    ("Delete accounts and update docs", "standard"), ("Rewrite login permissions in docs", "standard"),
    ("Migrate the database and rename a column", "standard"), ("Update doctor", "standard"),
    ("依照文件完成訂單管理系統", "standard"), ("根據文件修好訂單問題", "standard"),
    ("Fix a crash following the docs", "standard"), ("Correct a typo in the welcome guide", "quick"),
    ("更新安裝說明文件", "quick"),
])
def test_only_standalone_minor_edits_use_quick_mode(client, text, mode):
    from ccc_mcp.core.run_policy import resolve

    assert resolve(client.app.state.bridge.store, "demo", text, "auto")["mode"] == mode


def test_smart_role_settings_and_metered_check(client, monkeypatch):
    from ccc_mcp.core import smart_delivery

    goal = make_goal(client)
    path = goal_path(goal["id"])
    monkeypatch.setattr(smart_delivery.model_catalog, "provider_models", lambda refresh=False: {
        "claude": {"source": "cli", "models": [{"id": "haiku"}], "efforts": ["low"]}})
    calls = []

    class Fake:
        def run(self, package, instruction, cwd, timeout, cancelled):
            calls.append(package)
            return {"texts": ["21", "ababab"]}

    monkeypatch.setattr(smart_delivery, "create_adapter", lambda *args: Fake())
    response = client.post(path + "/role-settings", json={"delivery": "smart"})
    assert response.status_code == 200, response.text[:300]
    assert client.post(path + "/model-check", json={"provider": "claude"}).status_code >= 400
    assert not calls
    bridge = client.app.state.bridge
    monkeypatch.setattr(bridge, "_memory_busy", lambda project: {"task_id": "OTHER", "waiting_for_chatgpt": True})
    request = {"provider": "claude", "confirm": True}
    lock = bridge.home / "locks" / "probe-demo.lock"
    lock.parent.mkdir(exist_ok=True)
    with smart_delivery.portalocker.Lock(lock, timeout=0):
        duplicate = client.post(path + "/model-check", json=request)
        assert duplicate.status_code == 400 and "already running" in duplicate.json()["error"]
    assert not calls
    result = client.post(path + "/model-check", json=request)
    assert result.status_code == 200, result.text
    assert result.json()["passed"] and result.json()["model"] == "haiku"
    assert len(calls) == 1 and calls[0]["read_only"] and REQUIREMENT not in str(calls)


def test_console_defaults_to_smart_and_preserves_existing_choice(client):
    body = {"requirement": REQUIREMENT, "request_key": "smart-console-default", "auto_plan": False}
    created = client.post(CREATE, json=body)
    assert created.status_code == 200, created.text
    path = goal_path(created.json()["id"])
    assert client.get(path).json()["role_settings"]["delivery"] == "smart"
    assert client.get(path).json()["role_settings"]["local_tools"] is True
    changes = {"delivery": "team", "local_tools": False}
    assert client.post(path + "/role-settings", json=changes).status_code == 200
    assert client.post(CREATE, json=body).json()["id"] == created.json()["id"]
    assert client.get(path).json()["role_settings"]["delivery"] == "team"
    assert client.get(path).json()["role_settings"]["local_tools"] is False


def test_console_quick_goal_also_enables_local_tools_without_changing_other_goals(client):
    existing = make_goal(client, title="Existing draft")
    created = client.post(CREATE, json={"requirement": "Build a weather station dashboard",
                                        "mode": "quick", "confirm_new": True, "auto_plan": False})
    assert created.status_code == 200, created.text
    assert client.get(goal_path(created.json()["id"])).json()["role_settings"]["local_tools"] is True
    assert client.get(goal_path(created.json()["id"])).json()["role_settings"]["delivery"] == "smart"
    assert client.get(goal_path(existing["id"])).json()["role_settings"]["local_tools"] is False
