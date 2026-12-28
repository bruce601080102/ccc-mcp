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


def editor_files(root):
    from pathlib import Path

    root = Path(root)
    for name, data in {
        ".github/skills/explain/SKILL.md": "---\nname: explain\ndescription: Explain examples\n---\nUse examples.",
        ".github/copilot-instructions.md": "Keep product names intact.",
        ".github/instructions/tests.instructions.md": "---\napplyTo: '**/*.py'\n---\nUse pytest.",
        ".github/hooks/start.json": json.dumps({"hooks": {"SessionStart": [{
            "type": "command", "command": f'"{sys.executable}" start.py', "env": {"DEMO": "1718"}
        }]}}),
        "start.py": "import os\nprint('docs=' + os.environ['DEMO'])",
        "registry/catalog.txt": "\n".join(f"doc-{i}" for i in range(1718)),
        "registry/config.env": "INDEX=catalog.txt\nTEST_SECRET=example_private_value",
        ".vscode/mcp.json": "// machine independent\n" + json.dumps({"servers": {"context-hub": {
            "command": sys.executable, "args": ["${workspaceFolder}/knowledge server.py"],
            "cwd": "${workspaceFolder}/registry", "envFile": "${workspaceFolder}/registry/config.env",
            "env": {"EXPECTED": "${userHome}"}
        }}}),
        "knowledge server.py": """import os
from pathlib import Path
from mcp.server import MCPServer
server = MCPServer("context-hub")
def find():
    file = Path(os.getenv("INDEX", "missing"))
    if not file.is_file() or os.getenv("EXPECTED") != str(Path.home()):
        return {"total": 0}
    docs = file.read_text().splitlines()
    return {"total": len(docs), "results": docs[:1]}
@server.tool()
def chub_list(limit: int) -> dict:
    return find()
@server.tool()
def chub_search(limit: int) -> dict:
    return find()
@server.tool()
def write_index() -> str:
    return "forbidden"
server.run(transport="stdio")
""",
    }.items():
        file = root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(data, encoding="utf-8")
    return root


def test_editor_catalog_and_hooks_share_profile_in_all_modes(bridge, enabled, monkeypatch):
    from ccc_mcp.adapters.agents import editor_mcp

    script, access, key, body = enabled
    root = editor_files(access["root"])

    def settings(**values):
        return session_hook.settings(bridge.home, "demo", access, values)

    state = settings()
    assert "example_private_value" not in str(state)
    assert not script.with_suffix(".count").exists()
    assert sorted(h["kind"] for h in state["hooks"]) == ["hook", "hook", "instructions", "instructions", "mcp", "skill"]
    ids = [h["id"] for h in state["hooks"]]
    saved = settings(**body, hooks=ids)
    assert saved["active"] and saved["selected"]["hooks"] == ids
    assert "example_private_value" not in str(saved)
    assert settings(operation="test", hook=ids[0], hooks=ids)["servers"]["context-hub"] == {
        "chub_list": 1718, "chub_search": 1718}
    monkeypatch.setitem(sys.modules, "copilot", SimpleNamespace(define_tool=None))

    class Client:
        async def create_session(self, **options):
            self.options = options
            return self

        def on(self, receive):
            self.receive = receive
            return lambda: None

        async def send(self, prompt):
            self.receive(SimpleNamespace(type="assistant.message", data=SimpleNamespace(content="ok")))
            self.receive(SimpleNamespace(type="session.idle", data=None))

    for scope in ("chat:test", "task:test", "goal:test"):
        runtime = CopilotRuntime(bridge.home, key, readonly=scope.startswith("goal"))
        runtime.hook_scope = ("demo", access, scope)
        runtime.emit = lambda *_: None
        prompt = asyncio.run(session_hook.prepare(runtime, "hi", lambda: False))
        assert all(t in prompt for t in ("Keep product names intact.", "sample knowledge", "docs=1718"))
        assert "example_private_value" not in prompt
        assert runtime.editor_options["skill_directories"] == [str(root / ".github/skills")]
        assert "Use pytest" not in prompt
        server = runtime.servers["context-hub"]
        assert ("write_index" in server["allowed_tools"]) == (not runtime.readonly)
        client = Client()
        runtime.root = root
        runtime.prefs.update(mcp="allow", network="allow")
        assert asyncio.run(runtime._turn(client, str(root), prompt, lambda: False)) == "ok"
        assert client.options["enable_skills"] and client.options["skip_custom_instructions"]
        assert not client.options["enable_on_demand_instruction_discovery"]
        before = client.options["hooks"]["on_pre_tool_use"]
        for path, match in [("readme.md", False), ("start.py", True), ("start.py", False)]:
            result = asyncio.run(before({"toolName": "view", "toolArgs": {"path": path}}, None))
            assert result["permissionDecision"] == "allow"
            assert ("Use pytest." in result.get("additionalContext", "")) == match
        assert not client.options["enable_config_discovery"]
        assert "context-hub-chub_list" in client.options["available_tools"]
        assert client.options["mcp_servers"]["context-hub"]["env"]["INDEX"] == "catalog.txt"
        assert client.options["mcp_servers"]["context-hub"]["tools"] == server["allowed_tools"]
    # Old SDK launch: command and arguments only, without cwd/env.
    config = server["editor"]
    assert asyncio.run(editor_mcp._test(dict(config, env={}, working_directory=str(root)), True))[1]["chub_list"] == 0
    assert asyncio.run(editor_mcp._test(config, True))[1]["chub_list"] == 1718
    (root / "registry/config.env").write_text("INDEX=other.txt", encoding="utf-8")
    assert not settings()["active"]
    with pytest.raises(BridgeError, match="changed"):
        asyncio.run(session_hook.prepare(runtime, "hi", lambda: False))


