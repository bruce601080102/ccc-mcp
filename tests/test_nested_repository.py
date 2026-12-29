"""An ignored child is an independent repository, even though metadata stays with the registered parent."""
import json
import shutil
import sys
from pathlib import Path

import pytest
from phase_support import approve_current, drive_goal
from starlette.testclient import TestClient

from ccc_mcp.adapters.agents.fake import FakeAgentAdapter
from ccc_mcp.adapters.git import git
from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.interfaces.web import create_app
from ccc_mcp.service import CCCMCP


@pytest.fixture
def child(bridge, _template_repository):
    root = Path(bridge.project("demo")["root"])
    (root / ".gitignore").write_text("nested-lib/\n", encoding="utf-8")
    repo = shutil.copytree(_template_repository, root / "nested-lib")
    (repo / "tests").mkdir()
    (repo / "tests/test_release.py").write_text(
        "from pathlib import Path\n"
        "def test_release():\n"
        "    assert 'return 2' in Path('app.py').read_text()\n", encoding="utf-8")
    (repo / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n", encoding="utf-8")
    git(repo, "add", "tests", ".gitignore")
    git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-m", "child")
    return repo


@pytest.mark.integration
def test_ignored_child_is_used_for_planning_workers_git_and_both_host_checks(bridge, human, child, monkeypatch):
    bridge.authorize_project_local("demo")
    bridge.configure_workflow("demo", "standard")
    command = [sys.executable, "-m", "pytest", "tests/test_release.py", "-q"]
    bridge.configure_test_command("demo", command)
    bridge.spawn_goal_worker = bridge.spawn_phase_worker = lambda _: None
    calls = []
    original = FakeAgentAdapter.run

    def simulate(agent, package, instruction, cwd, timeout, cancelled):
        calls.append((package["role"], Path(cwd)))
        answer = original(agent, package, instruction, cwd, timeout, cancelled)
        if package.get("report_schema") == "goal_plan":
            assert package["content"]["working_directory"] == child.name
            plan = answer["plan"]
            for checks in [plan["phases"][0]["acceptance"], plan["final_acceptance"]]:
                checks[0]["verify"]["command"] = command
        elif package["role"] in ("RD", "SD/RD"):
            file = Path(cwd) / "app.py"
            file.write_text(file.read_text().replace("return 1", "return 2"))
        return answer

    monkeypatch.setattr(FakeAgentAdapter, "run", simulate)
    goal = bridge.create_goal("demo", "請修好 repository/nested-lib 專案的發行檢查")
    assert goal["working_directory"] == child.name
    gid = goal["id"]
    planning = bridge.request_goal_plan("demo", gid, adapter="fake", fake_scenario="phases:1", spawn=False)
    bridge.execute_planning_run(planning["id"])
    assert bridge.get_goal("demo", gid)["plan"]
    approve_current(bridge, gid)
    run = bridge.start_goal_run("demo", gid, adapter="fake")
    done = drive_goal(bridge, run["id"])
    assert done["status"] == "PASSED", (done["reason"], done["detail"])
    assert len(calls) >= 3 and all(cwd == child for _, cwd in calls)
    assert "return 1" in (child.parent / "app.py").read_text()
    again = CCCMCP(bridge.home)
    for suffix in ("P1", "VERIFY"):
        task = f"{gid}-{suffix}"
        assert again.task_root("demo", task) == child
        result = again._latest_test_result("demo", task)
        assert result["executed_by_host"] and result["passed"]
        assert result["working_directory"] == child.name
        assert result["git_revision"] == again.git_revision(child)
    evidence = again._ledger(run["id"])[0]["evidence"]
    assert evidence["files"]["changed"] == ["app.py"]
    assert evidence["git"]["head"] == again.git_revision(child)
    assert not (child / ".ccc-mcp").exists()
    assert not (child / ".memowagon").exists()
    restart = again.prepare_goal_restart("demo", gid)
    assert again.goal_root("demo", restart["id"]) == child


def test_choice_is_explicit_when_ambiguous_and_never_falls_back_after_removal(bridge, child, _template_repository):
    other = shutil.copytree(_template_repository, child.parent / "other")
    request = "Compare nested-lib/app.py and other/app.py"
    with pytest.raises(BridgeError, match="Several"):
        bridge.create_goal("demo", request)
    assert bridge.choose_repository("demo", request, ".") == "."
    assert bridge.choose_repository("demo", "fix ./nested-lib/tests") == child.name
    assert bridge.choose_repository("demo", "see " + str(other)) == "other"
    assert bridge.choose_repository("demo", "update the parent") == "."
    goal = bridge.create_goal("demo", request, working_directory="other")
    task = bridge.create_task("demo", "work on other/app.py")
    assert bridge.task_root("demo", task["id"]) == other
    (other / ".git").rename(other / "gone")
    with pytest.raises(BridgeError, match="unavailable"):
        bridge.goal_root("demo", goal["id"])
    with pytest.raises(BridgeError, match="unavailable"):
        bridge.task_root("demo", task["id"])


def test_console_lists_ignored_repos_and_same_text_can_target_different_repos(bridge, child):
    app = create_app(bridge.home, token="nested-test")
    client = TestClient(app, headers={"X-CCC-UI-Token": "nested-test"})
    path = "/api/projects/demo/work"
    assert client.get(path).json()["repositories"] == [child.name]
    body = {"requirement": "Fix the release", "auto_plan": False, "working_directory": child.name}
    first = client.post(path + "/goals", json=body).json()
    assert first["working_directory"] == child.name
    assert client.post(path + "/goals", json=body).json()["id"] == first["id"]
    parent = client.post(path + "/goals", json={**body, "working_directory": "."}).json()
    assert parent["id"] != first["id"] and parent["working_directory"] == "."
    for bad in ("../", str(child), "nested-lib/tests", ".git", "", 17):
        assert client.post(path + "/goals", json={**body, "working_directory": bad}).is_error


def test_project_workstream_does_not_reuse_another_repository(bridge, child, human):
    bridge.authorize_project_local("demo")
    parent = bridge.create_task("demo", "first request")
    task = bridge.create_task("demo", "second request", working_directory=child.name)
    assert task["id"] != parent["id"]
    assert bridge.task_root("demo", parent["id"]) == child.parent
    assert bridge.build_handoff("demo", "SA", task["id"])["git_revision"] == bridge.git_revision(child)
    assert bridge.task_preflight("demo", task["id"])["test_command"]["cwd"] == str(child)


def test_chatgpt_read_write_and_dependency_environment_are_scoped(bridge, child, human):
    bridge.authorize_project_local("demo")
    task_id = bridge.create_task("demo", "Fix nested-lib/app.py")["id"]
    bridge.propose_plan("demo", task_id, "PLAN-A", "Make one change.", bridge.latest("demo")["version"])
    dispatch = bridge.dispatch_agent("demo", task_id, "chatgpt", "RD", bridge.latest("demo")["version"],
                                     "Make the change", adapter="real")
    execution = dispatch["execution_id"]
    bridge.write_task_file("demo", execution, "hello.txt", "child only")
    assert not (child.parent / "hello.txt").exists()
    assert (child / "hello.txt").read_text() == "child only"
    for root in ("worktree", "project"):
        assert bridge.read_workspace("demo", "hello.txt", root, execution)["content"] == "child only"
    with pytest.raises(BridgeError):
        bridge.write_task_file("demo", execution, "../bad.txt", "no")
    assert bridge.task_environment_id("demo", task_id) != "demo"


def test_a_plan_cannot_repeat_the_selected_repository_in_test_paths(bridge, child):
    from phase_support import plan_dict

    goal = bridge.create_goal("demo", "Fix nested-lib/tests")
    for final in (False, True):
        plan = plan_dict(["python", "-m", "pytest", "tests/test_release.py"], phases=1)
        checks = plan["final_acceptance"] if final else plan["phases"][0]["acceptance"]
        checks[0]["verify"]["command"][-1] = "./nested-lib/tests/test_release.py"
        with pytest.raises(BridgeError, match="repeated repository"):
            bridge.import_goal_plan("demo", goal["id"], plan, 0)
    bridge.import_goal_plan("demo", goal["id"], plan_dict(["python", "-m", "pytest", "tests/new.py"]), 0)


def test_symlink_cannot_select_or_replace_a_repository(bridge, child):
    alias = child.parent / "alias"
    try:
        alias.symlink_to(child, target_is_directory=True)
    except OSError:
        pytest.skip("Directory symlinks unavailable without permission on this system")
    assert "alias" not in bridge.repository_choices("demo")
    with pytest.raises(BridgeError):
        bridge.create_goal("demo", "Fix a bug", working_directory="alias")
    task = bridge.create_task("demo", "Fix a bug", working_directory=child.name)
    alias.unlink()
    child.rename(alias)
    child.symlink_to(alias, target_is_directory=True)
    with pytest.raises(BridgeError):
        bridge.task_root("demo", task["id"])


def test_deepest_repository_wins_and_automatic_settings_stay_local(bridge, child, _template_repository):
    inner = shutil.copytree(_template_repository, child / "component")
    (inner / "go.mod").write_text("module example.invalid/test\n", encoding="utf-8")
    goal = bridge.create_goal("demo", "Fix nested-lib/component/app.py")
    gid = goal["id"]
    assert bridge.goal_root("demo", gid) == inner
    selected = bridge.auto_configure_test_command("demo", "fix", goal_id=gid)
    assert selected["command"] == ["go", "test", "./..."]
    assert not bridge.get_project_settings("demo")["test_command"]
    assert bridge.work_settings("demo", goal_id=gid)["test_command"] == selected["command"]
    sibling = bridge.create_task("demo", "Fix nested-lib")
    assert bridge.task_root("demo", sibling["id"]) == child
    assert not bridge.work_settings("demo", task_id=sibling["id"])["test_command"]
    bridge.configure_test_command("demo", ["npm", "test"])
    assert bridge.work_settings("demo", goal_id=gid)["test_command"] == ["npm", "test"]


def test_cli_uses_the_nearest_checkout_or_an_explicit_directory(bridge, child, monkeypatch):
    from typer.testing import CliRunner

    from ccc_mcp.interfaces.cli import app

    monkeypatch.chdir(child / "tests")
    runner = CliRunner()
    for kind, args in (("task", []), ("goal", ["--project", "demo"])):
        argv = ["--home", str(bridge.home), *args, kind, "create", "Fix the tests"]
        if args:
            argv.extend(["--working-directory", child.name])
        result = runner.invoke(app, argv)
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout)["working_directory"] == child.name


