import asyncio
import json
import os

import pytest
from starlette.testclient import TestClient

from ccc_mcp.adapters.agents.copilot import CopilotRuntime, provider_config, workspace_path
from ccc_mcp.adapters.runtime_profiles import Network, Profiles, check_host, child_env
from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.interfaces.web import create_app


def model(**overrides):
    return dict({"name": "Local", "provider": "compatible", "url": "http://example.invalid/v1",
                 "model": "test-model"}, **overrides)


def test_byok_is_not_github_and_profiles_are_isolated(tmp_path, monkeypatch):
    store = Profiles(tmp_path)
    monkeypatch.setenv("HTTPS_PROXY", "http://ambient.invalid")
    monkeypatch.setenv("GITHUB_TOKEN", "private")
    direct = store.save("network", "", {"name": "direct", "mode": "direct"})
    proxied = store.save("network", "", {"name": "proxy", "mode": "proxy", "proxy": "http://proxy.invalid"})
    a = store.save("model", "", model(network=direct), default=True)
    b = store.save("model", "", model(network=proxied))
    for key in (a, b):
        active = CopilotRuntime(tmp_path, key)
        assert "GITHUB_TOKEN" not in active.env
        assert provider_config(active.model, active.secret) == {
            "type": "openai", "base_url": "http://example.invalid/v1", "wire_api": "completions"}
    assert "HTTPS_PROXY" not in store.resolve(None)[2]
    assert store.resolve(b)[2]["HTTPS_PROXY"] == "http://proxy.invalid"
    assert os.environ["HTTPS_PROXY"] == "http://ambient.invalid"
    with pytest.raises(BridgeError):
        store.remove(direct)
    with pytest.raises(BridgeError):
        store.resolve("deleted")


def test_secrets_do_not_round_trip_or_follow_edited_hosts(tmp_path, monkeypatch):
    vault = {}

    def secret(self, key, value=None):
        if value is not None:
            vault[key] = value
        return vault[key]

    monkeypatch.setattr(Profiles, "secret", secret)
    store = Profiles(tmp_path)
    key = store.save("model", "", model(auth="api_key"), "unique-private-value")
    assert "unique-private-value" not in json.dumps(store.state())
    assert b"unique-private-value" not in store.path.read_bytes()
    with pytest.raises(BridgeError):
        store.save("model", key, model(auth="api_key", url="https://other.invalid"))
    assert store.resolve(key)[3] == "unique-private-value"
    with pytest.raises(BridgeError):
        store.save("model", "", model(url="https://user:pw@example.invalid"))


def test_no_proxy_is_not_permission_and_workspace_cannot_escape(tmp_path):
    net = Network(name="n", mode="proxy", bypass="example.invalid", blocked="example.invalid")
    assert child_env(net)["NO_PROXY"] == "example.invalid"
    with pytest.raises(BridgeError):
        check_host(net, "https://example.invalid")
    for path in ("../outside", ".git/config", ".env", str(tmp_path.parent)):
        with pytest.raises(BridgeError):
            workspace_path(tmp_path, path)
    try:
        (tmp_path / "link").symlink_to(tmp_path.parent, target_is_directory=True)
    except OSError:
        pytest.skip("Symlinks unavailable to this account")
    with pytest.raises(BridgeError):
        workspace_path(tmp_path, "link/item")


def test_approval_refusal_cannot_be_replayed(tmp_path):
    key = Profiles(tmp_path).save("model", "", model())
    runtime = CopilotRuntime(tmp_path, key)
    runtime.root = tmp_path

    async def run():
        task = asyncio.create_task(runtime.approve(["write"], "file.py"))
        await asyncio.sleep(0)
        request = runtime.profiles.state()["pending"][0]["id"]
        runtime.profiles.decide(request, False)
        assert not await task
        with pytest.raises(BridgeError):
            runtime.profiles.decide(request, True)

    asyncio.run(run())


def test_console_profiles_chat_and_role_binding_without_sdk(bridge, monkeypatch):
    client = TestClient(create_app(bridge.home, token="test"))
    url = "/api/agent-runtime"
    assert client.post(url, json={}).status_code in (401, 403)
    client.headers.update({"X-CCC-UI-Token": "test"})
    response = client.post(url, json={"action": "save", "kind": "model", "data": model(), "default": True})
    key = response.json()["id"]
    chat = bridge.create_chat("demo", "copilot")
    assert chat["model"] == key
    assert bridge.update_chat("demo", chat["id"], "codex")["tool"] == "codex"
    goal = bridge.create_goal("demo", "Update the local documentation", title="Docs")
    settings = bridge.save_goal_role_settings("demo", goal["id"], {
        "roles": {"RD": {"provider": "copilot", "model": key}}})
    assert settings["roles"]["RD"]["model"] == key
    monkeypatch.setattr("ccc_mcp.adapters.runtime_profiles.sdk_version", lambda: None)
    assert not bridge._tool_installed("copilot")
    assert bridge.create_chat("demo", "claude")["tool"] == "claude"