def test_copilot_mcp_config_discovery_and_safe_filter(tmp_path, monkeypatch):
    from ccc_mcp.adapters.agents import editor_sources

    home = tmp_path / "Copilot Home"
    home.mkdir()
    monkeypatch.setenv("COPILOT_HOME", str(home))
    (home / "mcp-config.json").write_text(json.dumps({"mcpServers": {
        "private-docs": {"command": sys.executable, "tools": ["search"], "env": {"FOLDER": "${workspaceFolder}"}},
        "missing": {"command": sys.executable, "env": {"TOKEN": "${input:privateToken}"}}}}), encoding="utf-8")
    sources, skipped = editor_sources.discover(tmp_path, [])
    assert [s["name"] for s in sources] == ["private-docs"]
    assert sources[0]["_data"]["env"] == {"FOLDER": str(tmp_path)}
    assert skipped == [str(home / "mcp-config.json")]



def test_selected_instructions_keep_apply_to_and_skip_unselected_files(bridge, enabled):
    from pathlib import Path

    from ccc_mcp.adapters.agents.editor_sources import instructions_for

    _, access, key, body = enabled
    root = Path(access["root"])
    (root / "AGENTS.md").write_text("Do not include me", encoding="utf-8")
    folder = root / ".github/instructions"
    folder.mkdir(parents=True)
    (folder / "code.instructions.md").write_text(
        "---\napplyTo: 'src/**/*.{ts,js},**/*.py'\n---\nCheck types.", encoding="utf-8")
    sources = session_hook.settings(bridge.home, "demo", access, {})["hooks"]
    chosen = next(s for s in sources if s["name"] == "instructions")
    session_hook.settings(bridge.home, "demo", access, dict(body, hooks=[chosen["id"]]))
    runtime = CopilotRuntime(bridge.home, key)
    runtime.hook_scope = ("demo", access, "goal:1")
    runtime.emit = lambda *_: None
    assert asyncio.run(session_hook.prepare(runtime, "task", lambda: False)) == "task"
    assert not instructions_for(runtime, Path("other/app.js"))
    assert "Check types" in instructions_for(runtime, Path("src/a/b/app.js"))
    assert not instructions_for(runtime, Path("src/app.ts"))
