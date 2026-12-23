import asyncio
import json
import sys
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from ccc_mcp.adapters.agents import session_hook
from ccc_mcp.adapters.agents.copilot import CopilotRuntime
from ccc_mcp.adapters.runtime_profiles import Profiles
from ccc_mcp.infra.errors import AgentCancelled, BridgeError
from ccc_mcp.interfaces.web import create_app


def hook_files(tmp_path, monkeypatch):
    folder = tmp_path / "copilot" / "hooks"
    folder.mkdir(parents=True)
    script = tmp_path / "knowledge hook.py"
    script.write_text('''import json,sys,os
from pathlib import Path
assert "GITHUB_TOKEN" not in os.environ
event = json.load(sys.stdin)
assert event["source"] == "startup" and "initialPrompt" not in event
with Path(__file__).with_suffix(".count").open("a") as f: f.write("x")
print(json.dumps({"additionalContext": "sample knowledge"}))
''', encoding="utf-8")
    config = {"hooks": {"sessionStart": [{"type": "command", "command": f'python "{script.as_posix()}"'}]}}
    (folder / "knowledge.json").write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setenv("COPILOT_HOME", str(folder.parent))
    monkeypatch.setattr(session_hook, "shutil", SimpleNamespace(which=lambda _: sys.executable))
    return script


@pytest.fixture
def enabled(bridge, human, tmp_path, monkeypatch):
    script = hook_files(tmp_path, monkeypatch)
    bridge.authorize_project_local("demo")
    store = Profiles(bridge.home)
    key = store.save("model", "", dict(name="Local", provider="compatible", model="demo", url="http://local.invalid/v1"))
    access = bridge.get_project_access("demo")
    state = session_hook.settings(bridge.home, "demo", access, {})
    body = dict(operation="enable", hook=state["hooks"][0]["id"], model=key, signature=state["models"][0]["signature"])
    assert session_hook.settings(bridge.home, "demo", access, body)["active"]
    return script, access, key, body


def test_chat_hook_runs_once_and_deletion_drops_cache(bridge, enabled, monkeypatch):
    script, access, key, body = enabled
    count = script.with_suffix(".count")
    prompts = []
    monkeypatch.setattr(bridge, "_tool_installed", lambda *_: True)
    monkeypatch.setenv("GITHUB_TOKEN", "should-not-inherit")

    async def reply(self, client, folder, prompt, cancelled):
        prompts.append(prompt)
        self.emit("text", "done")
        return "done"

    class Client:
        async def start(self):
            pass

        async def force_stop(self):
            pass

    monkeypatch.setattr(CopilotRuntime, "client", lambda *_: Client())
    monkeypatch.setattr(CopilotRuntime, "_turn", reply)
    assert not count.exists()
    chat = bridge.create_chat("demo", "copilot", key)["id"]
    for text in ("first", "next"):
        turn = bridge.send_chat_message("demo", chat, text, spawn=False)["turns"][-1]
        bridge.run_chat_turn(turn["id"])
        result = bridge.get_chat("demo", chat)
        assert result["turns"][-1]["status"] == "DONE", result["turns"][-1]
        assert prompts[-1].count("sample knowledge") == 1
        assert "sample knowledge" not in str(result["events"])
        assert count.read_text() == "x"
    assert "Reused startup context" in str(result["events"])
    bridge.delete_chat("demo", chat)
    with Profiles(bridge.home).db() as db:
        assert not db.execute("SELECT 1 FROM startup_cache").fetchone()


def test_session_hook_does_not_follow_model_project_or_modified_code(bridge, enabled):
    script, access, key, body = enabled
    runtime = CopilotRuntime(bridge.home, key)
    runtime.emit = lambda *_: None

    def invoke(project="demo", scope="task:1", cancelled=False):
        runtime.hook_scope = (project, access, scope)
        return asyncio.run(session_hook.prepare(runtime, "question", lambda: cancelled))

    assert invoke(project="another") == "question"
    with pytest.raises(AgentCancelled):
        invoke(cancelled=True)
    assert not script.with_suffix(".count").exists()
    assert "sample knowledge" in invoke()
    assert "sample knowledge" in invoke()
    assert "sample knowledge" in invoke(scope="goal:1")
    assert script.with_suffix(".count").read_text() == "xx"
    runtime.model.url = "https://different.invalid/v1"
    with pytest.raises(BridgeError, match="changed"):
        invoke()
    runtime.model.url = "http://local.invalid/v1"
    script.write_text("print('changed')", encoding="utf-8")
    with pytest.raises(BridgeError, match="changed"):
        invoke()
    with pytest.raises(BridgeError, match="changed"):
        session_hook.settings(bridge.home, "demo", access, body)
    session_hook.settings(bridge.home, "demo", access, {"operation": "disable"})
    assert invoke() == "question"


def test_hook_local_test_reports_only_count_and_blocks_untrusted_commands(bridge, enabled):
    script, access, key, body = enabled
    client = TestClient(create_app(bridge.home, token="test"))
    request = dict(body, action="session_hook", operation="test", project="demo")
    assert client.post("/api/agent-runtime", json=request).status_code in (401, 403)
    client.headers.update({"X-CCC-UI-Token": "test"})
    assert client.post("/api/agent-runtime", json=request).json() == {"characters": len("sample knowledge")}
    config = script.parent / "copilot" / "hooks" / "knowledge.json"
    data = json.loads(config.read_text())
    data["hooks"]["sessionStart"][0]["command"] += " && other-command"
    config.write_text(json.dumps(data), encoding="utf-8")
    assert not client.post("/api/agent-runtime", json=request).is_success
    assert not session_hook.settings(bridge.home, "demo", access, {})["hooks"]
    assert script.with_suffix(".count").read_text() == "x"


def test_hook_context_formats_and_limits():
    assert session_hook._context('{"hookSpecificOutput":{"additionalContext":"info"}}') == "info"
    assert session_hook._context("  參考資料\n") == "參考資料"
    assert session_hook._context("") == ""
    assert session_hook._context("{}") == ""
    for bad in ('{"continue":false}', "ghp_" + "a" * 40, '{"additionalContext":123}'):
        with pytest.raises(ValueError):
            session_hook._context(bad)
    with pytest.raises(BridgeError):
        session_hook._context("x" * 8193)


def test_hook_script_error_does_not_leak_output_or_call_model(bridge, enabled, monkeypatch):
    script, access, key, body = enabled
    script.write_text("import sys\nprint('private')\nsys.exit(1)", encoding="utf-8")
    state = session_hook.settings(bridge.home, "demo", access, {})
    session_hook.settings(bridge.home, "demo", access, dict(body, hook=state["hooks"][0]["id"]))
    runtime = CopilotRuntime(bridge.home, key)
    runtime.hook_scope = ("demo", access, "chat:test")
    events = []
    runtime.emit = lambda *entry: events.append(entry)
    with pytest.raises(BridgeError, match="startup hook failed") as exc:
        asyncio.run(session_hook.prepare(runtime, "question", lambda: False))
    assert "private" not in str(exc.value) + str(events)