def test_explicit_default_network_does_not_collide_with_permission(tmp_path):
    from ccc_mcp.interfaces.runtime import manage

    store = Profiles(tmp_path)
    store.save("network", "", {"name": "Direct", "mode": "direct"}, default=True)
    key = store.save("model", "", model())
    asyncio.run(manage(tmp_path, {"action": "settings", "data": {"network": "deny"}}))
    runtime = CopilotRuntime(tmp_path, key)
    assert runtime.prefs["network"] == "deny" and runtime.env["NO_PROXY"] == "*"


def test_github_and_byok_credentials_are_not_shared(tmp_path, monkeypatch):
    store = Profiles(tmp_path)
    vault = {"github": "account-token"}

    def secret(self, key, value=None):
        if value is not None:
            vault[key] = value
        return vault[key]

    monkeypatch.setattr(Profiles, "secret", secret)
    cloud = store.save("model", "", model(provider="github", auth="github", url=""))
    byok = store.save("model", "", model(auth="api_key"), "model-secret")
    assert store.resolve(cloud)[3] == "account-token"
    assert store.resolve(byok)[3] == "model-secret"
    assert provider_config(store.resolve(cloud)[0], "account-token") is None


@pytest.mark.parametrize(("provider", "calls", "metrics", "expected"), [
    ("github", [125000000, 3000000000], None, {"nano_aiu": 3125000000, "partial": False}),
    ("github", [0], None, {"nano_aiu": 0, "partial": False}),
    ("github", [5, None], ("complete", 15), {"nano_aiu": 15, "partial": False}),
    ("github", [5, None], None, {"nano_aiu": 5, "partial": True}),
    ("github", [], ("partial", 40), {"nano_aiu": 40, "partial": True}),
    ("github", [None], ("unavailable", 0), {}),
    ("github", [None], None, {}),
    ("vscode", [None], None, {}),
    ("vscode", [], None, {}),
    ("compatible", [None], None, None),
])
def test_project_chat_uses_reported_copilot_credits(tmp_path, monkeypatch, provider, calls, metrics, expected):
    import sys
    from types import SimpleNamespace as NS

    from ccc_mcp.adapters.agents import builtin_runtime

    monkeypatch.setitem(sys.modules, "copilot", NS(define_tool=None))
    monkeypatch.setattr(Profiles, "secret", lambda *_: "fake-account")
    profile = model() if provider == "compatible" else model(
        provider=provider, auth="github" if provider == "github" else "none", url="")
    runtime = builtin_runtime(tmp_path, Profiles(tmp_path).save("model", "", profile))
    runtime.root = tmp_path
    runtime.editor_provider = {}
    emitted, queries = [], []
    runtime.emit = lambda kind, text: emitted.append((kind, text))

    class Client:
        async def create_session(self, **options):
            self.rpc = NS(usage=self)
            return self

        def on(self, receive):
            self.receive = receive
            return lambda: None

        async def get_metrics(self, *, timeout):
            queries.append(timeout)
            if not metrics:
                raise TimeoutError
            return NS(ai_credits_status=NS(value=metrics[0]), total_nano_aiu=metrics[1])

        async def send(self, prompt):
            for amount in calls:
                self.receive(NS(type="assistant.usage", data=NS(
                    input_tokens=0 if provider == "vscode" else 70, output_tokens=0, cost=3,
                    copilot_usage=NS(total_nano_aiu=amount) if amount is not None else None)))
            self.receive(NS(type="assistant.message", data=NS(content="done")))
            self.receive(NS(type="session.idle", data=None))

    assert asyncio.run(runtime._turn(Client(), str(tmp_path), "hello", lambda: False)) == "done"
    assert queries == ([1] if provider == "github" and (not calls or None in calls) else [])
    usage = [json.loads(text) for kind, text in emitted if kind == "usage"]
    if expected is None:
        assert usage == [{"turn": {"input": 70, "output": 0}}]
    else:
        assert [kind for kind, _ in emitted] == ["text", "usage"]
        assert usage == [{"copilot": {"provider": provider, **expected}}]


