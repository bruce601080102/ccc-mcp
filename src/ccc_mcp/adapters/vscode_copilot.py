"""Local VS Code LM bridge. Never request a GitHub credential from the editor."""
import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
from pathlib import Path

import httpx

from ..infra.errors import BridgeError
from .runtime_profiles import EDITOR_EFFORTS, Profiles

DISCONNECTED = "In VS Code, run MemoWagon: Connect Copilot and keep that window open. Then try again."
UNAVAILABLE = "This model is unavailable. Reconnect Copilot in VS Code and choose an available model."


def _descriptor():
    folder = Path.home() / ".memowagon-vscode"
    file = folder / "connection.json"
    for item in (folder, file):
        if item.is_symlink() or getattr(item, "is_junction", lambda: False)():
            raise ValueError
        if os.name != "nt":
            stat = item.stat()
            if stat.st_uid != os.getuid() or stat.st_mode & 0o077:
                raise ValueError
    if not file.is_file() or file.stat().st_size > 1024:
        raise ValueError
    info = json.loads(file.read_text(encoding="utf-8"))
    port, key = info["port"], info["key"]
    if type(port) is not int or not 1 <= port <= 65535 or not re.fullmatch("[a-f0-9]{64}", key):
        raise ValueError
    return f"http://127.0.0.1:{port}/v1", key.encode()


async def _request(route):
    try:
        url, key = _descriptor()
        nonce = secrets.token_hex(32)

        def sign(label):
            return hmac.new(key, (label + ":/v1/" + route + ":" + nonce).encode(), hashlib.sha256).hexdigest()

        headers = {"Authorization": "Bearer " + sign("client"), "X-MemoWagon-Nonce": nonce}
        async with httpx.AsyncClient(trust_env=False, timeout=10 if route == "quota" else 3, follow_redirects=False) as client:
            result = await client.get(url + "/" + route, headers=headers)
        result.raise_for_status()
        if not hmac.compare_digest(result.headers.get("X-MemoWagon-Proof", ""), sign("server")):
            raise ValueError
        return url, hmac.new(key, b"chat", hashlib.sha256).hexdigest(), result.json()
    except (OSError, httpx.HTTPError, TypeError, KeyError, ValueError):
        raise BridgeError(DISCONNECTED) from None


async def connect():
    url, secret, result = await _request("models")
    try:
        models = [{"id": item["id"], "name": str(item["name"] or item["id"])[:200], "max_input": int(item["max_input"]),
                   "efforts": [e for e in EDITOR_EFFORTS if e in item.get("efforts", [])]}
                  for item in result["data"] if isinstance(item["id"], str) and item["id"].strip() and len(item["id"]) <= 200]
        return url, secret, models
    except (OSError, httpx.HTTPError, TypeError, KeyError, ValueError):
        raise BridgeError(DISCONNECTED) from None


async def catalog():
    return (await connect())[2]


async def sync_models(home, *, explicit=False):
    """Cache selectable models separately from profiles a user has pinned."""
    if not explicit and not (Path.home() / ".memowagon-vscode" / "connection.json").is_file():
        return []
    try:
        models = await catalog()
    except BridgeError:
        if explicit:
            raise
        return []
    names = [m.get("name") for m in models]
    for m in models:
        name = m.get("name") or m["id"]
        m["label"] = f"{name} ({m['id']})" if names.count(name) > 1 else name
    await asyncio.to_thread(Profiles(home).cache_editor, models)
    return models


async def quota():
    if not (Path.home() / ".memowagon-vscode" / "connection.json").is_file():
        return None
    try:
        _, _, report = await _request("quota")
        if report.get("status") == "unauthorized":
            return {"status": "unauthorized"}
        if report.get("status") == "ready" and report.get("windows"):
            return report
    except (BridgeError, AttributeError):
        pass
    return {"status": "unavailable"}
