"""A task keeps the AI tools it started with; a person can move one role of it to another tool."""

import portalocker
import pytest
from starlette.testclient import TestClient

from ccc_mcp.infra.errors import BridgeError, PermissionDenied
from ccc_mcp.interfaces.web import create_app


@pytest.fixture
def task(bridge, human, monkeypatch):
    # nothing is run here: whether this machine has the Codex or Claude CLI must not matter (CI has neither)
    monkeypatch.setattr(type(bridge), "_tool_installed", staticmethod(lambda provider: True))
    bridge.authorize_project_local("demo")
    bridge.configure_workflow("demo", "standard")
    bridge.configure_role("demo", "RD", "claude")
    started = bridge.start_project_request("demo", "Add the export button", adapter="fake")
    return bridge, started["workstream"]["id"]


def tool_of(bridge, task_id, role):
    return bridge._task_agent_settings("demo", task_id, role)["provider"]


def test_changing_the_team_does_not_reach_a_task_but_changing_the_task_does(task):
    bridge, task_id = task
    bridge.configure_role("demo", "RD", "chatgpt")
    assert tool_of(bridge, task_id, "RD") == "claude", "the task keeps what it started with"

    got = bridge.change_task_tool("demo", task_id, "RD", "chatgpt")

    assert got == {"task_id": task_id, "role": "RD", "provider": "chatgpt", "redone": False}
    assert tool_of(bridge, task_id, "RD") == "chatgpt"
    assert tool_of(bridge, task_id, "SA") != "chatgpt", "only that role moves"
    steps = bridge.get_task_status("demo", task_id)["brief"]["workflow"]["steps_detail"]
    assert [s["provider"] for s in steps if s["role"] == "RD"] == ["chatgpt"]


def test_the_person_can_choose_the_model_and_thinking_level_with_the_tool(task):
    bridge, task_id = task
    bridge.change_task_tool("demo", task_id, "RD", "codex", runtime={"model": "gpt-test", "effort": "high"})
    got = bridge._task_agent_settings("demo", task_id, "RD")
    assert (got["provider"], got["model"], got["effort"]) == ("codex", "gpt-test", "high")
    step = next(s for s in bridge.get_task_status("demo", task_id)["brief"]["workflow"]["steps_detail"] if s["role"] == "RD")
    assert (step["model"], step["effort"]) == ("gpt-test", "high")
    # "Default" for both means the tool's own, not what was chosen before
    bridge.change_task_tool("demo", task_id, "RD", "codex", runtime={"model": None, "effort": None})
    got = bridge._task_agent_settings("demo", task_id, "RD")
    assert (got["model"], got["effort"]) == (None, None)
    # ChatGPT's are picked in ChatGPT: whatever is sent is not kept; a level a tool does not have is refused
    bridge.change_task_tool("demo", task_id, "RD", "chatgpt", runtime={"model": "x", "effort": "high"})
    got = bridge._task_agent_settings("demo", task_id, "RD")
    assert (got["provider"], got["model"], got["effort"]) == ("chatgpt", None, None)
    with pytest.raises(BridgeError):
        bridge.change_task_tool("demo", task_id, "RD", "codex", runtime={"effort": "nonsense"})


def test_a_working_step_is_ended_and_done_again_with_the_new_tool_only_when_asked(task):
    bridge, task_id = task
    first = bridge.store.one("SELECT id,role FROM agent_executions WHERE task_id=?", (task_id,))
    assert first["role"] == "SA"
    assert bridge.change_task_tool("demo", task_id, "SA", "chatgpt")["redone"] is False
    assert bridge.store.one("SELECT status FROM agent_executions WHERE id=?", (first["id"],))["status"] == "QUEUED"

    got = bridge.change_task_tool("demo", task_id, "SA", "chatgpt", redo_now=True)

    assert got["redone"] is True
    rows = bridge.store.all("SELECT id,status,adapter,agent,options FROM agent_executions WHERE task_id=? ORDER BY created",
                            (task_id,))
    assert rows[0]["status"] == "CANCELLED" and len(rows) == 2
    assert rows[1]["agent"] == "chatgpt", "the new step is done by the new tool"
    assert bridge.task("demo", task_id)["state"] not in ("CANCELLED", "REJECTED"), "the task goes on"


def test_nothing_new_starts_while_the_old_tool_still_holds_the_step(task, monkeypatch):
    bridge, task_id = task
    execution = bridge.store.one("SELECT id FROM agent_executions WHERE task_id=?", (task_id,))["id"]
    bridge.store.execute("UPDATE agent_executions SET status='RUNNING' WHERE id=?", (execution,))
    path = bridge.home / "locks" / f"{execution}.lock"
    path.parent.mkdir(exist_ok=True)
    monkeypatch.setattr(type(bridge), "_end_step_to_change_tool",
                        lambda self, p, e, wait_seconds=0.4, real=type(bridge)._end_step_to_change_tool: real(self, p, e, 0.4))
    with portalocker.Lock(path, timeout=0):                       # its worker has not let go yet
        with pytest.raises(BridgeError, match="still stopping"):
            bridge.change_task_tool("demo", task_id, "SA", "chatgpt", redo_now=True)
    assert len(bridge.store.all("SELECT id FROM agent_executions WHERE task_id=?", (task_id,))) == 1
    assert tool_of(bridge, task_id, "SA") == "chatgpt", "the choice itself is saved"


def test_only_sensible_changes_are_accepted_and_only_from_the_console(task):
    bridge, task_id = task
    bridge.change_task_tool("demo", task_id, "RD", "gemini")
    assert tool_of(bridge, task_id, "RD") == "gemini"
    for role, tool in (("RD", "unknown-cli"), ("NOPE", "chatgpt")):
        with pytest.raises(BridgeError):
            bridge.change_task_tool("demo", task_id, role, tool)
    client = TestClient(create_app(bridge.home, token="t"))
    url = f"/api/projects/demo/tasks/{task_id}/tool"
    assert client.post(url, json={"role": "RD", "tool": "chatgpt"}).status_code == 401
    assert client.post(url, json={"role": "RD", "tool": "chatgpt"}, headers={"X-CCC-UI-Token": "t"}).json()["provider"] == "chatgpt"
    bridge.cancel_task("demo", task_id)
    with pytest.raises(PermissionDenied):
        bridge.change_task_tool("demo", task_id, "RD", "claude")


def test_no_mcp_tool_can_change_a_tasks_tools(bridge):
    import asyncio

    from ccc_mcp.interfaces.server import create_server

    names = [tool.name for tool in asyncio.run(create_server(bridge.home).list_tools())]
    assert "change_task_tool" not in names and not any(name.endswith("_task_tool") for name in names), names
