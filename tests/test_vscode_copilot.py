import asyncio
import base64
import io
import json
import os
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

import httpx
import pytest

from ccc_mcp.adapters import vscode_copilot
from ccc_mcp.adapters.agents.copilot import CopilotRuntime
from ccc_mcp.adapters.copilot_quota import CopilotPlan
from ccc_mcp.adapters.runtime_profiles import Profiles
from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.interfaces.runtime import manage

MODEL = dict(provider="vscode", name="VS Code Copilot", model="test-model")


def test_editor_profiles_are_local_only(tmp_path):
    store = Profiles(tmp_path)
    for override in ({"url": "https://example.invalid"}, {"auth": "github"}, {"auth": "api_key"},
                     {"network": "office"}):
        with pytest.raises(BridgeError):
            store.save("model", "", MODEL | override)
    for kwargs in ({"headers": {"X-Test": "key"}}, {"secret": "key"}):
        with pytest.raises(BridgeError):
            store.save("model", "", MODEL, **kwargs)


async def test_extension_download_has_manifest_and_code(tmp_path):
    response = await manage(tmp_path, {"action": "vscode_extension"})
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(response["vsix"]))) as archive:
        meta = json.loads(archive.read("extension/package.json"))
        assert archive.read("extension/" + meta["icon"]).startswith(b"\x89PNG")
        assert meta["capabilities"]["untrustedWorkspaces"]["supported"] is False
        assert meta["name"] in archive.read("extension.vsixmanifest").decode()
        assert all("extension/" + name in archive.namelist()
                   for name in ("server.js", "quota.js", "chat.js", "extension.js", "LICENSE.txt"))


async def test_stale_listener_does_not_receive_prompts_or_credentials(tmp_path, monkeypatch):
    key = b"a" * 64
    monkeypatch.setattr(vscode_copilot, "_descriptor", lambda: ("http://127.0.0.1:1234/v1", key))
    seen = []

    async def reply(self, request, **kwargs):
        assert not self.trust_env
        assert key.decode() not in request.headers["authorization"]
        seen.append(request.method)
        return httpx.Response(200, request=request, json={"data": []})

    monkeypatch.setattr(httpx.AsyncClient, "send", reply)
    store = Profiles(tmp_path)
    runtime = CopilotRuntime(tmp_path, store.save("model", "", MODEL))
    with pytest.raises(BridgeError, match="Connect Copilot"):
        await runtime.execute("private", tmp_path / "project", lambda *_: None, lambda: False, 10)
    assert seen == ["GET"]


