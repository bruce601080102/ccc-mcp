import asyncio
import sys
from types import SimpleNamespace as NS

import pytest

from ccc_mcp.adapters.runtime_profiles import Profiles
from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.interfaces import copilot_login
from ccc_mcp.interfaces.runtime import manage


@pytest.mark.parametrize("outcome", ["completed", "cancel", "needs-plaintext-consent"])
async def test_device_login_without_client_id(tmp_path, monkeypatch, outcome):
    ready = asyncio.Event()
    stopped = asyncio.Event()
    calls = []

    class Login:
        async def begin(self, request):
            assert request == ("github", "device")
            return NS(flow_id="internal", step=NS(kind=NS(value="device-code"), user_code="TEST-CODE",
                      verification_uri="https://github.com/login/device", expires_in=60))

        async def advance(self, flow, timeout):
            calls.append(("advance", flow))
            await ready.wait()
            return NS(result=NS(status=NS(value=outcome), login="demo"))

        async def cancel(self, flow, timeout):
            calls.append(("cancel", flow))

    class Client:
        async def start(self):
            pass

        async def create_session(self, **kwargs):
            assert not kwargs["available_tools"] and not kwargs["enable_config_discovery"]
            return NS(rpc=NS(accounts=NS(login=Login())))

        async def force_stop(self):
            stopped.set()

    def client(profiles, prefs, env, *args, account):
        assert account and env["HTTPS_PROXY"] == "http://proxy.invalid:8080"
        return Client()

    monkeypatch.setitem(sys.modules, "copilot.generated.rpc", NS(
        AuthLoginBeginRequest=lambda provider, method: (provider, method),
        AuthLoginAdvanceRequest=str, AuthLoginCancelRequest=str,
        AuthLoginMethod=NS(DEVICE_CODE="device"), LoginProviderKind=NS(GITHUB_DOT_COM="github")))
    monkeypatch.setattr(copilot_login, "sdk_client", client)
    store = Profiles(tmp_path)
    store.save("network", "", dict(name="office", mode="proxy", proxy="http://proxy.invalid:8080"), default=True)
    response = await manage(tmp_path, {"action": "login"})
    assert response["code"] == "TEST-CODE" and "internal" not in str(response)
    poll = {"action": "poll", "id": response["key"]}
    assert await manage(tmp_path, poll) == {"interval": 2}
    with pytest.raises(BridgeError, match="expired"):
        await manage(tmp_path, dict(poll, id="sdk-wrong"))
    if outcome == "cancel":
        await manage(tmp_path, {"action": "cancel_login"})
    else:
        ready.set()
    await asyncio.wait_for(stopped.wait(), 3)
    assert calls == [("advance", "internal")] + ([("cancel", "internal")] if outcome == "cancel" else [])
    if outcome == "completed":
        assert await manage(tmp_path, poll) == {"account": "demo"}
        assert store.resolve("github-account")[3] == ""
    else:
        with pytest.raises(BridgeError, match="expired" if outcome == "cancel" else "Plaintext"):
            await manage(tmp_path, poll)
        assert "account" not in store.state()["prefs"]
    assert b"TEST-CODE" not in store.path.read_bytes()
