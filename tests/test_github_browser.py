import asyncio
import base64
import hashlib
import json
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from ccc_mcp.adapters import mcp_servers
from ccc_mcp.adapters.runtime_profiles import Profiles
from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.interfaces import github_browser, runtime

APP = {"action": "oauth_setup", "client_id": "test-application", "secret": "test-app-secret"}
BROWSER = {"action": "login", "method": "browser"}


@pytest.fixture
def vault(monkeypatch):
    values = {}

    def secret(self, key, value=None):
        if value is not None:
            values[key] = value
        return values.get(key, "")

    monkeypatch.setattr(Profiles, "secret", secret)
    return values


def parameters(ticket):
    url = urlsplit(ticket["url"])
    assert url.scheme == "https" and url.netloc == "github.com" and url.path == "/login/oauth/authorize"
    data = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert data["client_id"] == APP["client_id"]
    assert data["scope"] == "read:user" and data["prompt"] == "select_account"
    assert data["code_challenge_method"] == "S256"
    assert urlsplit(data["redirect_uri"]).hostname == "127.0.0.1"
    assert urlsplit(data["redirect_uri"]).path == "/github/callback"
    assert "code_verifier" not in data and APP["secret"] not in ticket["url"]
    return data


async def test_browser_pkce_loopback_and_editor_proxy(tmp_path, monkeypatch, vault):
    monkeypatch.setattr(mcp_servers, "_app_support", lambda name: tmp_path / name)
    source = tmp_path / "Code" / "User" / "settings.json"
    source.parent.mkdir(parents=True)
    source.write_text(r'''{
        "http.proxy": "[http://proxy.invalid:80](http://proxy.invalid:80)",
        "http.proxySupport": "override", "http.proxyStrictSSL": false,
        "http.useLocalProxyConfiguration": false, "chat.verbose": true,
        "http.noProxy": ["127.0.0.1","localhost","::1","192.0.2.7","\*.gallery.test","*example.test"],
        "other": "do-not-export",
    }''', encoding="utf-8")
    monkeypatch.setenv("HTTPS_PROXY", "http://wrong.invalid")
    state = await runtime.manage(tmp_path, {})
    assert "do-not-export" not in str(state)
    assert state["editor_proxy"] == "http://proxy.invalid:80"
    with pytest.raises(BridgeError, match="changed"):
        await runtime.manage(tmp_path, {"action": "use_editor_proxy", "proxy": "http://unexpected.invalid"})
    await runtime.manage(tmp_path, {"action": "use_editor_proxy", "proxy": state["editor_proxy"]})
    store = Profiles(tmp_path)
    assert store.default_connection()[0].bypass.endswith("*.gallery.test,*example.test")
    with pytest.raises(BridgeError, match="Set up"):
        await runtime.manage(tmp_path, BROWSER)
    await runtime.manage(tmp_path, APP)
    ticket = await runtime.manage(tmp_path, {"action": "login"})
    params = parameters(ticket)
    poll = {"action": "poll", "id": ticket["key"]}
    async with httpx.AsyncClient(trust_env=False) as local:
        url = params["redirect_uri"]
        valid = {"state": params["state"], "code": "once-only"}
        assert (await local.get(url, params=dict(valid, state="bad"))).status_code == 400
        assert (await local.get(url, params=valid, headers={"Host": "attacker.invalid"})).status_code == 400
        assert (await local.get(url + "?state=extra&state=" + params["state"] + "&code=x")).status_code == 400
        assert (await runtime.manage(tmp_path, poll))["interval"]
        response = await local.get(url, params=valid)
        assert response.status_code == 200 and "once-only" not in response.text
        assert response.headers["Cache-Control"] == "no-store"

    requests = []
    client = httpx.AsyncClient

    def mock_github(request):
        requests.append(request.url.host)
        if request.url.host == "github.com":
            assert request.url.path == "/login/oauth/access_token"
            payload = parse_qs(request.content.decode())
            assert payload["client_secret"] == [APP["secret"]]
            assert payload["redirect_uri"] == [url] and payload["code"] == ["once-only"]
            challenge = hashlib.sha256(payload["code_verifier"][0].encode()).digest()
            assert base64.urlsafe_b64encode(challenge).decode().rstrip("=") == params["code_challenge"]
            return httpx.Response(200, json={"access_token": "private-demo-token"})
        assert request.url == "https://api.github.com/user"
        assert request.headers["Authorization"] == "Bearer private-demo-token"
        return httpx.Response(200, json={"login": "demo"})

    def routed(**options):
        assert options["proxy"] == "http://proxy.invalid:80"
        assert not options["trust_env"] and options["verify"]
        return client(transport=httpx.MockTransport(mock_github), trust_env=False)

    monkeypatch.setattr(httpx, "AsyncClient", routed)
    assert await runtime.manage(tmp_path, poll) == {"account": "demo"}
    assert requests == ["github.com", "api.github.com"]
    with pytest.raises(BridgeError, match="expired"):
        await runtime.manage(tmp_path, poll)
    assert store.resolve("github-account")[3] == "private-demo-token"
    assert store.resolve("github-account")[2]["HTTPS_PROXY"] == state["editor_proxy"]
    public = json.dumps(await runtime.manage(tmp_path, {}))
    for private in [APP["secret"], "private-demo-token", "once-only", params["state"]]:
        assert private not in public and private.encode() not in store.path.read_bytes()
    await runtime.manage(tmp_path, {"action": "logout"})
    assert not vault["github"] and vault["github-oauth-app"] == APP["secret"]
    await runtime.manage(tmp_path, {"action": "oauth_forget"})
    assert not vault["github-oauth-app"] and "github_client_id" not in store.state()["prefs"]


