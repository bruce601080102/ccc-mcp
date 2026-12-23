"""Console operations for the optional runtime. Only public settings leave this module."""
import asyncio
import tempfile
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from ..adapters.agents.copilot import CopilotRuntime
from ..adapters.runtime_profiles import POLICIES, Profiles, bypassed, check_host, child_env
from ..infra.errors import BridgeError
from ..infra.net import tls_context
from . import copilot_login

_devices = {}


def connection(profile, env, address):
    check_host(profile, address)
    tls = tls_context()
    if profile.ca:
        tls.load_verify_locations(profile.ca)
    url = urlsplit(address)
    proxy = env.get(url.scheme.upper() + "_PROXY") if profile.mode == "proxy" else None
    if bypassed(profile, address):
        proxy = None
    return httpx.AsyncClient(timeout=profile.timeout, trust_env=profile.mode == "system" and not bypassed(profile, address),
                             proxy=proxy, verify=tls, headers={"Accept": "application/json"})


async def account(profiles, action, body):
    if action == "poll" and body["id"].startswith("sdk-"):
        return copilot_login.poll(profiles.service, body["id"])
    if action in ("login", "logout", "cancel_login"):
        copilot_login.cancel(profiles.service)
        for key, entry in list(_devices.items()):
            if entry[0] == profiles.service or entry[3] <= time.monotonic():
                _devices.pop(key, None)
    if action == "cancel_login":
        return {}
    if action == "logout":
        prefs = profiles.state()["prefs"]
        if prefs.get("account_auth") == "copilot":
            await copilot_login.logout(profiles, child_env(*profiles.default_connection()), prefs)
        else:
            profiles.secret("github", "")
        with profiles.db() as db:
            db.execute("DELETE FROM prefs WHERE k IN ('account','account_auth')")
        return {}
    profile, password = profiles.default_connection()
    env = child_env(profile, password)
    check_host(profile, "https://api.github.com")
    if action == "login":
        client_id = body.get("client_id", "").strip()
        if not client_id:
            check_host(profile, "https://github.com")
            return await copilot_login.begin(profiles, env)
        async with connection(profile, env, "https://github.com") as http:
            result = (await http.post("https://github.com/login/device/code",
                                      data={"client_id": client_id, "scope": "read:user"})).json()
        if not result.get("device_code"):
            raise BridgeError("Check the GitHub OAuth client ID and enable device flow")
        key = uuid.uuid4().hex
        interval = int(result.get("interval", 5))
        _devices[key] = [profiles.service, client_id, result["device_code"],
                         time.monotonic() + result["expires_in"], interval, time.monotonic() + interval]
        return {"key": key, "code": result["user_code"], "interval": interval}
    entry = _devices.get(body["id"])
    if not entry or entry[0] != profiles.service or entry[3] <= time.monotonic():
        _devices.pop(body["id"], None)
        raise BridgeError("Authorization expired. Sign in again.")
    if time.monotonic() < entry[5]:
        return {"interval": entry[4]}
    entry[5] = time.monotonic() + entry[4]
    async with connection(profile, env, "https://github.com") as http:
        data = (await http.post("https://github.com/login/oauth/access_token", data={
            "client_id": entry[1], "device_code": entry[2],
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})).json()
        if data.get("error") in ("authorization_pending", "slow_down"):
            if data["error"] == "slow_down":
                entry[4] += 5
            return {"interval": entry[4]}
        if _devices.get(body["id"]) is not entry:
            raise BridgeError("Authorization expired. Sign in again.")
        if not data.get("access_token"):
            raise BridgeError("Authorization failed. Sign in again.")
        token = data["access_token"]
    async with connection(profile, env, "https://api.github.com") as http:
        login = (await http.get("https://api.github.com/user", headers={"Authorization": "Bearer " + token})).json()["login"]
    if _devices.pop(body["id"], None) is not entry:
        raise BridgeError("Authorization expired. Sign in again.")
    profiles.secret("github", token)
    with profiles.db() as db:
        db.execute("DELETE FROM prefs WHERE k='account_auth'")
        db.execute("INSERT OR REPLACE INTO prefs VALUES('account',?)", (login,))
    return {"account": login}


