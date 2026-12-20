"""Gemini CLI installation, operator settings and browser authentication via ACP."""
import asyncio
import json
import os
import re
import shutil
from pathlib import Path

from ..infra.errors import BridgeError


def command(path):
    # Never hand an npm .cmd wrapper to the Windows shell.
    if os.name == "nt" and Path(path).suffix == ".js":
        node = shutil.which("node.exe")
        if not node:
            raise BridgeError("Gemini CLI needs Node.js 20 or newer")
        return [node, str(path)]
    return [str(path)]


def profile():
    return Path(os.environ.get("GEMINI_CLI_HOME") or Path.home()) / ".gemini"


def settings():
    try:
        value = json.loads((profile() / "settings.json").read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def default_model():
    value = settings().get("model")
    name = (value.get("name") if isinstance(value, dict) else None) or os.getenv("GEMINI_MODEL", "")
    return name if isinstance(name, str) and re.fullmatch(r"[\w.:-]{1,160}", name) else ""


def auth_type():
    security = settings().get("security")
    auth = security.get("auth") if isinstance(security, dict) else None
    method = auth.get("selectedType") if isinstance(auth, dict) else None
    if method in ("oauth-personal", "gemini-api-key", "vertex-ai"):
        return method
    if os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "").lower() == "true":
        return "vertex-ai"
    if os.getenv("GEMINI_API_KEY"):
        return "gemini-api-key"
    if (profile() / "oauth_creds.json").is_file():
        return "oauth-personal"
    return None


def configured():
    """A local configuration hint only. Never open a credential or spend a request to test it."""
    method = auth_type()
    if method == "oauth-personal":
        return (profile() / "oauth_creds.json").is_file() or (profile() / "google_accounts.json").is_file()
    if method == "gemini-api-key":
        return bool(os.getenv("GEMINI_API_KEY"))
    return method == "vertex-ai" and bool(os.getenv("GOOGLE_CLOUD_PROJECT") or os.getenv("GOOGLE_API_KEY"))


def model_choices(text):
    try:
        catalog = json.loads(text)
    except ValueError:
        raise BridgeError("Gemini CLI did not return a model list") from None
    choices = {}
    for item in catalog if isinstance(catalog, list) else ():
        if not isinstance(item, dict):
            continue
        name = item.get("id") or item.get("modelId")
        if isinstance(name, str) and re.fullmatch(r"[\w][\w.-]{0,159}", name):
            choices[name] = dict(id=name, label=item.get("displayName") or name,
                                 description=item.get("description") or "", efforts=[],
                                 effort_notes={}, default_effort="")
    if not choices:
        raise BridgeError("Gemini CLI listed no models")
    return list(choices.values())


async def sign_in(manager, path):
    """The CLI opens Google's browser and owns OAuth. No transcript, credentials or prompts."""
    if auth_type() not in (None, "oauth-personal"):
        manager.state = "failed"
        manager.error = "To change the current sign-in method, run gemini in a terminal and use /auth."
        return
    process = await asyncio.create_subprocess_exec(
        *command(path), "--acp", "--extensions", "__none__", "--allowed-mcp-server-names", "__none__",
        cwd=Path.home(), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, limit=1024 * 1024)
    manager.process = process

    async def request(number, method, params):
        msg = dict(jsonrpc="2.0", id=number, method=method, params=params)
        process.stdin.write((json.dumps(msg) + "\n").encode())
        await process.stdin.drain()
        while line := await process.stdout.readline():
            try:
                response = json.loads(line)
            except ValueError:
                continue
            if isinstance(response, dict) and response.get("id") == number and "method" not in response:
                return (response.get("result") or {}) if "error" not in response else None
        return None

    async def login():
        ok = False
        try:
            init = await request(1, "initialize", {"protocolVersion": 1, "clientCapabilities": {}})
            if init and any(x.get("id") == "oauth-personal" for x in init.get("authMethods", [])):
                ok = await request(2, "authenticate", {"methodId": "oauth-personal"}) is not None
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        finally:
            if process.returncode is None:
                process.stdin.close()
                try:
                    await asyncio.wait_for(process.wait(), timeout=3)
                except TimeoutError:
                    process.kill()
                    await process.wait()
            if manager.process is process and manager.state == "running":
                manager.state = "success" if ok else "failed"
                if not ok:
                    manager.error = "Gemini sign-in did not finish. Run gemini in a terminal and sign in with Google."

    manager._reader_task = asyncio.create_task(login())