def test_cancelled_session_aborts_and_never_falls_back(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace

    from ccc_mcp.infra.errors import AgentCancelled

    monkeypatch.setitem(sys.modules, "copilot", SimpleNamespace(define_tool=None))
    key = Profiles(tmp_path).save("model", "", model())
    runtime = CopilotRuntime(tmp_path, key)
    actions = []

    class Fake:
        async def start(self):
            actions.append("start")

        async def create_session(self, **options):
            assert options["provider"]["base_url"] == "http://example.invalid/v1"
            return self

        def on(self, receive):
            return lambda: actions.append("unsubscribed")

        async def send(self, prompt):
            actions.append("sent")

        async def abort(self):
            actions.append("abort")

        async def force_stop(self):
            actions.append("stop")

    monkeypatch.setattr(runtime, "client", lambda *_: Fake())
    with pytest.raises(AgentCancelled):
        asyncio.run(runtime.execute("hello", tmp_path / "workspace", lambda *_: None, lambda: True, 5))
    assert actions == ["start", "sent", "abort", "unsubscribed", "stop"]


def test_model_failure_stops_after_one_attempt(tmp_path, monkeypatch):
    key = Profiles(tmp_path).save("model", "", model())
    runtime = CopilotRuntime(tmp_path, key)
    attempts = []

    def fail(*args):
        attempts.append(runtime.model.url)
        raise RuntimeError("private-value")

    monkeypatch.setattr(runtime, "client", fail)
    with pytest.raises(BridgeError) as error:
        asyncio.run(runtime.execute("hello", tmp_path / "workspace", lambda *_: None, lambda: False, 5))
    assert "private-value" not in str(error.value)
    assert attempts == ["http://example.invalid/v1"]



def test_chat_continues_on_selected_model_with_shared_records(bridge, human, monkeypatch):
    bridge.authorize_project_local("demo")
    store = Profiles(bridge.home)
    keys = [store.save("model", "", model(model=name)) for name in ("first", "second")]
    chat = bridge.create_chat("demo", "copilot", keys[0])
    monkeypatch.setattr(bridge, "_tool_installed", lambda *_: True)
    calls = []

    async def answer(self, prompt, root, emit, cancelled, timeout):
        calls.append((self.model.model, prompt))
        emit("text", "answer-from-" + self.model.model)
        return "OK"

    monkeypatch.setattr(CopilotRuntime, "execute", answer)
    for key in keys:
        bridge.update_chat("demo", chat["id"], "copilot", key)
        turn = bridge.send_chat_message("demo", chat["id"], "check-record", spawn=False)["turns"][-1]
        bridge.run_chat_turn(turn["id"])
        result = bridge.get_chat("demo", chat["id"])
        assert result["turns"][-1]["status"] == "DONE", result["events"][-1]
    assert [c[0] for c in calls] == ["first", "second"]
    assert "answer-from-first" in calls[1][1]
    assert "建立可跨 Session 恢復的測試專案" in calls[1][1]


def test_github_account_catalog_and_login_are_separate_from_byok(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from ccc_mcp.interfaces.runtime import manage

    class Client:
        async def start(self):
            pass

        async def get_auth_status(self):
            return SimpleNamespace(isAuthenticated=True)

        async def list_models(self):
            return [SimpleNamespace(id="authorized", capabilities=SimpleNamespace(
                supports=SimpleNamespace(vision=True)))]

        async def force_stop(self):
            pass

    monkeypatch.setattr(Profiles, "secret", lambda self, key: "oauth-value" if key == "github" else "")
    monkeypatch.setattr(CopilotRuntime, "client", lambda self, *_: Client() if self.secret == "oauth-value" else None)
    result = asyncio.run(manage(tmp_path, {"action": "models", "id": "github-account"}))
    assert result == {"models": [{"id": "authorized", "vision": True}]}
    assert "oauth-value" not in json.dumps(Profiles(tmp_path).state())



def test_builtin_planner_and_worker_pin_the_selected_model(bridge, human, monkeypatch):
    from ccc_mcp.core.models import AgentReport
    from ccc_mcp.worker import run_execution

    bridge.authorize_project_local("demo")
    monkeypatch.setattr(bridge, "_tool_installed", lambda *_: True)
    profiles = Profiles(bridge.home)
    first = profiles.save("model", "", model(model="first"), default=True)
    planner = bridge._planning_settings("demo", "copilot", "real")
    assert planner["model"] == first and planner["quota_fallback"] is None
    bridge.configure_role("demo", "SA", "copilot")
    bridge.create_task("demo", "Analyze")
    queued = bridge.dispatch_agent("demo", "TASK-0001", "auto", "SA",
                                   bridge.latest("demo")["version"], "Perform role")
    profiles.save("model", "", model(model="second"), default=True)
    calls = []

    async def answer(self, prompt, root, emit, cancelled, timeout):
        calls.append((self.model.model, self.readonly))
        emit("tool", "view demo.py")
        emit("usage", json.dumps({"turn": {"input": 3, "output": 2}}))
        return AgentReport(summary="Observed source", next_action="PM refine context").model_dump_json()

    monkeypatch.setattr(CopilotRuntime, "execute", answer)
    run_execution(bridge, queued["execution_id"])
    result = bridge.get_task_result("demo", "TASK-0001")[-1]
    assert calls == [("first", True)], str(result)[:300]
    assert "view demo.py" in result["options"]["activity"]
    assert result["status"] == "SUCCEEDED", result.get("error")


def test_proxy_approval_and_stream_hide_private_values(tmp_path, monkeypatch):
    store = Profiles(tmp_path)
    vault = {}

    def secret(self, key, value=None):
        if value is not None:
            vault[key] = value
        return vault[key]

    monkeypatch.setattr(Profiles, "secret", secret)
    profile = store.save("network", "", dict(name="proxy", mode="proxy", proxy="http://example.invalid",
                                               username="user"), "proxy/pass")
    key = store.save("model", "", model(network=profile, auth="api_key"), "model-private")
    runtime = CopilotRuntime(tmp_path, key)
    assert runtime.clean("proxy%2Fpass model-private proxy/pass") == "[redacted] [redacted] [redacted]"
    for value in vault.values():
        assert value.encode() not in store.path.read_bytes()