@pytest.fixture
def editor(tmp_path, monkeypatch):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is needed to host the VS Code API stand-in")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    script = Path(__file__).with_name("vscode_copilot.cjs")
    # Windows runners may take tens of seconds to start a fresh executable.
    # The extension publishes this file atomically only after listen() succeeds.
    descriptor = tmp_path / ".memowagon-vscode" / "connection.json"
    proc = subprocess.Popen([node, str(script), str(tmp_path)], stdin=subprocess.PIPE)
    try:
        deadline = time.monotonic() + (60 if os.name == "nt" else 10)
        while not descriptor.exists():
            assert proc.poll() is None, "VS Code stand-in exited before listening"
            assert time.monotonic() < deadline, "VS Code stand-in did not publish its port"
            time.sleep(.05)
        yield tmp_path
    finally:
        try:
            proc.communicate(b"end", timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
    assert proc.returncode == 0 and not descriptor.exists()


async def test_editor_sdk_and_private_catalog(tmp_path, monkeypatch, editor):
    store = Profiles(tmp_path)
    store.save("network", "", dict(name="Office", mode="proxy", proxy="http://proxy.invalid"), default=True)
    key = store.save("model", "", MODEL, default=True)
    runtime = CopilotRuntime(tmp_path, key)
    assert runtime.env["NO_PROXY"] == "*" and "HTTP_PROXY" not in runtime.env
    public = await manage(tmp_path, {"action": "vscode_models"})
    assert public == await manage(tmp_path, {"action": "models", "id": key})
    assert public["models"][0]["id"] == "test-model"
    url, secret, _ = await vscode_copilot.connect()

    class Client:
        async def start(self):
            pass

        async def force_stop(self):
            pass

    async def turn(client, folder, prompt, cancelled):
        assert runtime.editor_provider == {"type": "openai", "wire_api": "completions",
                                           "base_url": url, "api_key": secret, "max_prompt_tokens": 100000}
        assert secret not in runtime.clean(secret)
        return "ok"

    monkeypatch.setattr(runtime, "client", lambda *_: Client())
    monkeypatch.setattr(runtime, "_turn", turn)
    assert await runtime.execute("hello", tmp_path / "project", lambda *_: None, lambda: False, 10) == "ok"
    state = json.dumps(store.state())
    assert secret not in state and url not in state
    runtime.model.model = "unavailable"
    with pytest.raises(BridgeError, match="unavailable"):
        await runtime.execute("hello", tmp_path / "project", lambda *_: None, lambda: False, 10)


async def test_editor_stream_permission_tools_and_cancellation(editor):
    url, secret, _ = await vscode_copilot.connect()
    auth = {"Authorization": "Bearer " + secret}
    path = url + "/chat/completions"
    messages = [{"role": "system", "content": "Instructions"}, {"role": "user", "content": "Call connection_probe once"}]
    body = {"model": "test-model", "messages": messages,
            "tools": [{"type": "function", "function": {"name": "connection_probe", "parameters": {"type": "object"}}}]}
    async with httpx.AsyncClient(trust_env=False) as client:
        preference = {"model": "test-model", "messages": [{"role": "user", "content": "effort"}]}
        level = {"X-MemoWagon-Effort": "high"}
        reply = await client.post(path, json=preference, headers=auth | level)
        assert reply.json()["choices"][0]["message"]["content"] == "high"
        assert (await client.post(path, json=body)).status_code == 401
        for bad in ({"Host": "outside.invalid"}, {"Origin": "https://outside.invalid"}):
            assert (await client.post(path, json=body, headers=auth | bad)).status_code == 403
        result = (await client.post(path, json=body, headers=auth)).json()["choices"][0]
        assert result["finish_reason"] == "tool_calls"
        messages.extend([result["message"], {"role": "tool", "tool_call_id": "call_123", "content": "probe-ok"}])
        stream = await client.post(path, json=body | {"stream": True}, headers=auth)
        assert '"probe-"' in stream.text and '"ok"' in stream.text and stream.text.endswith("data: [DONE]\n\n")
        async def wait_for_event(name):
            async with asyncio.timeout(20):
                while not (editor / name).exists():
                    await asyncio.sleep(.05)

        # Disconnect only once the stand-in has actually started the request.
        request = asyncio.create_task(client.post(
            path, json=body | {"messages": [{"role": "user", "content": "cancel"}]}, headers=auth, timeout=30))
        try:
            await wait_for_event("started")
        finally:
            request.cancel()
            await asyncio.gather(request, return_exceptions=True)
        await wait_for_event("cancelled")


@pytest.mark.skipif(os.name == "nt", reason="Windows home directories use ACLs, not POSIX modes")
def test_session_file_must_be_private(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    folder = tmp_path / ".memowagon-vscode"
    folder.mkdir(mode=0o700)
    path = folder / "connection.json"
    path.write_text(json.dumps({"port": 8080, "key": "0" * 64}), encoding="utf-8")
    path.chmod(0o644)
    with pytest.raises(ValueError):
        vscode_copilot._descriptor()



async def test_editor_quota_without_console_account_or_model_call(tmp_path, editor):
    plan = CopilotPlan(tmp_path)
    result = await plan.refresh()
    assert result["status"] == "signed_out" and "private" not in str(result)
    assert result["editor"]["status"] == "ready"
    premium, chat, code = result["editor"]["windows"]
    assert premium == dict(kind="premium_interactions", used=72, total=300, used_percent=24,
                           resets_at=2051222400, unlimited=False)
    assert chat["unlimited"] and code["used_percent"] == 100


async def test_editor_catalog_works_without_pinning_models_and_keeps_disabled_models_off(tmp_path, monkeypatch):
    store = Profiles(tmp_path)
    store.save("model", "", MODEL | {"model": "hidden", "enabled": False})
    store.save("model", "", MODEL, default=True)

    async def catalog():
        return [{"id": name, "name": "Shared name", "efforts": ["low", "high"]}
                for name in ("test-model", "another", "hidden")]

    monkeypatch.setattr(vscode_copilot, "catalog", catalog)
    await vscode_copilot.sync_models(tmp_path, explicit=True)
    assert len(store.state()["profiles"]) == 2
    available = [m for m in store.state(editor_choices=True)["profiles"] if m["enabled"]]
    assert len(available) == 2
    assert len({m["name"] for m in available}) == 2
    assert store.resolve(None)[0].model == "test-model"
    model = store.resolve(available[-1]["id"])[0]
    assert model.model == "another" and model.efforts == ["low", "high"]
    assert not store.state()["prefs"].get("account")
    pinned = store.save("model", "", MODEL | {"model": "another"})
    assert pinned == available[-1]["id"]
    store.save("model", pinned, MODEL | {"model": "switched"})
    rows = store.state(editor_choices=True)["profiles"]
    assert len({row["id"] for row in rows}) == len(rows)
