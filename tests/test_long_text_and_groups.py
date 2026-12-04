# ruff: noqa: UP031
"""Long requirements are taken whole; unfinished work can be deleted; projects can be grouped."""

import pytest
from starlette.testclient import TestClient
from test_goal_planner import good_plan

from ccc_mcp.core.goal_plan import validate_plan
from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.interfaces.web import create_app


def client(bridge):
    made = TestClient(create_app(bridge.home, token="t"), base_url="http://127.0.0.1")
    made.headers["X-CCC-UI-Token"] = "t"
    return made


def test_fifty_thousand_characters_are_taken_whole(bridge):
    long = "範本" * 25_000
    goal = bridge.create_goal("demo", long)
    assert goal["requirement"] == long
    plan = good_plan()
    plan["phases"][0]["scope"] = long
    flows = {item["id"] for item in bridge.workflow_catalog("demo")["workflows"]}
    assert validate_plan(plan, known_workflows=flows).phases[0].scope == long
    with pytest.raises(BridgeError, match="at most 100000"):
        bridge.create_goal("demo", "x" * 100_001)


def test_an_unfinished_task_is_deleted_only_when_asked_to_stop_it_first(bridge):
    task = bridge.create_task("demo", "do a thing")["id"]
    with pytest.raises(BridgeError, match="Stop or finish"):
        bridge.delete_task("demo", task)
    bridge.delete_task("demo", task, stop_first=True)
    assert task not in [item["id"] for item in bridge.list_tasks("demo")]


def test_a_draft_goal_deleted_with_stop_first_is_gone(bridge):
    goal = bridge.create_goal("demo", "do a thing")["id"]
    answer = client(bridge).post(f"/api/projects/demo/goals/{goal}/delete", json={"stop": True})
    assert answer.status_code == 200, answer.text
    assert goal not in [item["id"] for item in bridge.list_goals("demo")]


def test_projects_are_grouped_by_the_person(bridge):
    web = client(bridge)
    assert web.get("/api/project-grouping").json() == {"groups": []}
    saved = web.post("/api/project-grouping", json={"groups": [{"name": " 工作 ", "projects": ["demo"]}]})
    assert saved.json() == {"groups": [{"name": "工作", "projects": ["demo"]}]}
    assert web.get("/api/project-grouping").json() == saved.json()
    for bad in ([{"name": "", "projects": []}], [{"name": "a", "projects": ["nope"]}],
                [{"name": "a", "projects": ["demo"]}, {"name": "b", "projects": ["demo"]}],
                [{"name": "a", "projects": []}, {"name": "A", "projects": []}]):
        assert web.post("/api/project-grouping", json={"groups": bad}).status_code >= 400, bad
    assert web.get("/api/project-grouping").json() == saved.json()


def test_each_project_counts_what_is_running_waiting_and_failed(bridge):
    web = client(bridge)
    assert web.get("/api/project-activity").json() == {}
    bridge.create_goal("demo", "not planned yet")
    task = bridge.create_task("demo", "do a thing")["id"]
    assert bridge.project_activity() == {"demo": {"running": 0, "waiting": 2, "failed": 0}}

    def step(status, adapter="fake"):
        bridge.store.execute("DELETE FROM agent_executions")
        bridge.store.execute(
            "INSERT INTO agent_executions(id,project_id,task_id,agent,role,context_version,instruction,adapter,"
            "options,status,package,created) VALUES('EXEC-1','demo',?,'codex','RD',1,'do',?,'{}',?,'{}','now')",
            (task, adapter, status))
        return web.get("/api/project-activity").json()["demo"]

    assert step("RUNNING") == {"running": 1, "waiting": 1, "failed": 0}
    assert step("RUNNING", "interactive") == {"running": 0, "waiting": 2, "failed": 0}    # waits for ChatGPT
    assert step("FAILED") == {"running": 0, "waiting": 1, "failed": 1}
    bridge.delete_task("demo", task, stop_first=True)
    assert bridge.project_activity() == {"demo": {"running": 0, "waiting": 1, "failed": 0}}
