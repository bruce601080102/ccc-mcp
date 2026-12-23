import asyncio
import json
import sys
from types import SimpleNamespace

import pytest

from ccc_mcp.adapters.agents.copilot import CopilotRuntime
from ccc_mcp.adapters.runtime_profiles import Profiles
from ccc_mcp.adapters.vscode_import import import_settings
from ccc_mcp.infra.errors import AgentCancelled, BridgeError
from ccc_mcp.interfaces.runtime import manage


@pytest.fixture
def vault(monkeypatch):
    values = {}

    def secret(self, key, value=None):
        if value is not None:
            if value:
                values[key] = value
            else:
                values.pop(key, None)
        return values.get(key, "")

    monkeypatch.setattr(Profiles, "secret", secret)
    return values


def group():
    return {"name": "Inkling", "vendor": "customendpoint", "apiKey": "sample-secret",
            "settings": {"mini": {"reasoningEffort": "medium"}},
            "models": [{"id": "mini", "name": "Inkling Mini", "apiType": "chat-completions",
                        "url": "http://local.invalid/v1/chat/completions",
                        "requestHeaders": {"X-Org": "private-header"},
                        "supportsReasoningEffort": ["none", "minimal", "low", "medium", "high", "max"],
                        "contextWindow": 300000, "maxInputTokens": 240000, "maxOutputTokens": 32768,
                        "modelOptions": {"temperature": 1}, "vision": True}]}


def test_vscode_jsonc_to_chat_role_and_sdk(bridge, vault, monkeypatch, tmp_path):
    settings = """{ // office
       "http.proxy":"http://office.invalid:3128", "http.proxySupport":"override",
       "http.noProxy":["*.invalid","::1",], "http.proxyStrictSSL":false,
       "chat.verbose":true, /* keep TLS */ }"""
    result = asyncio.run(manage(bridge.home, {"action": "import", "models": json.dumps([group()]),
                                             "settings": settings}))
    assert result == {"models": 1, "network": True,
                      "skipped": ["chat.verbose", "http.proxyStrictSSL", "modelOptions", "vision"]}
    store = Profiles(bridge.home)
    assert all(v.encode() not in store.path.read_bytes() for v in vault.values())
    assert "private-header" not in json.dumps(store.state())
    model = bridge.builtin_models()[0]
    key = model["id"]
    assert model["default_effort"] == "medium"
    assert bridge.create_chat("demo", "copilot", key, "max")["effort"] == "max"
    with pytest.raises(BridgeError):
        bridge.create_chat("demo", "copilot", key, "xhigh")
    goal = bridge.create_goal("demo", "Test level")["id"]
    saved = bridge.save_goal_role_settings("demo", goal, {
        "roles": {"RD": {"provider": "copilot", "model": key, "effort": "minimal"}}})
    assert saved["roles"]["RD"]["effort"] == "minimal"
    runtime = CopilotRuntime(bridge.home, key)
    assert "HTTP_PROXY" not in runtime.env and "NODE_TLS_REJECT_UNAUTHORIZED" not in runtime.env
    assert "private-header" not in runtime.clean("private-header")
    monkeypatch.setitem(sys.modules, "copilot", SimpleNamespace(define_tool=None))
    seen = {}

    class Client:
        async def start(self):
            pass

        async def create_session(self, **options):
            seen.update(options)
            return self

        def on(self, receive):
            return lambda: None

        async def send(self, prompt):
            pass

        async def abort(self):
            pass

        async def force_stop(self):
            pass

    monkeypatch.setattr(runtime, "client", lambda *_: Client())
    with pytest.raises(AgentCancelled):
        asyncio.run(runtime.execute("hello", tmp_path / "workspace", lambda *_: None, lambda: True, 5))
    assert seen["reasoning_effort"] == "medium"
    assert seen["provider"] == {"type": "openai", "base_url": "http://local.invalid/v1",
                                "headers": {"X-Org": "private-header"}, "wire_api": "completions",
                                "api_key": "sample-secret", "max_prompt_tokens": 240000,
                                "max_context_window_tokens": 300000, "max_output_tokens": 32768}
    store.remove(key)
    assert not vault


def test_invalid_second_model_rolls_back_profiles_and_credentials(tmp_path, vault):
    store = Profiles(tmp_path)
    data = group()
    data["models"].append({"id": "bad", "url": "file:///private"})
    with pytest.raises(BridgeError):
        import_settings(store, json.dumps(data), '{"http.proxy":"http://proxy.invalid"}')
    assert not store.state()["profiles"] and not vault


def test_headers_are_not_sent_to_a_changed_endpoint(tmp_path, vault):
    store = Profiles(tmp_path)
    import_settings(store, json.dumps(group()))
    data = store.state()["profiles"][0]
    key = data.pop("id")
    data.pop("kind")
    data["url"] = "http://other.invalid"
    with pytest.raises(BridgeError):
        store.save("model", key, data, "new-key")
    store.save("model", key, data, "new-key", headers={})
    assert not CopilotRuntime(tmp_path, key).headers


def test_import_office_default_routes_github_and_local_models_separately(tmp_path, vault, monkeypatch):
    settings = "\u00a0" + r'''
        "http.proxy": "[http://proxy.invalid:8080](http://proxy.invalid:8080)",
        "http.proxySupport": "override",
        "http.proxyStrictSSL": false,
        "http.useLocalProxyConfiguration": false,
        "http.noProxy": ["localhost", "127.0.0.1", "::1", "\*.internal.test", "*corp.test", "192.0.2.7"],
    '''
    monkeypatch.setenv("HTTPS_PROXY", "http://wrong.invalid")
    result = asyncio.run(manage(tmp_path, {"action": "import", "settings": settings, "default_network": True}))
    assert result == {"models": 0, "network": True, "skipped": ["http.proxyStrictSSL"]}
    store = Profiles(tmp_path)
    vault["github"] = "example"
    cloud = store.resolve("github-account")[2]
    assert cloud["HTTP_PROXY"] == cloud["HTTPS_PROXY"] == "http://proxy.invalid:8080"
    assert "NODE_TLS_REJECT_UNAUTHORIZED" not in cloud
    for host in ("localhost", "127.0.0.1", "[::1]", "192.0.2.7", "model.internal.test", "dev.corp.test"):
        key = store.save("model", "", dict(provider="compatible", name=host, model="mini",
                                           url=f"http://{host}:8000/v1", auth="none"))
        local = store.resolve(key)[2]
        assert local["NO_PROXY"] == "*" and "HTTP_PROXY" not in local and "HTTPS_PROXY" not in local
    asyncio.run(manage(tmp_path, {"action": "import", "settings": '{"http.proxy":"http://other.invalid"}'}))
    assert store.resolve("github-account")[2] == cloud