async def catalog(runtime):
    model = runtime.model
    if model.provider == "github":
        with tempfile.TemporaryDirectory() as root:
            async with asyncio.timeout(runtime.network.timeout):
                client = await asyncio.to_thread(runtime.client, root, root)
                try:
                    await runtime.start_client(client)
                    if runtime.secret and not (await client.get_auth_status()).isAuthenticated:
                        raise BridgeError("Sign in to GitHub again")
                    return [{"id": m.id, "vision": m.capabilities.supports.vision} for m in await client.list_models()]
                finally:
                    await client.force_stop()
    headers = {}
    if runtime.secret:
        if model.provider == "anthropic" and model.auth == "api_key":
            headers = {"x-api-key": runtime.secret, "anthropic-version": "2023-06-01"}
        elif model.provider == "azure" and model.auth == "api_key":
            headers = {"api-key": runtime.secret}
        else:
            headers = {"Authorization": "Bearer " + runtime.secret}
    async with connection(runtime.network, runtime.env, model.url) as http:
        response = await http.get(model.url.rstrip("/") + "/models", headers={**runtime.headers, **headers})
        response.raise_for_status()
        return [{"id": item["id"]} for item in response.json()["data"][:500]]


async def manage(home, body):
    profiles = Profiles(home)
    action = body.get("action", "state")
    key = body.get("id", "")
    if action == "pending":
        if not profiles.path.exists():
            return {"pending": []}
        return {"pending": profiles.state()["pending"]}
    if action == "state":
        return profiles.state()
    if action == "install":
        return {"version": await asyncio.to_thread(profiles.install, body.get("wheels"))}
    if action == "import":
        from ..adapters.vscode_import import import_settings

        return await asyncio.to_thread(import_settings, profiles, body.get("models", ""), body.get("settings", ""),
                                       body.get("network", ""), body.get("default_network", False))
    if action == "save":
        return {"id": profiles.save(body["kind"], key, body["data"], body.get("secret"), body.get("default"),
                                    headers=body.get("headers"))}
    if action == "remove":
        profiles.remove(key)
        return {}
    if action == "decide":
        profiles.decide(key, body.get("allow"))
        return {}
    if action == "settings":
        with profiles.db() as db:
            for name, value in body["data"].items():
                if name == "runtime":
                    if value and (not Path(value).is_absolute() or not Path(value).is_file()
                                  or Path(value).name.lower() not in ("copilot", "copilot.exe", "copilot-runtime",
                                                                        "copilot-runtime.exe")):
                        raise BridgeError("Select an installed Copilot executable")
                elif name not in POLICIES or value not in ("allow", "ask", "deny"):
                    raise BridgeError("Invalid permission")
                db.execute("INSERT OR REPLACE INTO prefs VALUES(?,?)", (name, value))
        return {}
    if action in ("login", "logout", "poll", "cancel_login"):
        return await account(profiles, action, body)
    if action == "diagnose":
        with tempfile.TemporaryDirectory() as root:
            async with asyncio.timeout(30):
                probe = CopilotRuntime(home, key, probe=True)
                client = await asyncio.to_thread(probe.client, root, root)
                try:
                    await client.start()
                    status = await client.get_status()
                    return {"runtime": status.version, "protocol": status.protocol_version}
                finally:
                    await client.force_stop()
    if action not in ("models", "test", "tool"):
        raise BridgeError("Unknown action")
    if key == "github-account" and action != "models":
        raise BridgeError("Select an enabled model")
    runtime = CopilotRuntime(home, key, probe=True)
    if action == "models":
        return {"models": await catalog(runtime)}
    with tempfile.TemporaryDirectory() as root:
        prompt = "Call connection_probe once. Return its result." if action == "tool" else "Reply with OK."
        await runtime.execute(prompt, root, lambda *_: None, lambda: False, 60)
        return {"called": runtime.called, "streamed": runtime.streamed}