@pytest.mark.parametrize("reason", ["cancel", "timeout", "denied", "replace", "network", "during_exchange"])
async def test_browser_login_stops_without_saving_credentials(tmp_path, vault, monkeypatch, reason):
    await runtime.manage(tmp_path, APP)
    ticket = await runtime.manage(tmp_path, BROWSER)
    params = parameters(ticket)
    poll = {"action": "poll", "id": ticket["key"]}
    service = Profiles(tmp_path).service
    flow = github_browser._pending[service]
    message = "expired"
    if reason == "timeout":
        github_browser.cancel(service, flow)
    elif reason == "cancel":
        await runtime.manage(tmp_path, {"action": "cancel_login"})
    elif reason == "replace":
        next_params = parameters(await runtime.manage(tmp_path, BROWSER))
        assert next_params["state"] != params["state"]
        assert next_params["code_challenge"] != params["code_challenge"]
        github_browser.cancel(service)
    else:
        denied = reason == "denied"
        query = {"state": params["state"], **({"error": "access_denied"} if denied else {"code": "abcd"})}
        async with httpx.AsyncClient(trust_env=False) as local:
            assert (await local.get(params["redirect_uri"], params=query)).status_code == 200
        if denied:
            message = "declined"
        else:
            async def reply(request):
                if reason == "network":
                    raise httpx.ConnectError("internal diagnostics")
                await runtime.manage(tmp_path, {"action": "cancel_login"})
                return httpx.Response(200, json={"access_token": "should-never-save"})

            if reason == "network":
                message = "proxy"
            monkeypatch.setattr(runtime, "connection", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(reply)))
    with pytest.raises(BridgeError, match=message):
        await runtime.manage(tmp_path, poll)
    await asyncio.wait_for(flow.server.wait_closed(), 3)
    assert service not in github_browser._pending
    assert "github" not in vault and "account" not in Profiles(tmp_path).state()["prefs"]


async def test_browser_token_exchange_reaches_configured_http_proxy(tmp_path, vault):
    # End the tunnel at a local test proxy before TLS. No GitHub connection or real keys.
    received = asyncio.get_running_loop().create_future()

    async def proxy(reader, writer):
        try:
            request = await reader.readuntil(b"\r\n\r\n")
            received.set_result(request)
            writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
        finally:
            writer.close()

    async with await asyncio.start_server(proxy, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        store = Profiles(tmp_path)
        store.save("network", "", dict(name="office", mode="proxy", proxy=f"http://127.0.0.1:{port}",
                                       bypass="127.0.0.1,localhost,::1"), default=True)
        await runtime.manage(tmp_path, APP)
        ticket = await runtime.manage(tmp_path, BROWSER)
        params = parameters(ticket)
        async with httpx.AsyncClient(trust_env=False) as local:
            reply = await local.get(params["redirect_uri"], params={"code": "test-code", "state": params["state"]})
            assert reply.is_success
        with pytest.raises(BridgeError, match="proxy"):
            await runtime.manage(tmp_path, {"action": "poll", "id": ticket["key"]})
        request = await asyncio.wait_for(received, 3)
        assert request.startswith(b"CONNECT github.com:443 HTTP/1.1")
        assert APP["secret"].encode() not in request and b"test-code" not in request
        assert "github" not in vault


async def test_browser_wait_uses_no_vault_and_cancel_releases_port(tmp_path, vault, monkeypatch):
    await runtime.manage(tmp_path, APP)
    ticket = await runtime.manage(tmp_path, BROWSER)
    flow = github_browser._pending[Profiles(tmp_path).service]
    monkeypatch.setattr(Profiles, "secret", lambda *_: pytest.fail("unexpected credential read"))
    monkeypatch.setattr(Profiles, "default_connection", lambda *_: pytest.fail("unexpected network setup"))
    for _ in range(3):
        assert await runtime.manage(tmp_path, {"action": "poll", "id": ticket["key"]}) == {"interval": 1}
    await runtime.manage(tmp_path, {"action": "cancel_login"})
    await asyncio.wait_for(flow.server.wait_closed(), 3)
    assert not flow.server.is_serving()


async def test_browser_cancel_while_opening_loopback(tmp_path, vault, monkeypatch):
    await runtime.manage(tmp_path, APP)
    start = asyncio.start_server
    listeners = []

    async def delayed_start(*args, **kwargs):
        server = await start(*args, **kwargs)
        listeners.append(server)
        await runtime.manage(tmp_path, {"action": "cancel_login"})
        return server

    monkeypatch.setattr(asyncio, "start_server", delayed_start)
    with pytest.raises(BridgeError, match="expired"):
        await runtime.manage(tmp_path, BROWSER)
    await asyncio.wait_for(listeners[0].wait_closed(), 3)
    assert Profiles(tmp_path).service not in github_browser._pending