def test_missing_parent_test_identifies_its_owner_before_planning(bridge, child, _template_repository):
    request = "Fix tests/test_release.py"
    assert bridge.create_goal("demo", request)["working_directory"] == child.name
    other = shutil.copytree(_template_repository, child.parent / "another")
    shutil.copytree(child / "tests", other / "tests")
    with pytest.raises(BridgeError, match="Several"):
        bridge.create_goal("demo", request)
    shutil.copytree(child / "tests", child.parent / "tests")
    assert bridge.create_goal("demo", request)["working_directory"] == "."


@pytest.mark.integration
def test_legacy_missing_file_rechecks_once_without_a_new_plan_or_builder(bridge, human, child, monkeypatch):
    from phase_support import plan_dict

    from ccc_mcp.core import goals
    from ccc_mcp.core.repository_recovery import recover_waiting

    bridge.authorize_project_local("demo")
    bridge.configure_workflow("demo", "standard")
    bridge.spawn_goal_worker = bridge.spawn_phase_worker = lambda _: None
    command = ["python", "-m", "pytest", "tests/test_release.py", "-q"]
    bridge.configure_test_command("demo", command)
    original_run = FakeAgentAdapter.run

    def simulate(agent, package, instruction, cwd, timeout, cancelled):
        answer = original_run(agent, package, instruction, cwd, timeout, cancelled)
        if package["role"] in ("RD", "SD/RD"):
            (child / "app.py").write_text("def value():\n    return 2\n", encoding="utf-8")
            answer["summary"] = "Updated app.py"
        return answer

    monkeypatch.setattr(FakeAgentAdapter, "run", simulate)
    # Simulate the older version that ran at the parent and stored no directory in its approval.
    goal = bridge.create_goal("demo", "Fix repository/nested-lib", working_directory=".")
    gid = goal["id"]
    bridge.import_goal_plan("demo", gid, plan_dict(command, phases=1), 0)
    original = goals.canonical

    def legacy(value):
        if isinstance(value, dict) and "covers" in value:
            return original(goals.APPROVAL_SCOPE)
        return original(value)

    with monkeypatch.context() as patch:
        patch.setattr(goals, "canonical", legacy)
        approve_current(bridge, gid)
    from ccc_mcp.adapters import test_runner

    execute = test_runner.run_process
    seen = []

    def host(argv, cwd, *args, **kwargs):
        seen.append((argv, Path(cwd)))
        return execute([sys.executable, *argv[1:]], cwd, *args, **kwargs)

    monkeypatch.setattr(test_runner, "run_process", host)
    run = bridge.start_goal_run("demo", gid, adapter="fake", pm_scenario="plan_change")
    with monkeypatch.context() as patch:
        patch.setattr("ccc_mcp.core.repository_recovery.recover", lambda *a, **kw: False)
        waiting = drive_goal(bridge, run["id"])
    assert waiting["reason"] == "PLAN_REVISION_NEEDED", waiting["detail"]
    before = bridge.store.all("SELECT id FROM agent_executions WHERE role IN ('RD','SD/RD')")
    recover_waiting(bridge)
    recover_waiting(bridge)
    assert bridge.goal_root("demo", gid) == child
    done = drive_goal(bridge, run["id"])
    assert done["status"] == "PASSED", (done["reason"], done["detail"])
    assert bridge.store.all("SELECT id FROM agent_executions WHERE role IN ('RD','SD/RD')") == before
    assert seen == [(command, child.parent), (command, child)]
    assert done["verifications"][-1]["evidence"]["host_test"]["reused_from"] == gid + "-P1"
    assert bridge.get_goal("demo", gid)["current_version"] == 1
    assert len(bridge.store.all("SELECT 1 FROM goal_events WHERE kind='repository_located'")) == 1


def test_list_does_not_scan_directories_or_estimate_costs(bridge, child, monkeypatch):
    from ccc_mcp.core import run_policy

    app = create_app(bridge.home, token="list-test")
    client = TestClient(app, headers={"X-CCC-UI-Token": "list-test"})
    path = "/api/projects/demo/work"
    calls = []
    real = app.state.bridge.repository_choices

    def directories(project):
        calls.append(project)
        return real(project)

    monkeypatch.setattr(app.state.bridge, "repository_choices", directories)
    monkeypatch.setattr(run_policy, "history", lambda store, project: calls.append("estimates"))
    data = client.get(path + "?view=list").json()
    assert "repositories" not in data and "history" not in data
    assert client.get(path + "?rev=" + data["revision"]).json()["unchanged"]
    assert not calls
    assert client.get(path + "?view=directories").json() == [child.name]
    assert calls == ["demo"]
    assert client.get(path + "?view=estimates").json() is None
    assert calls == ["demo", "estimates"]
    assert client.get("/api/projects/unknown/work?view=estimates").is_error
