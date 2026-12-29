"""GitHub OAuth for a local console. Only the authenticated console can finish a login."""
import asyncio
import base64
import hashlib
import re
import secrets
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlencode, urlsplit

from ..adapters.runtime_profiles import check_host, child_env
from ..infra.errors import BridgeError

_CALLBACK = "/github/callback"
_EXPIRED = "Authorization expired. Sign in again."
_SETUP = "Set up your GitHub OAuth app or use a device code."
_FAILED = "GitHub sign-in failed. Check the OAuth app, callback URL and proxy."
_pending = {}


def configure(profiles, client, secret):
    if not (re.fullmatch(r"[A-Za-z0-9_-]{8,100}", client) and re.fullmatch(r"[!-~]{8,256}", secret)):
        raise BridgeError(_SETUP)
    profiles.secret("github-oauth-app", secret)
    with profiles.db() as db:
        db.execute("INSERT OR REPLACE INTO prefs VALUES('github_client_id',?)", (client,))


def forget(profiles):
    profiles.secret("github-oauth-app", "")
    with profiles.db() as db:
        db.execute("DELETE FROM prefs WHERE k='github_client_id'")


@dataclass(repr=False)
class Flow:
    client: str
    key: str = field(default_factory=lambda: "browser-" + secrets.token_urlsafe(32))
    state: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    verifier: str = field(default_factory=lambda: secrets.token_urlsafe(64))
    code: str = ""
    denied: bool = False
    exchanging: bool = False
    server: asyncio.Server | None = None
    expiry: asyncio.TimerHandle | None = None
    host: str = ""

    @property
    def redirect(self):
        return "http://" + self.host + _CALLBACK

    def authorize(self):
        digest = hashlib.sha256(self.verifier.encode("ascii")).digest()
        return "https://github.com/login/oauth/authorize?" + urlencode({
            "client_id": self.client, "redirect_uri": self.redirect, "scope": "read:user",
            "prompt": "select_account", "state": self.state, "code_challenge_method": "S256",
            "code_challenge": base64.urlsafe_b64encode(digest).decode("ascii").rstrip("="),
        })

    def accept(self, request):
        first, *headers = request.decode("ascii").split("\r\n")
        method, target, protocol = first.split(" ")
        hosts = [h.partition(":")[2].strip() for h in headers if h.lower().startswith("host:")]
        url = urlsplit(target)
        if (method != "GET" or protocol != "HTTP/1.1" or hosts != [self.host]
                or not target.startswith(_CALLBACK + "?") or url.path != _CALLBACK or url.fragment
                or self.code or self.denied or not self.server or not self.server.is_serving()):
            return False
        params = parse_qs(url.query, keep_blank_values=True, max_num_fields=12)
        states = params.get("state", [])
        if len(states) != 1 or not secrets.compare_digest(states[0], self.state):
            return False
        if "error" in params and "code" not in params:
            self.denied = True
        elif ("error" not in params and len(params.get("code", [])) == 1
              and re.fullmatch(r"[a-zA-Z0-9_.-]{1,512}", params["code"][0])):
            self.code = params["code"][0]
        else:
            return False
        self.server.close()
        return True

    async def receive(self, reader, writer):
        # Keep query strings (including the authorization code) out of console access logs.
        try:
            async with asyncio.timeout(5):
                try:
                    valid = self.accept(await reader.readuntil(b"\r\n\r\n"))
                except (ValueError, TypeError, asyncio.LimitOverrunError):
                    valid = False
                status = "200 OK" if valid else "400 Bad Request"
                message = ("請回到 MemoWagon 查看登入結果。 Return to MemoWagon to check sign-in."
                           if valid else "授權無效，請重新登入。 Invalid callback. Sign in again.")
                nonce = secrets.token_urlsafe(18)
                page = f'<!doctype html><meta charset=utf-8><title>MemoWagon</title><p>{message}</p>'
                if valid:
                    page += f'<script nonce="{nonce}">history.replaceState(null,"","/");window.close()</script>'
                writer.write((f"HTTP/1.1 {status}\r\nConnection: close\r\nCache-Control: no-store\r\n"
                              "Content-Type: text/html; charset=utf-8\r\nReferrer-Policy: no-referrer\r\n"
                              f"Content-Security-Policy: default-src 'none'; script-src 'nonce-{nonce}'; "
                              "frame-ancestors 'none'\r\n\r\n" + page).encode())
                await writer.drain()
        except (OSError, asyncio.IncompleteReadError, TimeoutError):
            pass
        finally:
            writer.close()


def cancel(service, flow=None):
    current = _pending.get(service)
    if current and (flow is None or flow is current):
        del _pending[service]
        if current.server:
            current.server.close()
        if current.expiry:
            current.expiry.cancel()


async def begin(profiles):
    client = profiles.state()["prefs"].get("github_client_id")
    if not client:
        raise BridgeError(_SETUP)
    flow = Flow(client)
    cancel(profiles.service)
    _pending[profiles.service] = flow
    try:
        flow.server = await asyncio.start_server(flow.receive, "127.0.0.1", 0, limit=8192)
    except (OSError, asyncio.CancelledError) as error:
        cancel(profiles.service, flow)
        if isinstance(error, asyncio.CancelledError):
            raise
        raise BridgeError("Cannot open the local sign-in port. Use a device code.") from None
    flow.host = "127.0.0.1:" + str(flow.server.sockets[0].getsockname()[1])
    if _pending.get(profiles.service) is not flow:
        flow.server.close()
        raise BridgeError(_EXPIRED)
    flow.expiry = asyncio.get_running_loop().call_later(600, cancel, profiles.service, flow)
    return {"key": flow.key, "url": flow.authorize(), "interval": 1}


async def poll(profiles, key, connection):
    service = profiles.service
    flow = _pending.get(service)
    if not flow or flow.key != key:
        raise BridgeError(_EXPIRED)
    if flow.denied:
        cancel(service, flow)
        raise BridgeError("GitHub authorization was declined. Sign in again.")
    if not flow.code or flow.exchanging:
        return {"interval": 1}
    flow.exchanging = True
    try:
        if profiles.state()["prefs"].get("github_client_id") != flow.client:
            raise BridgeError(_EXPIRED)
        profile, password = profiles.default_connection()
        check_host(profile, "https://api.github.com")
        env = child_env(profile, password)
        secret = profiles.secret("github-oauth-app")
        if not secret:
            raise BridgeError(_SETUP)
        async with connection(profile, env, "https://github.com") as http:
            response = await http.post("https://github.com/login/oauth/access_token", data={
                "client_id": flow.client, "client_secret": secret, "code": flow.code,
                "redirect_uri": flow.redirect, "code_verifier": flow.verifier,
            })
            response.raise_for_status()
            token = response.json()["access_token"]
        if not token or _pending.get(service) is not flow:
            raise BridgeError(_EXPIRED)
        async with connection(profile, env, "https://api.github.com") as http:
            response = await http.get("https://api.github.com/user", headers={"Authorization": "Bearer " + token})
            response.raise_for_status()
            login = response.json()["login"]
        if _pending.get(service) is not flow:
            raise BridgeError(_EXPIRED)
        if not isinstance(login, str) or not login:
            raise BridgeError(_FAILED)
        profiles.secret("github", token)
        with profiles.db() as db:
            db.execute("DELETE FROM prefs WHERE k='account_auth'")
            db.execute("INSERT OR REPLACE INTO prefs VALUES('account',?)", (login,))
        return {"account": login}
    except BridgeError:
        raise
    except Exception:
        raise BridgeError(_FAILED) from None
    finally:
        cancel(service, flow)
