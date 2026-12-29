"""Local-only Web console: a third thin interface over the same `CCCMCP` service
that `interfaces/cli.py` and `interfaces/server.py` already use (see service.py's
docstring). No business logic lives here — every handler just calls a bridge method
and serializes its result; the usual safety layers (safe_path, project-root
re-validation, immutable audit tables) apply automatically because the bridge
methods are the same ones the CLI calls.

Trust model: this server binds to 127.0.0.1 only (see interfaces/cli.py's `ui`
command) and every mutating request must carry a per-launch, in-memory-only
session token (`X-CCC-UI-Token`) handed to the browser once, in the URL fragment
(never sent over the network, never logged, never written to disk) when the
console is opened. A request without a valid token cannot read or change
anything. This is the same local-session-token pattern long-established local
dev consoles (e.g. Jupyter) use; see docs/en/7-reliability-and-security.md.
"""

import asyncio
import base64
import collections
import hmac
import os
import secrets
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .. import __version__
from ..adapters import cli_updates, model_catalog, self_update
from ..adapters import mcp_servers as mcp_registry
from ..adapters.agent_setup import LOGIN_ARGS, ensure_installed, uninstall_provider
from ..adapters.agents.base import native_executable
from ..adapters.copilot_quota import CopilotPlan
from ..adapters.model_catalog import provider_models
from ..adapters.skill_catalog import InstallJob
from ..adapters.tunnel_client import (
    connection_profiles,
    forget_connection_profile,
    forget_tunnel_key,
    get_connection_profile,
    latest_connection,
    load_tunnel_key,
    prepare_tunnel_connection,
    provider_login_status,
    remembered_tunnels,
    save_connection_profile,
    save_tunnel_key,
    tunnel_client_path,
)
from ..core import project_storage
from ..core.flows import BUILTIN_FLOWS, goal_blocker
from ..core.goal_orchestrator import StaleVerification
from ..infra.config import LONG_TEXT
from ..infra.errors import BridgeError, VersionConflict
from ..infra.security import SECRET_CONFIRMED, SecretWarning
from ..service import CCCMCP

STATIC_DIR = Path(__file__).parent / "webui_static"


async def run(fn, *args, **kwargs):
    """Run bridge logic off the event loop, mirroring interfaces/server.py's `call`."""
    return await asyncio.to_thread(fn, *args, **kwargs)


def endpoint(fn=None, *, conflict_status=400):
    if fn is None:
        return lambda handler: endpoint(handler, conflict_status=conflict_status)

    async def handler(request: Request):
        # A person who was warned that their text looks like a secret and chose to send it anyway: not asked again
        confirmed = None
        if (request.method == "POST" and request.url.path != "/api/projects/import"
                and "json" in request.headers.get("content-type", "")):
            try:
                body = await request.json()
            except ValueError:
                body = None
            if isinstance(body, dict) and "confirm_secret" in body:
                confirmed = SECRET_CONFIRMED.set(body.pop("confirm_secret") is True)
        try:
            return await fn(request)
        except VersionConflict as exc:
            return JSONResponse({"error": str(exc)}, status_code=conflict_status)
        except SecretWarning as exc:
            return JSONResponse({"error": str(exc), "secret_warning": True, "found": exc.found}, status_code=400)
        except BridgeError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        except (KeyError, ValueError, TypeError) as exc:
            return JSONResponse({"error": f"Invalid request: {exc}"}, status_code=400)
        finally:
            if confirmed is not None:
                SECRET_CONFIRMED.reset(confirmed)

    return handler


async def _body(request: Request) -> dict:
    if not await request.body():
        return {}
    data = await request.json()
    if not isinstance(data, dict):
        raise BridgeError("Request body must be a JSON object")
    return data


def _only(body: dict, *allowed: str) -> dict:
    """Refuse fields the route does not know, so a typo or an injected field is an error and
    not silently ignored."""
    unknown = sorted(set(body) - set(allowed))
    if unknown:
        raise BridgeError(f"Unknown fields: {unknown}")
    return body


def bridge_of(request: Request) -> CCCMCP:
    return request.app.state.bridge


class ConnectionManager:
    """Supervises one long-lived `tunnel-client run` subprocess for the console's
    own process lifetime (one tunnel connection at a time, matching `ccc-mcp
    connect`'s own foreground-process model). The CLI's `connect` runs this same
    kind of subprocess as the terminal's own foreground job; here nothing blocks
    the event loop, and recent output is kept in memory so the UI can show it.
    """

    def __init__(self):
        self.process = None
        self.tunnel_id = None
        self.state = "disconnected"
        self.error = None
        self.log = collections.deque(maxlen=400)
        self._reader_task = None
        self._stopping = False
        self._secret = None

    def status(self):
        return {
            "state": self.state,
            "tunnel_id": self.tunnel_id,
            "error": self.error,
        }

    async def start(self, client, profile, profile_dir, env, tunnel_id):
        if self.process is not None and self.process.returncode is None:
            raise BridgeError("Already connected; stop the current connection first")
        self.tunnel_id = tunnel_id
        self.state = "starting"
        self.error = None
        self._stopping = False
        self._secret = env.get("CONTROL_PLANE_API_KEY")
        self.log.clear()
        self.process = await asyncio.create_subprocess_exec(
            str(client),
            "run",
            "--profile",
            profile,
            "--profile-dir",
            str(profile_dir),
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        self.state = "connected"
        self._reader_task = asyncio.create_task(self._read_output())

    async def _read_output(self):
        process = self.process
        try:
            async for raw_line in process.stdout:
                line = raw_line.decode("utf-8", "replace").rstrip()
                if self._secret:
                    line = line.replace(self._secret, "[REDACTED]")
                self.log.append(line)
        finally:
            returncode = await process.wait()
            self._secret = None
            if self._stopping:
                self.state = "disconnected"
            elif returncode != 0:
                self.state = "error"
                self.error = f"tunnel-client exited with code {returncode}"
            else:
                self.state = "disconnected"

    async def stop(self):
        if self.process is None or self.process.returncode is not None:
            self.state = "disconnected"
            return
        self._stopping = True
        self.state = "stopping"
        self.process.terminate()
        try:
            await asyncio.wait_for(self.process.wait(), timeout=10)
        except TimeoutError:
            self.process.kill()
            await self.process.wait()
        self.state = "disconnected"


class ProviderLoginManager:
    """Runs one native CLI's interactive login (`codex login` / `claude auth login`)
    as a subprocess instead of a TTY, modeled on ConnectionManager above, so the
    Connect page can drive it from the browser — including on a host that has no
    GUI/browser of its own to show the login flow's own prompts in."""

    def __init__(self, provider):
        self.provider = provider
        self.process = None
        self.state = "idle"  # idle | running | success | failed | cancelled
        self.error = None
        self.log = collections.deque(maxlen=200)
        self._reader_task = None

    def status(self):
        return {"provider": self.provider, "state": self.state, "error": self.error, "log": list(self.log)}

    async def start(self, path):
        if self.process is not None and self.process.returncode is None:
            raise BridgeError("A sign-in is already in progress for this provider")
        self.state = "running"
        self.error = None
        self.log.clear()
        if self.provider == "gemini":
            from ..adapters.gemini_cli import sign_in
            try:
                return await sign_in(self, path)
            except OSError:
                self.state = "failed"
                raise BridgeError("Gemini CLI could not start. Check the installation.") from None
        self.process = await asyncio.create_subprocess_exec(
            path,
            *LOGIN_ARGS[self.provider],
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        self._reader_task = asyncio.create_task(self._read_output())

    async def _read_output(self):
        process = self.process
        try:
            async for raw_line in process.stdout:
                self.log.append(raw_line.decode("utf-8", "replace").rstrip())
        finally:
            returncode = await process.wait()
            if self.state == "cancelled":
                pass
            elif returncode == 0:
                self.state = "success"
            else:
                self.state = "failed"
                self.error = f"{self.provider} login exited with code {returncode}"

    async def send_input(self, text):
        if self.provider == "gemini":
            raise BridgeError("Finish Gemini sign-in in the browser")
        if self.process is None or self.process.returncode is not None or self.process.stdin is None:
            raise BridgeError("No sign-in is waiting for input")
        self.process.stdin.write(f"{text}\n".encode())
        await self.process.stdin.drain()

    async def cancel(self):
        if self.process is None or self.process.returncode is not None:
            self.state = "idle"
            return
        self.state = "cancelled"
        self.process.terminate()
        try:
            await asyncio.wait_for(self.process.wait(), timeout=10)
        except TimeoutError:
            self.process.kill()
            await self.process.wait()
        self.state = "idle"


# --- Projects -----------------------------------------------------------------


@endpoint
async def list_projects(request: Request):
    bridge = bridge_of(request)

    def rows():
        # Keep the normal per-project root and permission checks, but reuse the reader.
        with bridge.store.reading():
            return [{**p, "access": bridge.get_project_access(p["id"])} for p in bridge.list_projects()]

    return JSONResponse(await run(rows))


@endpoint
async def project_groups(request: Request):
    bridge = bridge_of(request)
    if request.method == "GET":
        return JSONResponse({"groups": await run(bridge.project_groups)})
    body = _only(await _body(request), "groups")
    return JSONResponse({"groups": await run(bridge.save_project_groups, body.get("groups"))})


@endpoint
async def project_security_score(request: Request):
    return JSONResponse(await run(bridge_of(request).project_security_score, request.path_params["project_id"]))


async def project_activity(request: Request):
    return JSONResponse(await run(bridge_of(request).project_activity))


def _drive_roots():
    if os.name != "nt":
        return []
    if hasattr(os, "listdrives"):
        return os.listdrives()
    import ctypes

    mask = ctypes.windll.kernel32.GetLogicalDrives()
    return [f"{chr(65+i)}:/" for i in range(26) if mask & (1 << i)]


@endpoint
async def browse(request: Request):
    """List subdirectories of a path, so the UI can offer a folder picker without a
    native OS dialog (a plain local web page cannot open one). This exposes nothing
    `project add <any path>` could not already reach from the CLI — only directory
    *names*, never file contents — and every path a user actually submits is still
    re-validated by register_project/create_project's own symlink/traversal checks."""
    raw = request.query_params.get("path")
    recent = not raw and request.query_params.get("recent") == "1"
    remembered = False
    if recent:
        bridge = bridge_of(request)
        previous = bridge.store.one("SELECT value FROM operator_settings WHERE key='last_project_parent'")
        if previous and Path(previous["value"]).is_dir():
            raw = previous["value"]
            remembered = True
    raw = raw or str(Path.home())
    target = Path(raw).expanduser()
    if not target.is_absolute():
        raise BridgeError("Path must be absolute")
    if not target.is_dir():
        raise BridgeError("Not a directory")
    entries = []
    python_files = request.query_params.get("python") == "1"
    scripts = []
    try:
        for child in sorted(target.iterdir(), key=lambda p: p.name.lower()):
            try:
                if child.is_dir() and not child.is_symlink():
                    entries.append(child.name)
                elif python_files and child.suffix.lower() == ".py" and not child.is_symlink() and child.is_file():
                    scripts.append(child.name)
            except OSError:
                continue
    except OSError as exc:
        raise BridgeError(f"Cannot list directory: {exc}") from None
    return JSONResponse(
        {
            "path": str(target),
            "parent": str(target.parent) if target.parent != target else None,
            "directories": entries,
            **({"scripts": scripts, "drives": _drive_roots()} if python_files else {}),
            **({"remembered": remembered, "default_parent": str(bridge.projects_directory())} if recent else {}),
        }
    )


def _remember_parent(bridge, project):
    bridge.store.execute("INSERT INTO operator_settings VALUES('last_project_parent',?) "
                         "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(Path(project["root"]).parent),))


@endpoint
async def add_project(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    path = body.get("path")
    if not path:
        raise BridgeError("path is required")
    registered = await run(
        bridge.register_project,
        path,
        body.get("id"),
        body.get("purpose"),
        body.get("language"),
    )
    await run(bridge.apply_new_project_workflow, registered["id"])
    if body.get("enable_write"):
        confirm = body.get("confirm", "")
        registered = {
            **registered,
            "access": await run(bridge.authorize_project_web, registered["id"], confirm),
        }
    await run(_remember_parent, bridge, registered)
    return JSONResponse(registered)


@endpoint
async def create_project(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    project_id = body.get("id")
    if not project_id:
        raise BridgeError("id is required")
    choose_team = body.get("auto_team") is True and not body.get("profile")
    if choose_team:
        statuses = await run(provider_login_status)
        available = {key for key, status in statuses.items() if status["logged_in"]}
    created = await run(
        bridge.create_project,
        project_id,
        body.get("path"),
        body.get("language"),
        body.get("profile"),
    )
    if choose_team:
        profile = "best-model" if available else "chatgpt-only"
        await run(bridge.configure_profile, created["id"], profile, available)
    await run(bridge.apply_new_project_workflow, created["id"])
    if body.get("enable_write"):
        confirm = body.get("confirm", "")
        created = {
            **created,
            "access": await run(bridge.authorize_project_web, created["id"], confirm),
        }
    await run(_remember_parent, bridge, created)
    return JSONResponse(created)


@endpoint
async def export_project(request: Request):
    project_id = request.path_params["project_id"]
    bundle = await run(bridge_of(request).export_project_bundle, project_id)
    return Response(
        bundle,
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="memowagon-{project_id}.json"',
            "Cache-Control": "no-store",
        },
    )


@endpoint
async def import_project(request: Request):
    from ..core.project_bundle import MAX_BYTES

    path = request.query_params.get("path")
    if not path:
        raise BridgeError("Choose an existing project folder")
    if int(request.headers.get("content-length", "0")) > MAX_BYTES:
        raise BridgeError("Project bundle exceeds 256 MB")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise BridgeError("Project bundle exceeds 256 MB")
        data.extend(chunk)
    result = await run(bridge_of(request).import_project_bundle, bytes(data), path)
    return JSONResponse(result)


@endpoint
async def authorize_preview(request: Request):
    bridge = bridge_of(request)
    result = await run(bridge.authorize_preview, request.path_params["project_id"])
    return JSONResponse(result)


@endpoint
async def deregister_preview(request: Request):
    bridge = bridge_of(request)
    result = await run(bridge.deregister_preview, request.path_params["project_id"])
    return JSONResponse(result)


@endpoint
async def remove_preview(request: Request):
    bridge = bridge_of(request)
    delete_files = request.query_params.get("delete_files") == "true"
    result = await run(bridge.remove_preview, request.path_params["project_id"], delete_files)
    return JSONResponse(result)


@endpoint
async def project_files(request: Request):
    service, project = bridge_of(request), request.path_params["project_id"]
    try:
        if request.method == "POST":
            return JSONResponse(await run(project_storage.clean, service, project, await _body(request)))
        return JSONResponse(await run(project_storage.inventory, service, project))
    except OSError as exc:
        raise BridgeError("Check folder permissions and refresh the storage list.") from exc


@endpoint
async def clear_history_preview(request: Request):
    bridge = bridge_of(request)
    result = await run(bridge.clear_history_preview, request.path_params["project_id"])
    return JSONResponse(result)


@endpoint
async def authorize_project(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    result = await run(
        bridge.authorize_project_web, request.path_params["project_id"], body.get("confirm", "")
    )
    return JSONResponse(result)


@endpoint
async def revoke_project(request: Request):
    bridge = bridge_of(request)
    result = await run(bridge.revoke_project_local, request.path_params["project_id"])
    return JSONResponse(result)


@endpoint
async def delete_project(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    result = await run(
        bridge.deregister_project_web, request.path_params["project_id"], body.get("confirm", "")
    )
    return JSONResponse(result)


@endpoint
async def remove_project(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    if not isinstance(body.get("delete_files", False), bool):
        raise BridgeError("delete_files must be a boolean")
    if not isinstance(body.get("keep_records", False), bool):
        raise BridgeError("keep_records must be a boolean")
    result = await run(
        bridge.remove_project_web,
        request.path_params["project_id"],
        body.get("confirm", ""),
        body.get("delete_files", False),
        body.get("keep_records", False),
    )
    return JSONResponse(result)


@endpoint
async def clear_history(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    result = await run(
        bridge.clear_project_history_web,
        request.path_params["project_id"],
        body.get("confirm", ""),
    )
    return JSONResponse(result)


# --- Skills and local MCP servers -------------------------------------------------


@endpoint
async def list_skills(request: Request):
    from ..adapters.skills import list_skills as _list_skills

    bridge = bridge_of(request)
    result = await run(_list_skills, bridge.home)
    return JSONResponse(result)


@endpoint
async def builtin_skills(request: Request):
    from ..adapters.skill_catalog import status

    bridge = bridge_of(request)
    found = await run(status, bridge.home)
    return JSONResponse({**found, "job": request.app.state.skill_install.view()})


@endpoint
async def builtin_skill_install(request: Request):
    """The one place a skill is fetched from the internet: a person's press in the console, for a listed skill."""
    body = await _body(request)
    bridge = bridge_of(request)
    return JSONResponse(request.app.state.skill_install.start(
        bridge.home, request.path_params["skill_id"], body.get("tools"), body.get("replace") is True,
        body.get("repo"), body.get("packages") if isinstance(body.get("packages"), bool) else None))


def _harness_upload(request):
    return Path(bridge_of(request).home) / "harness-incoming.zip"


@endpoint
async def harness_contents(request: Request):
    bridge = bridge_of(request)
    found = await run(bridge.harness_contents)
    return JSONResponse({**found, "template": await run(bridge.team_template),
                         "job": request.app.state.harness_job.view()})


@endpoint
async def harness_export(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    with tempfile.TemporaryDirectory(prefix="ccc-harness-") as folder:
        path = Path(folder) / "harness.zip"
        summary = await run(bridge.export_harness, body.get("selection"), path)
        data = path.read_bytes()
    return Response(data, media_type="application/zip", headers={
        "Content-Disposition": 'attachment; filename="memowagon-harness.zip"', "Cache-Control": "no-store",
        "X-CCC-Harness-Left-Out": str(len(summary["left_out"]))})


@endpoint
async def harness_inspect(request: Request):
    """Take an uploaded harness file and say what is in it. Nothing is changed yet."""
    from ..core.harness import MAX_TOTAL

    if int(request.headers.get("content-length", "0")) > MAX_TOTAL:
        raise BridgeError("The harness file is too large")
    path = _harness_upload(request)
    size = 0
    with path.open("wb") as handle:
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_TOTAL:
                raise BridgeError("The harness file is too large")
            handle.write(chunk)
    return JSONResponse(await run(bridge_of(request).inspect_harness, path))


@endpoint
async def harness_import(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    path = _harness_upload(request)
    if not path.is_file():
        raise BridgeError("Choose the harness file again")
    await run(bridge.inspect_harness, path)
    selection = body.get("selection")
    return JSONResponse(request.app.state.harness_job.run(
        "harness", lambda log: bridge.import_harness(path, selection, log)))


@endpoint
async def harness_apply_team(request: Request):
    body = await _body(request)
    return JSONResponse(await run(bridge_of(request).apply_team_template, body.get("project_id")))


@endpoint
async def skill_search(request: Request):
    from ..adapters.skill_catalog import search

    return JSONResponse(await run(search, request.query_params.get("q", "")))


@endpoint
async def builtin_skill_remove(request: Request):
    from ..adapters.skill_catalog import remove

    body = await _body(request)
    bridge = bridge_of(request)
    return JSONResponse(await run(remove, bridge.home, request.path_params["skill_id"], body.get("tools")))


@endpoint
async def discover_skills(request: Request):
    from ..adapters.skills import discover_skills as _discover_skills

    bridge = bridge_of(request)
    result = await run(_discover_skills, bridge.home)
    access = await run(bridge.skill_access)
    # whether ChatGPT may have each one run, and by which tool
    return JSONResponse([{**item, "chatgpt": access.get(Path(item["path"]).name)} for item in result])


@endpoint
async def skill_chatgpt_access(request: Request):
    """Console only: allow or stop allowing ChatGPT to have a skill run by the local AI."""
    body = _only(await _body(request), "allowed", "tool")
    return JSONResponse(await run(
        bridge_of(request).set_skill_access, request.path_params["name"], body.get("allowed") is True,
        body.get("tool") or "claude"))


def _discovered_skill(bridge: CCCMCP, body: dict) -> dict:
    """Resolve an exact entry shown by discovery, never an arbitrary browser-supplied path."""
    from ..adapters.skills import discover_skills as _discover_skills

    matches = [
        item
        for item in _discover_skills(bridge.home)
        if item["id"] == body.get("id") and item["path"] == body.get("path")
    ]
    if len(matches) != 1:
        raise BridgeError("The selected skill is no longer available; refresh the list")
    found = matches[0]
    if not found["usable"]:
        raise BridgeError(found["reason"] or "This skill cannot be installed")
    return found


@endpoint
async def install_discovered_skill(request: Request):
    from ..adapters.skills import install_skill as _install_skill

    bridge = bridge_of(request)
    body = await _body(request)
    found = await run(_discovered_skill, bridge, body)
    result = await run(_install_skill, bridge.home, found["path"])
    return JSONResponse(result)


@endpoint
async def share_discovered_skill(request: Request):
    """Console only: let ChatGPT and every AI role read a text-only skill, or stop."""
    from ..adapters.skills import share_skill

    bridge = bridge_of(request)
    body = _only(await _body(request), "id", "path", "shared")
    found = await run(_discovered_skill, bridge, body)
    return JSONResponse(await run(share_skill, bridge.home, found["path"], body.get("shared") is True))


@endpoint
async def copy_discovered_skill(request: Request):
    """Console only: put a found skill where Claude Code, Codex or GitHub Copilot reads its skills. A Copilot prompt
    file is converted to a SKILL.md on the way."""
    from ..adapters.skills import copy_to_tool

    bridge = bridge_of(request)
    body = _only(await _body(request), "id", "path", "tool")
    found = await run(_discovered_skill, bridge, body)
    return JSONResponse(await run(copy_to_tool, found["path"], body.get("tool")))


@endpoint
async def remove_global_skill(request: Request):
    from ..adapters.skills import remove_skill as _remove_skill
    from ..core.approval import confirm_web

    bridge = bridge_of(request)
    skill_id = request.path_params["skill_id"]
    body = await _body(request)
    await run(confirm_web, f"REMOVE SKILL {skill_id}", body.get("confirm"))
    result = await run(_remove_skill, bridge.home, skill_id)
    return JSONResponse(result)


@endpoint
async def list_mcp(request: Request):
    bridge = bridge_of(request)
    result = await run(bridge.list_mcp_servers, request.path_params["project_id"])
    return JSONResponse(result)


def _discovered_mcp(bridge: CCCMCP, project_id: str, body: dict) -> dict:
    """Resolve an exact entry shown by discovery, never an arbitrary browser command."""
    root = bridge.project(project_id)["root"]
    matches = [
        item
        for item in mcp_registry.discover(root)
        if item["name"] == body.get("name")
        and item["client"] == body.get("client")
        and item["source_file"] == body.get("source_file")
    ]
    if len(matches) != 1:
        raise BridgeError("The selected MCP server is no longer available; refresh the list")
    found = matches[0]
    if found["transport"] != "stdio":
        raise BridgeError("Only local stdio MCP servers can be installed")
    return found


@endpoint
async def get_memory(request: Request):
    return JSONResponse(await run(bridge_of(request).project_memory, request.path_params["project_id"]))


@endpoint
async def memory_document(request: Request):
    return JSONResponse(await run(bridge_of(request).shared_document, request.path_params["project_id"],
                                  request.query_params.get("name", ""), request.query_params.get("task") or None))


@endpoint(conflict_status=409)
async def save_memory(request: Request):
    body = _only(await _body(request), "base_version", "changes")
    return JSONResponse(await run(bridge_of(request).save_project_memory, request.path_params["project_id"],
                                  body.get("base_version"), body.get("changes")))


@endpoint
async def take_console_screenshot(request: Request):
    """A picture of the console page the person has on screen, saved into the project. The page sends itself as it
    looks now (open sections, what is typed), so the picture is that and not a freshly opened page."""
    from .screenshots import default_name, take

    body = _only(await _body(request), "route", "path", "language", "width", "height", "html")
    project_id = request.path_params["project_id"]
    base = f"{request.url.scheme}://{request.url.netloc}"
    language = body.get("language") or "zh-TW"
    html, route = body.get("html"), body.get("route")
    if not isinstance(html, str) or not html or len(html) > 8_000_000:
        raise BridgeError("This page could not be pictured: it is empty or too large")
    shot_id = secrets.token_urlsafe(24)
    request.app.state.snapshots[shot_id] = html
    try:
        height = body.get("height")
        result = await run(lambda: take(
            bridge_of(request), project_id, url=f"{base}/shot/{shot_id}",
            path=body.get("path") or default_name(route, None, language), language=language,
            width=body.get("width") or 1280, height=900,
            tall=height + 80 if isinstance(height, int) and height > 0 else None))
    finally:
        request.app.state.snapshots.pop(shot_id, None)
    # the page shows the picture at once: where it was saved is not something a person should have to hunt for
    target = await run(bridge_of(request).screenshot_target, project_id, result["path"])
    return JSONResponse({**result, "full_path": str(target),
                         "image": "data:image/png;base64," + base64.b64encode(target.read_bytes()).decode("ascii")})


async def snapshot_page(request: Request):
    """The page being pictured, for the browser that pictures it. Its address cannot be guessed, it is gone once the
    picture is taken, and nothing in it can run."""
    html = request.app.state.snapshots.get(request.path_params["shot_id"])
    if html is None:
        return HTMLResponse("Not found", status_code=404)
    return HTMLResponse(html.replace("<head>", '<head><base href="/">', 1), headers={
        "Content-Security-Policy": "default-src 'self'; script-src 'none'; style-src 'self' 'unsafe-inline'; "
                                   "img-src 'self' data:; font-src 'self' data:"})


@endpoint
async def show_console_screenshot(request: Request):
    """Open the folder of a saved picture, with the picture selected."""
    from .screenshots import reveal

    body = _only(await _body(request), "path")
    target = await run(bridge_of(request).screenshot_target, request.path_params["project_id"], body.get("path"))
    if not target.is_file():
        raise BridgeError("That picture is no longer there")
    await run(reveal, target)
    return JSONResponse({"shown": True})


@endpoint
async def set_console_language(request: Request):
    body = _only(await _body(request), "language")
    return JSONResponse(await run(bridge_of(request).set_console_language, body.get("language")))


@endpoint
async def mcp_checking(request: Request):
    return JSONResponse(await run(mcp_registry.checking))


@endpoint
async def mcp_stop_checking(request: Request):
    await run(mcp_registry.stop_checking)
    return JSONResponse({"ok": True})


@endpoint
async def probe_mcp(request: Request):
    bridge = bridge_of(request)
    project_id = request.path_params["project_id"]
    body = await _body(request)
    found = await run(_discovered_mcp, bridge, project_id, body)
    resolved = await run(
        mcp_registry.resolve_server,
        found["name"],
        found["command"],
        found["args"],
        bridge.project(project_id)["root"],
    )
    tools = await run(mcp_registry.probe_tools, resolved["command"], resolved["args"])
    return JSONResponse({"name": found["name"], "command": resolved["command"], "tools": tools})


@endpoint
async def install_mcp(request: Request):
    bridge = bridge_of(request)
    project_id = request.path_params["project_id"]
    body = await _body(request)
    found = await run(_discovered_mcp, bridge, project_id, body)
    tools = body.get("tools")
    if not isinstance(tools, list) or not tools or any(not isinstance(t, str) for t in tools):
        raise BridgeError("Select at least one MCP tool to enable")
    result = await run(
        bridge.install_mcp_server,
        project_id,
        found["name"],
        found["command"],
        found["args"],
        tools,
    )
    return JSONResponse(result)


@endpoint
async def probe_mcp_by_name(request: Request):
    """Preview a server by name alone, the same way `skill install mcp <name>` resolves it:
    an exact/close match from a client's config, or a PATH command named `<name>`,
    `<name>-mcp` or `<name>-server`. Covers tools that run but were never registered in any
    MCP client config (for example a bare pip/npm install), so they aren't missed just
    because they don't appear in the discovered-servers table."""
    bridge = bridge_of(request)
    project_id = request.path_params["project_id"]
    body = await _body(request)
    name = (body.get("name") or "").strip()
    if not name:
        raise BridgeError("Enter an MCP server name")
    resolved = await run(
        mcp_registry.resolve_server,
        name,
        (body.get("command") or "").strip() or None,
        None,
        bridge.project(project_id)["root"],
    )
    tools = await run(mcp_registry.probe_tools, resolved["command"], resolved["args"])
    return JSONResponse({**resolved, "tools": tools})


@endpoint
async def install_mcp_by_name(request: Request):
    bridge = bridge_of(request)
    project_id = request.path_params["project_id"]
    body = await _body(request)
    name = (body.get("name") or "").strip()
    if not name:
        raise BridgeError("Enter an MCP server name")
    tools = body.get("tools")
    if not isinstance(tools, list) or not tools or any(not isinstance(t, str) for t in tools):
        raise BridgeError("Select at least one MCP tool to enable")
    result = await run(
        bridge.install_mcp_server,
        project_id,
        name,
        (body.get("command") or "").strip() or None,
        None,
        tools,
    )
    return JSONResponse(result)


@endpoint
async def search_mcp_catalog(request: Request):
    from ..adapters import mcp_catalog

    return JSONResponse(await run(mcp_catalog.search, request.query_params.get("q", "")))


def _catalog_server(bridge: CCCMCP, body: dict):
    """Look the server up again by its registry name and make it runnable: nothing runnable comes from the browser."""
    from ..adapters import mcp_catalog

    item = mcp_catalog.find(body.get("registry_name"))
    command, args = mcp_catalog.command_for(bridge.home, item, body.get("values"))
    return item["name"], command, args


@endpoint
async def probe_catalog_mcp(request: Request):
    bridge = bridge_of(request)
    bridge.project(request.path_params["project_id"])
    body = _only(await _body(request), "registry_name", "values")
    name, command, args = await run(_catalog_server, bridge, body)
    tools = await run(mcp_registry.probe_tools, command, args, 240)      # the first start downloads the package
    return JSONResponse({"name": name, "command": " ".join([command, *args]), "tools": tools})


@endpoint
async def install_catalog_mcp(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "registry_name", "values", "tools")
    tools = body.get("tools")
    if not isinstance(tools, list) or not tools or any(not isinstance(t, str) for t in tools):
        raise BridgeError("Select at least one MCP tool to enable")
    name, command, args = await run(_catalog_server, bridge, body)
    return JSONResponse(await run(
        bridge.install_mcp_server, request.path_params["project_id"], name, command, args, tools,
        f"registry:{body['registry_name']}"))


@endpoint
async def remove_mcp(request: Request):
    bridge = bridge_of(request)
    result = await run(
        bridge.remove_mcp_server,
        request.path_params["project_id"],
        request.path_params["name"],
    )
    return JSONResponse(result)


@endpoint
async def installed_mcp_tools(request: Request):
    bridge = bridge_of(request)
    project_id = request.path_params["project_id"]
    name = request.path_params["name"]

    def describe():
        spec = bridge._installed_mcp(project_id, name)
        allowed = set(spec["allowed_tools"])
        return [
            tool
            for tool in mcp_registry.describe_tools(project_id, spec["command"], spec["args"])
            if tool["name"] in allowed
        ]

    return JSONResponse(await run(describe))


@endpoint
async def call_mcp_tool(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    result = await run(
        bridge.call_installed_mcp_tool,
        request.path_params["project_id"],
        request.path_params["name"],
        request.path_params["tool"],
        body.get("arguments", {}),
    )
    return JSONResponse(result)


@endpoint
async def mcp_calls(request: Request):
    bridge = bridge_of(request)
    result = await run(bridge.mcp_call_log, 50)
    return JSONResponse(result)


# --- Settings -------------------------------------------------------------------


@endpoint
async def get_settings(request: Request):
    bridge = bridge_of(request)
    project_id = request.path_params["project_id"]

    def overview():
        with bridge.lock(project_id), bridge.store.reading():
            return bridge.provider_overview(project_id), bridge.workflow_catalog(project_id)

    result, catalog = await run(overview)
    result["workflow_choices"] = [
        {"id": f["id"], "name": f["name"], "legacy": bool(f.get("legacy")),
         "builtin": f["id"] in BUILTIN_FLOWS, "summary": f.get("summary", ""),
         "goal_ready": goal_blocker(f) is None,
         "steps": [{"role": s["role"], "role_ref": s.get("role_ref")} for s in f["steps"]]}
        for f in catalog["workflows"]
    ]
    result["custom_roles"] = catalog["custom_roles"]
    return JSONResponse(result)


@endpoint
async def set_profile(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    result = await run(
        bridge.configure_profile, request.path_params["project_id"], body.get("profile")
    )
    return JSONResponse(result)


@endpoint
async def set_language(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    result = await run(
        bridge.configure_language, request.path_params["project_id"], body.get("language")
    )
    return JSONResponse(result)


@endpoint
async def set_runtime(request: Request):
    body = await _body(request)
    if "runtime" not in body:
        raise BridgeError("runtime is required; use null to clear")
    result = await run(
        bridge_of(request).configure_runtime, request.path_params["project_id"], body["runtime"]
    )
    return JSONResponse(result)


@endpoint
async def check_runtime(request: Request):
    body = await _body(request)
    result = await run(
        bridge_of(request).check_project_runtime,
        request.path_params["project_id"], body.get("runtime"),
    )
    return JSONResponse(result)


@endpoint
async def discover_installed_runtimes(request: Request):
    """Installed interpreters of one language, for the project's language and version picker."""
    language = request.query_params.get("language", "")
    return JSONResponse({"language": language,
                         "runtimes": await run(bridge_of(request).discover_runtimes, language)})


@endpoint
async def set_test_command(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    result = await run(
        bridge.configure_test_command, request.path_params["project_id"], body.get("command")
    )
    return JSONResponse(result)


@endpoint
async def task_gate_decision(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    return JSONResponse(await run(
        bridge.resolve_flow_gate,
        request.path_params["project_id"],
        request.path_params["task_id"],
        body.get("decision"),
        body.get("note") or "",
    ))


# --- Role studio ------------------------------------------------------------------
#
# Custom roles are created and edited here and nowhere else: the console's session token is the
# local authorization. There is deliberately no MCP tool, CLI command or settings.json route for
# any of this, so a ChatGPT conversation or a file in the repository cannot write a role's
# instructions or accept a change to a role's fixed contract.


@endpoint
async def task_contract(request: Request):
    bridge = bridge_of(request)
    return JSONResponse(await run(
        bridge.task_contract_status,
        request.path_params["project_id"],
        request.path_params["task_id"],
    ))


@endpoint
async def accept_task_contract(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    _only(body, "step_id", "snapshot_id", "contract_hash", "confirmation")
    return JSONResponse(await run(
        bridge.accept_contract_drift_web,
        request.path_params["project_id"],
        request.path_params["task_id"],
        body.get("step_id"),
        body.get("snapshot_id"),
        body.get("contract_hash"),
        body.get("confirmation"),
    ))


# --- Tasks (read-only) -----------------------------------------------------------


@endpoint
async def list_tasks(request: Request):
    bridge = bridge_of(request)
    result = await run(bridge.list_tasks, request.path_params["project_id"])
    return JSONResponse(result)


@endpoint
async def task_status(request: Request):
    bridge = bridge_of(request)
    result = await run(
        bridge.get_task_status, request.path_params["project_id"], request.path_params["task_id"]
    )
    from ..core.visual_delivery import task_direction

    result["design_direction"] = await run(task_direction, bridge, request.path_params["project_id"],
                                            request.path_params["task_id"], result.get("requirement", ""))
    return JSONResponse(result)


@endpoint
async def task_result(request: Request):
    bridge = bridge_of(request)
    result = await run(
        bridge.get_task_result, request.path_params["project_id"], request.path_params["task_id"]
    )
    return JSONResponse(result)


@endpoint
async def task_handoff(request: Request):
    bridge = bridge_of(request)
    result = await run(
        bridge.task_handoff, request.path_params["project_id"], request.path_params["task_id"]
    )
    return JSONResponse(result)


@endpoint
async def task_take_over(request: Request):
    body = _only(await _body(request), "execution_id", "tool")
    tool = body.get("tool")
    if (not isinstance(body.get("execution_id"), str) or tool not in ("codex", "claude", "gemini")
            or not (await run(provider_login_status)).get(tool, {}).get("logged_in")):
        raise BridgeError("Sign in to an installed AI tool before continuing.")
    return JSONResponse(await run(
        bridge_of(request).take_over_handoff, request.path_params["project_id"],
        request.path_params["task_id"], body["execution_id"], tool))


@endpoint
async def task_change_tool(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    return JSONResponse(await run(
        bridge.change_task_tool, request.path_params["project_id"], request.path_params["task_id"],
        body.get("role"), body.get("tool"), body.get("redo_now") is True, str(body.get("note") or "")[:LONG_TEXT],
        {"model": body.get("model"), "effort": body.get("effort")} if "model" in body or "effort" in body else None))


@endpoint
async def task_find_credentials(request: Request):
    body = _only(await _body(request), "execution_id")
    return JSONResponse(await run(
        bridge_of(request).find_credential_matches, request.path_params["project_id"],
        request.path_params["task_id"], body.get("execution_id")))


@endpoint
async def task_allow_credentials(request: Request):
    """The person says what stopped a step holds no real secret. Console only: no AI can call this."""
    body = _only(await _body(request), "execution_id")
    return JSONResponse(await run(
        bridge_of(request).allow_credential_findings, request.path_params["project_id"],
        request.path_params["task_id"], body.get("execution_id")))


@endpoint
async def task_rename(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    return JSONResponse(await run(
        bridge.rename_task, request.path_params["project_id"], request.path_params["task_id"],
        body.get("title", "")))


@endpoint
async def task_liveness(request: Request):
    """Whether the step the record calls working really is: looked at on the computer, not read from the record."""
    bridge = bridge_of(request)
    return JSONResponse(await run(
        bridge.task_liveness, request.path_params["project_id"], request.path_params["task_id"]))


@endpoint
async def task_continuation(request: Request):
    # Read-only: the same package as `ccc-mcp task continue`. Without ?target it is the
    # plain handoff report; with ?target=claude|codex|chatgpt it is a Continuation Prompt.
    bridge = bridge_of(request)
    target = request.query_params.get("target") or None
    text = await run(
        bridge.continuity_handoff,
        request.path_params["project_id"],
        request.path_params["task_id"],
        target=target,
    )
    return JSONResponse({"target": target, "text": text})


@endpoint
async def task_timeline(request: Request):
    bridge = bridge_of(request)
    return JSONResponse(await run(
        bridge.task_timeline, request.path_params["project_id"], request.path_params["task_id"]
    ))


@endpoint
async def experience_image(request: Request):
    params = request.path_params
    copy = request.method == "POST"
    if copy:
        _only(await _body(request))
    result = await run(bridge_of(request).experience_picture, params["project_id"], params["run_id"],
                       params["name"], copy=copy)
    return JSONResponse(result if copy else {"image": base64.b64encode(result).decode("ascii")},
                        headers={"Cache-Control": "no-store"})


@endpoint
async def experience_action(request: Request):
    p = request.path_params
    keys = ("path", "version", "confirmed") if p["action"] in {"keep", "replace"} else ()
    if p["action"] == "solve":
        keys = ("issue",)
    choice = _only(await _body(request), *keys)
    result = await run(bridge_of(request).experience_action, p["project_id"], p["run_id"], p["action"], choice)
    return JSONResponse(result)


@endpoint
async def experience_retry(request: Request):
    _only(await _body(request))
    params = request.path_params
    result = await run(bridge_of(request).start_experience, params["project_id"], params["kind"],
                       params["work_id"], force=True)
    return JSONResponse({"id": result})


@endpoint
async def task_artifacts(request: Request):
    bridge = bridge_of(request)
    return JSONResponse(await run(
        bridge.task_artifacts, request.path_params["project_id"], request.path_params["task_id"]
    ))


@endpoint
async def task_changes(request: Request):
    bridge = bridge_of(request)
    return JSONResponse(await run(
        bridge.task_changes, request.path_params["project_id"], request.path_params["task_id"]
    ))


@endpoint
async def task_pause(request: Request):
    bridge = bridge_of(request)
    return JSONResponse(await run(
        bridge.pause_task, request.path_params["project_id"], request.path_params["task_id"]
    ))


@endpoint
async def task_resume(request: Request):
    bridge = bridge_of(request)
    return JSONResponse(await run(
        bridge.resume_task, request.path_params["project_id"], request.path_params["task_id"]
    ))


@endpoint
async def task_resume_dispatch(request: Request):
    """Finish a hand-over that was committed but never started (waiting_on DISPATCH_RETRY_NEEDED)."""
    bridge = bridge_of(request)
    return JSONResponse(await run(
        bridge.resume_pending_dispatch, request.path_params["project_id"],
        request.path_params["task_id"],
    ))


@endpoint
async def task_close(request: Request):
    """The person closes the task as finished. Console only: no MCP tool does this, so an AI's "the user
    agreed" never finishes a task."""
    body = await _body(request)
    return JSONResponse(await run(
        bridge_of(request).close_task_by_user, request.path_params["project_id"],
        request.path_params["task_id"], body.get("note") or "",
    ))


@endpoint
async def task_run_tests(request: Request):
    """Start the project's host tests for a task (they run in the background; the result lands in the
    task's conversation like the automatic run's)."""
    bridge = bridge_of(request)
    return JSONResponse(await run(
        bridge.start_host_tests, request.path_params["project_id"], request.path_params["task_id"],
    ))


@endpoint
async def task_stop(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    return JSONResponse(await run(
        bridge.cancel_task, request.path_params["project_id"], request.path_params["task_id"],
        body.get("reason", ""),
    ))


@endpoint
async def task_delete(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "stop")
    return JSONResponse(await run(
        bridge.delete_task, request.path_params["project_id"], request.path_params["task_id"],
        body.get("stop") is True,
    ))


@endpoint
async def task_message(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    return JSONResponse(await run(
        bridge.add_task_message, request.path_params["project_id"], request.path_params["task_id"],
        body.get("content", ""), body.get("pause", True),
    ))


@endpoint
async def task_restart(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    return JSONResponse(await run(
        bridge.restart_from_step, request.path_params["project_id"], request.path_params["task_id"],
        body.get("step"), body.get("content", ""),
    ))


# --- Imported custom roles: the one place a person trusts one ---------------------------------
# Roles are no longer created in the console. A role that arrives in an imported backup stays off
# until a person at this console types the phrase for that exact version; nothing else can switch it on.


@endpoint(conflict_status=409)
async def save_team_settings(request: Request):
    body = _only(await _body(request), "revision", "changes")
    return JSONResponse(await run(
        bridge_of(request).save_team_settings, request.path_params["project_id"],
        body.get("revision"), body.get("changes"),
    ))


@endpoint
async def set_role(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "role", "provider", "model", "effort", "quota_fallback")
    return JSONResponse(await run(
        bridge.configure_role, request.path_params["project_id"], body.get("role"),
        body.get("provider"), body.get("model") or None, body.get("effort") or None,
        body.get("quota_fallback") or None,
    ))


@endpoint
async def set_workflow(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "workflow")
    return JSONResponse(await run(
        bridge.configure_workflow, request.path_params["project_id"], body.get("workflow")))


@endpoint
async def set_review_gate(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "ar_strictness", "max_rounds", "escalation")
    return JSONResponse(await run(
        bridge.configure_review_gate, request.path_params["project_id"], body.get("ar_strictness"),
        body.get("max_rounds"), body.get("escalation")))


# Your own roles and workflows. One compact surface: a role is a name, a base role (which alone decides
# what it may do) and its instructions; a workflow is a name and an ordered list of roles.


@endpoint
async def get_role(request: Request):
    bridge = bridge_of(request)
    project_id, role_ref = request.path_params["project_id"], request.path_params["role_ref"]
    role = await run(bridge.get_custom_role, project_id, role_ref)
    return JSONResponse({"role": role, "usage": await run(bridge.custom_role_usage, project_id, role_ref)})


@endpoint
async def create_role(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "name", "base_role", "instructions", "runtime")
    instructions = body.get("instructions") or ""
    return JSONResponse(await run(
        bridge.create_custom_role, request.path_params["project_id"], body.get("name"),
        body.get("base_role"), prompt={"mode": "freeform", "freeform": instructions},
        runtime=body.get("runtime"), actor="local-console",
    ))


@endpoint(conflict_status=409)
async def update_role(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "expected_version", "name", "instructions", "runtime")
    changes = {}
    if "name" in body:
        changes["name"] = body["name"]
    if "instructions" in body:
        changes["prompt"] = {"mode": "freeform", "freeform": body["instructions"]}
    if "runtime" in body:
        changes["runtime"] = body["runtime"]
    return JSONResponse(await run(
        bridge.update_custom_role, request.path_params["project_id"], request.path_params["role_ref"],
        changes, expected_version=body.get("expected_version"), actor="local-console",
    ))


@endpoint
async def set_role_status(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "status")
    return JSONResponse(await run(
        bridge.set_custom_role_status, request.path_params["project_id"],
        request.path_params["role_ref"], body.get("status"), actor="local-console",
    ))


@endpoint(conflict_status=409)
async def save_workflow(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "steps", "name", "id", "revision", "select")
    return JSONResponse(await run(
        bridge.save_workflow, request.path_params["project_id"], body.get("steps"), body.get("name"),
        body.get("id"), revision=body.get("revision"), select=body.get("select") is True,
    ))


@endpoint(conflict_status=409)
async def delete_workflow(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "revision")
    return JSONResponse(await run(
        bridge.delete_workflow, request.path_params["project_id"], request.path_params["workflow_id"],
        revision=body.get("revision")))


@endpoint
async def pending_roles(request: Request):
    bridge = bridge_of(request)
    project_id = request.path_params["project_id"]
    ids = await run(bridge.pending_imported_roles, project_id)
    roles = []
    for role_ref in ids:
        review = await run(bridge.imported_role_review, project_id, role_ref)
        definition = review["role"]["definition"]
        prompt = definition["prompt"]
        roles.append({
            "id": role_ref, "name": definition["name"], "version": review["confirmation"]["version"],
            "permissions": review["permissions"], "source": review["source"],
            "instruction": prompt["freeform"] if prompt["mode"] == "freeform" else prompt["sections"],
            "version_sha256": review["confirmation"]["version_sha256"],
            "phrase": review["confirmation"]["phrase"],
        })
    return JSONResponse({"pending": roles})


@endpoint
async def confirm_role_import(request: Request):
    """Switch on an imported role. Only this route can: the person must hold the console's session
    token and type the phrase for this exact role version."""
    bridge = bridge_of(request)
    body = _only(await _body(request), "version", "version_sha256", "confirmation")
    return JSONResponse(await run(
        bridge.confirm_imported_role_web, request.path_params["project_id"],
        request.path_params["role_ref"], body.get("version"), body.get("version_sha256"), [],
        body.get("confirmation"),
    ))


# --- Context / Skills / MCP ------------------------------------------------------


@endpoint
async def session_info(request: Request):
    bridge = bridge_of(request)
    return JSONResponse({"home": str(bridge.home), "version": __version__})


def _running_work(bridge):
    """How many agent runs and goal runs are under way, in every project."""
    with bridge.store.connect() as conn:
        agents = conn.execute("SELECT COUNT(*) FROM agent_executions WHERE status='RUNNING'").fetchone()[0]
        goals = conn.execute("SELECT COUNT(*) FROM goal_runs WHERE status IN ('RUNNING','VERIFYING')").fetchone()[0]
    return agents + goals


@endpoint
async def version_status(request: Request):
    """The running version and PyPI's newest one, for the notice next to the version in the console."""
    return JSONResponse(await run(self_update.status))


@endpoint
async def version_update(request: Request):
    """Install the newest version. It runs once the console is started again."""
    bridge = bridge_of(request)
    _only(await _body(request))
    return JSONResponse(await run(lambda: self_update.update(_running_work(bridge))))


# --- Onboarding (first-run status) ----------------------------------------------


# --- Connect (ChatGPT Tunnel) ----------------------------------------------------


def _chat_clients(home):
    import sys
    from urllib.parse import urlsplit

    from ..infra.config import setting_env

    urls = [setting_env("OAUTH_" + key, "") for key in ("ISSUER", "AUDIENCE", "JWKS_URL")]
    remote = None
    try:
        parsed = [urlsplit(url) for url in urls]
        if all(p.scheme == "https" and p.hostname and not (p.username or p.password or p.query or p.fragment)
               for p in parsed) and parsed[1].path.rstrip("/").endswith("/mcp"):
            remote = urls[1]
    except ValueError:
        pass
    server = {"command": sys.executable, "args": ["-m", "ccc_mcp", "--home", str(home), "serve"]}
    return {"remote": remote, "desktop": {"mcpServers": {"memowagon": server}}}


@endpoint
async def copilot_quota(request: Request):
    return JSONResponse(await request.app.state.copilot_plan.refresh(), headers={"Cache-Control": "no-store"})


@endpoint
async def agent_usage(request: Request):
    bridge = bridge_of(request)
    await run(bridge.claude_plan.refresh)
    return JSONResponse(await run(bridge.agent_usage))


@endpoint
async def connect_status(request: Request):
    """Everything cheap and local — no subprocess spawn — so the Connect page can
    render immediately. `provider_login_status` (which shells out to `codex`/`claude`
    and can take a perceptible moment) is its own endpoint, fetched separately and
    patched in once ready, instead of blocking the whole page behind it."""
    bridge = bridge_of(request)
    manager: ConnectionManager = request.app.state.connection_manager
    remembered, tunnel_installed = await asyncio.gather(
        run(remembered_tunnels, bridge.home),
        run(lambda: tunnel_client_path(bridge.home).is_file()),
    )
    return JSONResponse(
        {
            **manager.status(),
            "chat_clients": _chat_clients(bridge.home),
            "remembered_tunnels": remembered,
            "saved_connections": await run(connection_profiles, bridge.home),
            "latest_connection": await run(latest_connection, bridge.home),
            "tunnel_client_installed": tunnel_installed,
        }
    )


@endpoint
async def connect_providers(request: Request):
    return JSONResponse({"providers": await run(provider_login_status)})


@endpoint
async def provider_model_catalog(request: Request):
    """Models and effort levels the installed Codex / Claude Code CLIs offer (see
    adapters/model_catalog.py); `?refresh=1` asks the CLIs again instead of using the cache."""
    refresh = request.query_params.get("refresh") == "1"
    providers = dict(await run(provider_models, refresh))
    from ..adapters.vscode_copilot import sync_models

    await sync_models(bridge_of(request).home)
    models = await run(bridge_of(request).builtin_models)
    if models:
        providers["copilot"] = {"models": models, "efforts": [],
                                "defaults": {"model": next((m["label"] for m in models if m["default"]), "")}}
    return JSONResponse({"providers": providers})


def _provider_login_manager(request: Request) -> ProviderLoginManager:
    provider = request.path_params["provider"]
    managers = request.app.state.provider_login_managers
    if provider not in managers:
        raise BridgeError("Unsupported provider: use codex, claude or gemini")
    return managers[provider]


@endpoint
async def provider_version(request: Request):
    provider = _provider_login_manager(request).provider
    bridge = bridge_of(request)
    if request.method == "POST":
        body = _only(await _body(request), "auto")
        if "auto" in body:
            await run(cli_updates.set_auto, bridge, provider, body["auto"])
        else:
            return JSONResponse(await run(cli_updates.update, bridge, request.app.state.provider_login_managers,
                                          provider))
    return JSONResponse(await run(cli_updates.status, bridge, provider, request.query_params.get("refresh") == "1"))


@endpoint
async def provider_install(request: Request):
    provider = _provider_login_manager(request).provider
    path = await run(ensure_installed, provider)
    await run(model_catalog.invalidate, provider)
    return JSONResponse({"provider": provider, "path": path})


@endpoint
async def provider_uninstall(request: Request):
    provider = _provider_login_manager(request).provider
    result = await run(uninstall_provider, provider)
    await run(model_catalog.invalidate, provider)
    return JSONResponse(result)


@endpoint
async def provider_login_start(request: Request):
    manager = _provider_login_manager(request)
    try:
        path = native_executable(manager.provider)
    except BridgeError:
        raise BridgeError(f"{manager.provider} is not installed yet — install it first") from None
    await manager.start(path)
    return JSONResponse(manager.status())


@endpoint
async def provider_login_status_view(request: Request):
    return JSONResponse(_provider_login_manager(request).status())


@endpoint
async def provider_login_input(request: Request):
    manager = _provider_login_manager(request)
    body = await _body(request)
    text = body.get("text", "")
    await manager.send_input(text)
    return JSONResponse({"ok": True})


@endpoint
async def provider_login_cancel(request: Request):
    manager = _provider_login_manager(request)
    await manager.cancel()
    return JSONResponse(manager.status())


@endpoint
async def connect_logs(request: Request):
    manager: ConnectionManager = request.app.state.connection_manager
    return JSONResponse({"lines": list(manager.log)})


@endpoint
async def connect_start(request: Request):
    bridge = bridge_of(request)
    manager: ConnectionManager = request.app.state.connection_manager
    if manager.state in {"starting", "connected", "stopping"}:
        raise BridgeError("Already connected; stop the current connection first")
    body = await _body(request)
    profile_id = body.get("profile_id")
    saved = get_connection_profile(bridge.home, profile_id) if profile_id else None
    if profile_id and not saved:
        raise BridgeError("Saved connection not found")
    if saved and body.get("tunnel_id") and body["tunnel_id"] != saved["tunnel_id"]:
        raise BridgeError("Save the changed Tunnel ID before connecting")
    tunnel_id = body.get("tunnel_id") or (saved or {}).get("tunnel_id", "")
    api_key = body.get("api_key") or (
        saved["api_key"] if saved else load_tunnel_key(bridge.home, tunnel_id)
    )
    if not api_key:
        raise BridgeError("No runtime API key given or saved for this tunnel")
    prepared = await run(prepare_tunnel_connection, bridge.home, tunnel_id, api_key)
    if body.get("remember"):
        if profile_id or body.get("name"):
            await run(
                save_connection_profile,
                bridge.home,
                tunnel_id,
                api_key,
                body.get("name") or (saved or {}).get("name"),
                profile_id,
            )
        else:
            await run(save_tunnel_key, bridge.home, tunnel_id, api_key)
    await manager.start(
        prepared["client"], prepared["profile"], prepared["profile_dir"], prepared["env"], tunnel_id
    )
    return JSONResponse(manager.status())


@endpoint
async def connect_stop(request: Request):
    manager: ConnectionManager = request.app.state.connection_manager
    await manager.stop()
    return JSONResponse(manager.status())


@endpoint
async def connect_forget(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    tunnel_id = body.get("tunnel_id", "")
    profile_id = body.get("profile_id")
    forgotten = (
        await run(forget_connection_profile, bridge.home, profile_id)
        if profile_id
        else await run(forget_tunnel_key, bridge.home, tunnel_id)
    )
    return JSONResponse({"tunnel_id": tunnel_id, "forgotten": forgotten})


@endpoint
async def connect_save(request: Request):
    bridge = bridge_of(request)
    body = await _body(request)
    saved = (
        get_connection_profile(bridge.home, body.get("profile_id"))
        if body.get("profile_id")
        else None
    )
    if body.get("profile_id") and not saved:
        raise BridgeError("Saved connection not found")
    tunnel_id = body.get("tunnel_id") or (saved or {}).get("tunnel_id", "")
    api_key = body.get("api_key") or (saved or {}).get("api_key")
    if not api_key:
        raise BridgeError("Runtime API key is required")
    profile = await run(
        save_connection_profile,
        bridge.home,
        tunnel_id,
        api_key,
        body.get("name") or (saved or {}).get("name"),
        body.get("profile_id"),
    )
    return JSONResponse(profile)


# Goals (Stage A): plan and approve only. Approval is the one act here that needs the operator's
# typed phrase on top of the console's session token, exactly like authorizing a project.
@endpoint
async def work_get(request: Request):
    """The Tasks page's data: work groups and single tasks. With `?rev=` equal to the current
    revision nothing is sent back but the revision, so the page can poll cheaply and patch only
    when something moved."""
    bridge = bridge_of(request)
    project = request.path_params["project_id"]
    view = request.query_params.get("view")
    if view == "directories":
        return JSONResponse(await run(bridge.repository_choices, project))

    def estimates():
        from ..core.run_policy import history

        with bridge.store.reading():
            bridge.project(project)
            return history(bridge.store, project)

    if view == "estimates":
        return JSONResponse(await run(estimates))
    overview = await run(bridge.work_overview, project)
    if request.query_params.get("rev") == overview["revision"]:
        return JSONResponse({"revision": overview["revision"], "unchanged": True})
    # Preserve the combined response for existing clients.
    if view != "list" and "rev" not in request.query_params:
        overview["repositories"] = await run(bridge.repository_choices, project)
        overview["history"] = await run(estimates)
    return JSONResponse(overview)


@endpoint
async def work_provider(request: Request):
    bridge = bridge_of(request)
    project = request.path_params["project_id"]
    body = _only(await _body(request), "requirement", "route")
    text = body.get("requirement")
    if not isinstance(text, str) or not text.strip() or len(text) > 100000:
        raise BridgeError("Describe what you want first.")
    return JSONResponse(await run(bridge.work_provider_choice, project, text.strip(), body.get("route") == "goal"))


@endpoint
async def work_task(request: Request):
    """A new standalone task must never replace another unfinished task's requirements."""
    bridge = bridge_of(request)
    project = request.path_params["project_id"]
    body = _only(await _body(request), "requirement", "working_directory", "local_tools", "local_analysis", "required_skill")
    text = body.get("requirement")
    local = body.get("local_tools", True)
    if not isinstance(text, str) or not text.strip() or len(text) > 100000 or not isinstance(local, bool):
        raise BridgeError("Describe what you want first.")
    if reason := await run(bridge._chat_blocker, project):
        raise BridgeError(reason)
    team = None
    if body.get("local_analysis"):
        # Re-read the roster. Pin the existing local analyst only for this task.
        preview = await run(bridge.work_provider_choice, project, text.strip())
        provider = preview["provider"]
        if (not preview.get("local_analysis") or provider != body["local_analysis"]
                or provider not in ("codex", "claude", "gemini", "copilot")):
            raise BridgeError("This step has changed. Refresh the task before continuing.")
        settings = await run(bridge.get_project_settings, project)
        analyst = settings["roles"]["SA"]
        team = (dict(tool=provider, model=analyst.get("model"), effort=analyst.get("effort")), True)
    result = await run(bridge.start_project_request, project, text.strip(), new_stream=True,
                       local_tools=local, working_directory=body.get("working_directory"), chat_team=team,
                       required_skill=body.get("required_skill"))
    return JSONResponse({"id": result["workstream"]["id"]})


@endpoint
async def work_start(request: Request):
    """Start a work group from the console: the same call ChatGPT's start_goal makes."""
    bridge = bridge_of(request)
    body = _only(await _body(request), "requirement", "title", "request_key", "confirm_new", "workflow",
                 "security_review", "mode", "auto_plan", "required", "token_limit", "working_directory")
    mode = body.get("mode")
    auto_plan = body.get("auto_plan", True)
    if mode not in (None, "auto", "quick", "standard", "custom") or not isinstance(auto_plan, bool):
        raise BridgeError("Choose a planning mode and whether to start planning.")
    workflow = body.get("workflow")
    if workflow is not None and not isinstance(workflow, str):
        raise BridgeError("workflow must be a team id")
    security = body.get("security_review", False)
    if not isinstance(security, bool):
        raise BridgeError("security_review must be a boolean")
    started = await run(
        bridge.start_goal_work, request.path_params["project_id"], body.get("requirement", ""),
        body.get("title"), body.get("request_key"), bool(body.get("confirm_new")), None, auto_plan,
        workflow or None, mode=mode, working_directory=body.get("working_directory"),
        required=body.get("required"), token_limit=body.get("token_limit"),
    )
    if security and started.get("id") and started.get("status") == "created":
        await run(bridge.set_goal_security_default, request.path_params["project_id"], started["id"], True)
    return JSONResponse(started)


@endpoint
async def goal_rename(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "title")
    return JSONResponse(await run(
        bridge.rename_goal, request.path_params["project_id"], request.path_params["goal_id"],
        body.get("title", ""),
    ))


@endpoint
async def goal_delete(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "stop")
    return JSONResponse(await run(
        bridge.delete_goal, request.path_params["project_id"], request.path_params["goal_id"],
        body.get("stop") is True,
    ))


@endpoint
async def goal_get(request: Request):
    bridge = bridge_of(request)
    project_id = request.path_params["project_id"]
    goal = await run(bridge.get_goal, project_id, request.path_params["goal_id"])
    from ..core.visual_delivery import direction

    goal["design_direction"] = direction(goal["requirement"], (goal.get("plan") or {}).get("plan"))
    goal["role_settings"] = await run(bridge.goal_role_settings, project_id, goal)
    goal["reading_settings"] = await run(bridge.reading_settings, project_id)
    if (not goal.get("plan") or goal.get("reading_update")) and goal.get("state") != "CANCELLED":
        from ..core.experience_actions import correction_items

        items = await run(correction_items, bridge, project_id, goal["id"])
        if items:
            goal["correction_items"] = items
    return JSONResponse(goal)


@endpoint
async def save_reading_settings(request: Request):
    body = _only(await _body(request), "explain", "translate", "fallback")
    return JSONResponse(await run(
        bridge_of(request).save_reading_settings, request.path_params["project_id"], body))


@endpoint
async def goal_model_check(request: Request):
    from ..core.smart_delivery import probe

    body = await _body(request)
    if body.get("confirm") is not True:
        raise BridgeError("Confirm the model check first.")
    return JSONResponse(await run(probe, bridge_of(request), request.path_params["project_id"],
                                  request.path_params["goal_id"], body.get("provider")))


@endpoint
async def goal_save_role_settings(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "planner", "roles", "delivery", "local_tools", "step_minutes")
    return JSONResponse(await run(
        bridge.save_goal_role_settings, request.path_params["project_id"],
        request.path_params["goal_id"], body,
    ))


@endpoint
async def goal_git_baseline(request: Request):
    """Make the project's first Git commit, for the goal's start checklist. Console only."""
    body = _only(await _body(request), "goal_id")
    if "goal_id" in body and not isinstance(body["goal_id"], str):
        raise BridgeError("Goal not found")
    return JSONResponse(await run(bridge_of(request).create_goal_git_baseline, request.path_params["project_id"],
                                  body.get("goal_id")))


@endpoint
async def goal_use_reading(request: Request):
    from ..core.reading_corrections import adopt

    body = _only(await _body(request), "run")
    return JSONResponse(await run(adopt, bridge_of(request), request.path_params["project_id"],
                                  request.path_params["goal_id"], body.get("run")))


@endpoint
async def goal_plan(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "change_request", "base_version", "provider")
    if body.get("provider") not in (None, "codex", "claude", "gemini", "copilot"):
        raise BridgeError("provider must be codex, claude, gemini or copilot")
    return JSONResponse(await run(
        bridge.request_goal_plan, request.path_params["project_id"],
        request.path_params["goal_id"], body.get("change_request"), body.get("base_version"),
        body.get("provider"),
    ))


@endpoint
async def goal_plan_cancel(request: Request):
    bridge = bridge_of(request)
    return JSONResponse(await run(
        bridge.cancel_planning_run, request.path_params["project_id"],
        request.path_params["goal_id"],
    ))


@endpoint
async def goal_import(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "plan", "base_version", "note")
    return JSONResponse(await run(
        bridge.import_goal_plan, request.path_params["project_id"],
        request.path_params["goal_id"], body.get("plan"), body.get("base_version"),
        body.get("note", ""),
    ))


@endpoint
async def goal_approve(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "version", "sha256", "confirm")
    version = body.get("version")
    if isinstance(version, bool) or not isinstance(version, int):
        raise BridgeError("version must be a whole number")
    return JSONResponse(await run(
        bridge.approve_goal_web, request.path_params["project_id"],
        request.path_params["goal_id"], version, body.get("sha256", ""), body.get("confirm", ""),
    ))


@endpoint(conflict_status=409)
async def goal_phase_team(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "base_version", "steps")
    return JSONResponse(await run(
        bridge.save_goal_phase_team, request.path_params["project_id"], request.path_params["goal_id"],
        request.path_params["phase_id"], body.get("base_version"), body.get("steps"),
    ))


@endpoint
async def goal_restart(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "continue_rest", "remove_dispatch_limit")
    args = request.path_params["project_id"], request.path_params["goal_id"]
    if body.get("continue_rest") is True:
        return JSONResponse(await run(bridge.prepare_goal_continuation, *args,
                                      remove_dispatch_limit=body.get("remove_dispatch_limit") is True))
    return JSONResponse(await run(bridge.prepare_goal_restart, *args))


@endpoint
async def goal_cancel(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "reason")
    return JSONResponse(await run(
        bridge.cancel_goal, request.path_params["project_id"], request.path_params["goal_id"],
        body.get("reason", ""),
    ))


# Phase runs (Stage B). Starting, pausing, resuming and cancelling go through the session token like
# any change; accepting criteria no command can judge also needs the typed phrase. Nothing here can
# raise a budget, choose a command, or override the host-test safety refusal (that is a CLI-only
# operator flag), and no route starts the next phase.
@endpoint
async def phase_run_get(request: Request):
    bridge = bridge_of(request)
    return JSONResponse(await run(
        bridge.get_phase_run, request.path_params["project_id"], request.path_params["run_id"]
    ))


@endpoint
async def phase_run_pause(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "reason")
    return JSONResponse(await run(
        bridge.pause_phase_run, request.path_params["project_id"], request.path_params["run_id"],
        body.get("reason", ""),
    ))


@endpoint
async def phase_run_resume(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "note", "acknowledge")
    return JSONResponse(await run(
        bridge.resume_phase_run, request.path_params["project_id"], request.path_params["run_id"],
        body.get("note", ""), body.get("acknowledge"),
    ))


@endpoint
async def phase_run_cancel(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "reason")
    return JSONResponse(await run(
        bridge.cancel_phase_run, request.path_params["project_id"], request.path_params["run_id"],
        body.get("reason", ""),
    ))


@endpoint
async def phase_run_accept(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "confirm", "evidence")
    return JSONResponse(await run(
        bridge.accept_phase_web, request.path_params["project_id"], request.path_params["run_id"],
        body.get("confirm", ""), body.get("evidence", ""),
    ))


@endpoint
async def phase_run_accept_preview(request: Request):
    bridge = bridge_of(request)
    return JSONResponse(await run(
        bridge.accept_phase_description, request.path_params["project_id"],
        request.path_params["run_id"],
    ))


@endpoint
async def phase_runs_recover(request: Request):
    bridge = bridge_of(request)
    return JSONResponse(await run(bridge.recover_phase_runs, request.path_params["project_id"]))


# Goal runs (Stage C): the whole approved goal, phase by phase. Same rules as the phase routes: every
# change goes through the session token, accepting what no command can judge needs the typed phrase, and
# only the dedicated time grant can extend a timed-out run after separate confirmation.
# Nothing here can choose a command, approve a plan or override the host-test safety
# refusal (a CLI-only operator flag). A revised plan is drafted here but approved only by a person at
# the plan's own approval step.
@endpoint
async def goal_run_start(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "pm_provider", "allow_chatgpt", "confirm_each_phase", "security_review")
    if body.get("pm_provider") not in (None, "codex", "claude", "gemini", "copilot"):
        raise BridgeError("pm_provider must be codex, claude, gemini or copilot")
    allow_chatgpt = body.get("allow_chatgpt", False)
    if not isinstance(allow_chatgpt, bool):
        raise BridgeError("allow_chatgpt must be a boolean")
    confirm_each = body.get("confirm_each_phase", False)
    if not isinstance(confirm_each, bool):
        raise BridgeError("confirm_each_phase must be a boolean")
    security = body.get("security_review", False)
    if not isinstance(security, bool):
        raise BridgeError("security_review must be a boolean")
    return JSONResponse(await run(
        bridge.start_goal_run, request.path_params["project_id"], request.path_params["goal_id"],
        adapter="real", pm_provider=body.get("pm_provider"), allow_chatgpt=allow_chatgpt,
        confirm_each_phase=confirm_each, security_review=security,
    ))


@endpoint
async def goal_run_get(request: Request):
    bridge = bridge_of(request)
    return JSONResponse(await run(
        bridge.get_goal_run, request.path_params["project_id"], request.path_params["run_id"]
    ))


@endpoint
async def goal_run_pause(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "reason", "interrupt")
    return JSONResponse(await run(
        bridge.pause_goal_run, request.path_params["project_id"], request.path_params["run_id"],
        body.get("reason", ""), interrupt=body.get("interrupt") is True,
    ))


@endpoint
async def goal_run_extend_time(request: Request):
    body = _only(await _body(request), "stopped_at", "confirm")
    return JSONResponse(await run(
        bridge_of(request).extend_goal_time_web, request.path_params["project_id"], request.path_params["run_id"],
        body.get("stopped_at"), body.get("confirm", "")))


@endpoint
async def goal_run_resume(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "note", "acknowledge")
    return JSONResponse(await run(
        bridge.resume_goal_run, request.path_params["project_id"], request.path_params["run_id"],
        body.get("note", ""), body.get("acknowledge"),
    ))


@endpoint
async def goal_run_automate(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "tool", "model", "effort", "scope", "roles")
    return JSONResponse(await run(
        bridge.automate_goal_run, request.path_params["project_id"], request.path_params["run_id"],
        body.get("tool"), body.get("model"), body.get("effort"), body.get("scope", "all"), body.get("roles"),
    ))


@endpoint
async def goal_run_tools(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "roles", "pm", "start", "redo_now")
    return JSONResponse(await run(
        bridge.switch_goal_run_tools, request.path_params["project_id"], request.path_params["run_id"],
        body.get("roles"), body.get("pm"), body.get("start") is True, body.get("redo_now") is True,
    ))


@endpoint
async def goal_run_cancel(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "reason")
    return JSONResponse(await run(
        bridge.cancel_goal_run, request.path_params["project_id"], request.path_params["run_id"],
        body.get("reason", ""),
    ))


@endpoint
async def goal_run_accept(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "confirm")
    project_id, run_id = request.path_params["project_id"], request.path_params["run_id"]
    try:
        return JSONResponse(await run(bridge.accept_goal_web, project_id, run_id, body.get("confirm", "")))
    except StaleVerification as stale:
        return JSONResponse(await run(bridge.verify_again_instead_of_accepting, project_id, run_id, stale))


@endpoint
async def goal_run_accept_preview(request: Request):
    bridge = bridge_of(request)
    project_id, run_id = request.path_params["project_id"], request.path_params["run_id"]
    try:
        return JSONResponse(await run(bridge.accept_goal_description, project_id, run_id))
    except StaleVerification as stale:
        # The person is about to accept: check the current files first, instead of sending them to find "resume".
        return JSONResponse(await run(bridge.verify_again_instead_of_accepting, project_id, run_id, stale))


@endpoint
async def goal_run_revise(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "change_request", "provider")
    if body.get("provider") not in (None, "codex", "claude", "gemini", "copilot"):
        raise BridgeError("provider must be codex, claude, gemini or copilot")
    return JSONResponse(await run(
        bridge.draft_goal_revision, request.path_params["project_id"], request.path_params["run_id"],
        body.get("change_request"), provider=body.get("provider"),
    ))


@endpoint
async def goal_run_solve(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "answers", "note")
    return JSONResponse(await run(
        bridge.solve_goal_issues, request.path_params["project_id"], request.path_params["run_id"],
        body.get("answers"), body.get("note") or "",
    ))


@endpoint
async def goal_run_accept_issue(request: Request):
    """The person accepts one listed item as it is (or takes that back). Console only: no AI tool can."""
    bridge = bridge_of(request)
    body = _only(await _body(request), "id", "withdraw")
    return JSONResponse(await run(
        bridge.accept_goal_issue, request.path_params["project_id"], request.path_params["run_id"],
        str(body.get("id") or ""), body.get("withdraw") is True))


@endpoint
async def goal_run_own_issue(request: Request):
    """A card the person writes (or takes back). Console only: no AI tool can."""
    bridge = bridge_of(request)
    body = _only(await _body(request), "text", "urgency", "remove")
    where = (request.path_params["project_id"], request.path_params["run_id"])
    if body.get("remove"):
        return JSONResponse(await run(bridge.remove_goal_issue, *where, str(body["remove"])))
    return JSONResponse(await run(bridge.add_goal_issue, *where, body.get("text"), body.get("urgency", 3)))


@endpoint
async def goal_run_defer(request: Request):
    bridge = bridge_of(request)
    _only(await _body(request))
    return JSONResponse(await run(
        bridge.defer_goal_issues, request.path_params["project_id"], request.path_params["run_id"]))


@endpoint
async def goal_run_skip_test(request: Request):
    """The person skips a failing host test as this computer's problem. Console only: no AI tool can."""
    bridge = bridge_of(request)
    _only(await _body(request))
    return JSONResponse(await run(
        bridge.skip_host_test, request.path_params["project_id"], request.path_params["run_id"]))


@endpoint
async def goal_run_security(request: Request):
    """The final security review: turn it on or off, have the chosen problems fixed, or finish. Console only."""
    bridge = bridge_of(request)
    project_id, run_id = request.path_params["project_id"], request.path_params["run_id"]
    body = _only(await _body(request), "action", "on", "items", "scope", "key", "note", "review_seq")
    action = body.get("action")
    if action == "exception":
        from ..core.security_exceptions import change

        return JSONResponse(await run(change, bridge, project_id, run_id, scope=body.get("scope"),
                                      key=body.get("key"), note=body.get("note", ""),
                                      review_seq=body.get("review_seq")))
    if action == "switch":
        return JSONResponse(await run(bridge.set_goal_security_review, project_id, run_id, body.get("on")))
    if action == "fix":
        return JSONResponse(await run(bridge.fix_security_items, project_id, run_id, body.get("items")))
    if action == "finish":
        return JSONResponse(await run(bridge.finish_security_review, project_id, run_id))
    if action == "late":
        return JSONResponse(await run(bridge.start_late_security_review, project_id, run_id))
    raise BridgeError("action must be switch, fix, finish or late")


@endpoint
async def goal_planning_usage(request: Request):
    return JSONResponse(await run(
        bridge_of(request).goal_planning_usage, request.path_params["project_id"], request.path_params["goal_id"]))


@endpoint
async def goal_run_usage(request: Request):
    return JSONResponse(await run(
        bridge_of(request).goal_run_usage, request.path_params["project_id"], request.path_params["run_id"]))


@endpoint
async def goal_run_plain(request: Request):
    """Have the stopped stage said again in plain words. On request this starts one
    read-only call of the person's AI tool and answers at once."""
    bridge = bridge_of(request)
    body = await _body(request)
    return JSONResponse(await run(
        bridge.request_plain, request.path_params["project_id"], request.path_params["run_id"],
        bool(body.get("retry")), automatic=body.get("automatic") is True))


@endpoint
async def goal_run_translate(request: Request):
    """Rewrite cards on request, or translate foreign cards when explicitly enabled."""
    body = await _body(request)
    return JSONResponse(await run(
        bridge_of(request).request_translation, request.path_params["project_id"], request.path_params["run_id"],
        automatic=body.get("automatic") is True))


@endpoint
async def deferred_list(request: Request):
    return JSONResponse(await run(bridge_of(request).deferred_issues))


@endpoint
async def deferred_solve(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "answers")
    return JSONResponse(await run(
        bridge.solve_deferred_issues, request.path_params["project_id"], body.get("answers")))


@endpoint
async def deferred_dismiss(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "ids")
    return JSONResponse(await run(
        bridge.dismiss_deferred_issues, request.path_params["project_id"], body.get("ids")))


@endpoint
async def runtime_options(request: Request):
    from .runtime import manage

    body = await _body(request)
    try:
        bridge = bridge_of(request)
        if body.get("action") == "session_hook":
            from ..adapters.agents.session_hook import settings

            project = body["project"]
            access = await run(bridge.get_project_access, project)
            return JSONResponse(await run(settings, bridge.home, project, access, body))
        result = await manage(bridge.home, body)
        if body.get("action") == "logout" or (body.get("action") == "poll" and result.get("account")):
            request.app.state.copilot_plan = CopilotPlan(bridge.home)
        return JSONResponse(result, headers={"Cache-Control": "no-store"})
    except BridgeError:
        raise
    except Exception:
        raise BridgeError("Check the model settings, account access and network connection") from None


@endpoint
async def chat_options_view(request: Request):
    from ..adapters.vscode_copilot import sync_models
    from ..core.chat import CHAT_TOOLS

    bridge = bridge_of(request)
    await sync_models(bridge.home)
    options = await run(bridge.chat_options, request.path_params["project_id"])
    if (request.query_params.get("prepare") == "1" and options["writable"]
            and any(options["tools"].get(tool) for tool in CHAT_TOOLS)):
        await run(bridge.chat_workers.prepare, bridge.home)
    return JSONResponse(options)


@endpoint
async def chats_list(request: Request):
    return JSONResponse(await run(bridge_of(request).list_chats, request.path_params["project_id"]))


@endpoint
async def chats_create(request: Request):
    body = _only(await _body(request), "tool", "model", "effort", "goal_id")
    return JSONResponse(await run(
        bridge_of(request).create_chat, request.path_params["project_id"], body.get("tool"), body.get("model"),
        body.get("effort"), body.get("goal_id")))


@endpoint
async def chat_get(request: Request):
    after = request.query_params.get("after", "0")
    if not after.isdigit():
        raise BridgeError("after must be a number")
    from ..core.chat_work import linked

    bridge = bridge_of(request)
    project = request.path_params["project_id"]
    key = request.path_params["chat_id"]
    watching = request.query_params.get("watch") == "1"
    event = bridge.chat_workers.watch(key) if watching else None

    def read(can_wait):
        # Read events and linked work on one connection, never across the wait.
        with bridge.store.reading():
            chat = bridge.get_chat(project, key, int(after))
            if can_wait and chat["running"] and not chat["events"]:
                return None
            chat["work"] = linked(bridge, project, chat)
            return chat

    chat = await run(read, event is not None)
    if chat is None:
        await run(event.wait, 2)
        chat = await run(read, False)
    if watching:
        chat["watching"] = bool(event)
    return JSONResponse(chat)


@endpoint
async def chat_work(request: Request):
    from ..core.chat_work import dispatch

    body = _only(await _body(request), "text", "mode", "after", "confirm_new", "local_tools", "work_id", "use_roles", "proposal", "required_skill")
    return JSONResponse(await run(dispatch, bridge_of(request), request.path_params["project_id"],
                                  request.path_params["chat_id"], body))


@endpoint
async def chat_review(request: Request):
    from ..core.chat_review import handle

    body = _only(await _body(request), "action", "links", "path", "turn", "id", "frame")
    return JSONResponse(await run(handle, bridge_of(request), request.path_params["project_id"],
                                  request.path_params["chat_id"], body))


@endpoint
async def chat_file(request: Request):
    from .screenshots import reveal

    body = _only(await _body(request), "action", "path", "turn")
    args = (request.path_params["project_id"], request.path_params["chat_id"], body.get("turn"), body.get("path"))
    target = await run(bridge_of(request).chat_file_target, *args)
    if body.get("action") == "reveal":
        await run(reveal, target)
        return JSONResponse({"shown": True})
    if body.get("action") != "download":
        raise BridgeError("Choose how to open this file.")
    # A native browser download cannot send our custom header. Exchange it for
    # one short-lived, single-file POST ticket. Neither secret goes in a URL.
    try:
        info = await run(target.stat)
    except OSError:
        raise BridgeError("This file is unavailable. Check the project folder and the file name.") from None
    tickets = request.app.state.chat_downloads
    now = time.monotonic()
    while tickets and (next(iter(tickets.values()))[0] <= now or len(tickets) >= 128):
        tickets.popitem(last=False)
    ticket = secrets.token_urlsafe(32)
    tickets[ticket] = (now + 60, args, info)
    return JSONResponse({"ticket": ticket}, headers={"Cache-Control": "no-store"})


async def chat_download(request: Request):
    """Consume a browser form ticket and stream the same regular file we checked."""
    data = bytearray()
    async for part in request.stream():
        if len(data) + len(part) > 128:
            return Response(status_code=403)
        data.extend(part)
    if not data.startswith(b"ticket="):
        return Response(status_code=403)
    entry = request.app.state.chat_downloads.pop(data[7:].decode("ascii", "replace"), None)
    if not entry or entry[0] <= time.monotonic():
        return Response(status_code=403)
    _, args, expected = entry

    def open_target():
        target = bridge_of(request).chat_file_target(*args)
        handle = target.open("rb")
        try:
            actual = os.fstat(handle.fileno())
            if (not os.path.samestat(actual, expected) or actual.st_nlink != 1
                    or actual.st_size != expected.st_size or actual.st_mtime_ns != expected.st_mtime_ns):
                raise OSError
        except OSError:
            handle.close()
            raise
        return target.name, handle

    try:
        name, handle = await run(open_target)
    except (BridgeError, OSError):
        return Response(status_code=409)

    async def chunks():
        with handle:
            remaining = expected.st_size
            while remaining and (chunk := await run(handle.read, min(remaining, 1024 * 1024))):
                remaining -= len(chunk)
                yield chunk

    return StreamingResponse(chunks(), media_type="application/octet-stream", headers={
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(name, safe=""),
        "Content-Length": str(expected.st_size), "Cache-Control": "no-store"})


@endpoint
async def chat_rename(request: Request):
    body = _only(await _body(request), "title")
    return JSONResponse(await run(
        bridge_of(request).rename_chat, request.path_params["project_id"], request.path_params["chat_id"],
        body.get("title")))


@endpoint
async def chat_settings_update(request: Request):
    body = _only(await _body(request), "tool", "model", "effort", "goal_id")
    return JSONResponse(await run(
        bridge_of(request).update_chat, request.path_params["project_id"], request.path_params["chat_id"],
        body.get("tool"), body.get("model"), body.get("effort"), body.get("goal_id")))


@endpoint
async def chat_send(request: Request):
    body = _only(await _body(request), "text", "attachments", "network", "continue_turn", "edit", "confirm_chat", "smart",
                 "resume_from", "read_only")
    if "network" in body and type(body["network"]) is not bool:
        raise BridgeError("Check this chat’s network permission and try again.")
    attached = body.get("attachments")
    return JSONResponse(await run(
        bridge_of(request).send_chat_message, request.path_params["project_id"], request.path_params["chat_id"],
        body.get("text"), True, attached if isinstance(attached, list) else None,
        network=body.get("network"), continue_turn=body.get("continue_turn"), edit=body.get("edit"),
        resume_from=body.get("resume_from"), read_only=body.get("read_only", False),
        confirm_chat=body.get("confirm_chat"), smart=body.get("smart", False),
        receipt=request.query_params.get("receipt") == "1"))


@endpoint
async def chat_attach(request: Request):
    """A file the person picked, dropped or pasted, kept until a message sends it."""
    from ..core.chat import ATTACH_MAX_FILE

    if int(request.headers.get("content-length", "0")) > ATTACH_MAX_FILE:
        raise BridgeError(f"A file can be at most {ATTACH_MAX_FILE // 1024 // 1024} MB")
    bridge = bridge_of(request)
    project_id = request.path_params["project_id"]
    handle = tempfile.NamedTemporaryFile(prefix="ccc-attach-", delete=False)
    try:
        # closed before it is used or removed: Windows lets neither happen to a file that is still open
        with handle:
            size = 0
            async for chunk in request.stream():
                size += len(chunk)
                if size > ATTACH_MAX_FILE:
                    raise BridgeError(f"A file can be at most {ATTACH_MAX_FILE // 1024 // 1024} MB")
                handle.write(chunk)
        return JSONResponse(await run(bridge.add_chat_attachment, project_id, request.query_params.get("name"), handle.name))
    finally:
        Path(handle.name).unlink(missing_ok=True)


@endpoint
async def chat_unattach(request: Request):
    _only(await _body(request))
    return JSONResponse(await run(
        bridge_of(request).drop_chat_attachment, request.path_params["project_id"], request.path_params["attachment_id"]))


@endpoint
async def chat_stop(request: Request):
    _only(await _body(request))
    return JSONResponse(await run(
        bridge_of(request).stop_chat, request.path_params["project_id"], request.path_params["chat_id"]))


@endpoint
async def chat_delete(request: Request):
    _only(await _body(request))
    return JSONResponse(await run(
        bridge_of(request).delete_chat, request.path_params["project_id"], request.path_params["chat_id"]))


@endpoint
async def goal_runs_recover(request: Request):
    bridge = bridge_of(request)
    body = _only(await _body(request), "run_id")
    if "run_id" in body:
        return JSONResponse(await run(bridge.wake_idle_goal, request.path_params["project_id"], body["run_id"]))
    return JSONResponse(await run(bridge.recover_goal_runs, request.path_params["project_id"]))


ROUTES = [
    Route("/api/session", session_info),
    Route("/api/version", version_status, methods=["GET"]),
    Route("/api/version/update", version_update, methods=["POST"]),
    Route("/api/copilot-quota", copilot_quota, methods=["GET"]),
    Route("/api/agent-usage", agent_usage, methods=["GET"]),
    Route("/api/connect/status", connect_status, methods=["GET"]),
    Route("/api/connect/providers", connect_providers, methods=["GET"]),
    Route("/api/provider-models", provider_model_catalog, methods=["GET"]),
    Route("/api/runtimes/discover", discover_installed_runtimes, methods=["GET"]),
    Route("/api/projects/{project_id}/screenshot", take_console_screenshot, methods=["POST"]),
    Route("/api/projects/{project_id}/screenshot/show", show_console_screenshot, methods=["POST"]),
    Route("/api/projects/{project_id}/memory", get_memory, methods=["GET"]),
    Route("/api/projects/{project_id}/memory", save_memory, methods=["POST"]),
    Route("/api/projects/{project_id}/memory/document", memory_document, methods=["GET"]),
    Route("/api/projects/{project_id}/mcp", list_mcp, methods=["GET"]),
    Route("/api/mcp/search", search_mcp_catalog, methods=["GET"]),
    Route("/api/ui-language", set_console_language, methods=["POST"]),
    Route("/api/mcp/checking", mcp_checking, methods=["GET"]),
    Route("/api/mcp/checking/stop", mcp_stop_checking, methods=["POST"]),
    Route("/api/projects/{project_id}/mcp/catalog/probe", probe_catalog_mcp, methods=["POST"]),
    Route("/api/projects/{project_id}/mcp/catalog/install", install_catalog_mcp, methods=["POST"]),
    Route("/api/projects/{project_id}/mcp/probe", probe_mcp, methods=["POST"]),
    Route("/api/projects/{project_id}/mcp/install", install_mcp, methods=["POST"]),
    Route("/api/projects/{project_id}/mcp/probe-by-name", probe_mcp_by_name, methods=["POST"]),
    Route("/api/projects/{project_id}/mcp/install-by-name", install_mcp_by_name, methods=["POST"]),
    Route("/api/projects/{project_id}/mcp/{name}/remove", remove_mcp, methods=["POST"]),
    Route("/api/projects/{project_id}/mcp/{name}/tools", installed_mcp_tools, methods=["GET"]),
    Route(
        "/api/projects/{project_id}/mcp/{name}/tools/{tool}/call",
        call_mcp_tool,
        methods=["POST"],
    ),
    Route("/api/skills", list_skills, methods=["GET"]),
    Route("/api/skills/discover", discover_skills, methods=["GET"]),
    Route("/api/harness", harness_contents, methods=["GET"]),
    Route("/api/harness/export", harness_export, methods=["POST"]),
    Route("/api/harness/inspect", harness_inspect, methods=["POST"]),
    Route("/api/harness/import", harness_import, methods=["POST"]),
    Route("/api/harness/apply-team", harness_apply_team, methods=["POST"]),
    Route("/api/skills/access/{name}", skill_chatgpt_access, methods=["POST"]),
    Route("/api/skills/search", skill_search, methods=["GET"]),
    Route("/api/skills/builtin", builtin_skills, methods=["GET"]),
    Route("/api/skills/builtin/{skill_id}/install", builtin_skill_install, methods=["POST"]),
    Route("/api/skills/builtin/{skill_id}/remove", builtin_skill_remove, methods=["POST"]),
    Route("/api/skills/install-discovered", install_discovered_skill, methods=["POST"]),
    Route("/api/skills/share", share_discovered_skill, methods=["POST"]),
    Route("/api/skills/copy", copy_discovered_skill, methods=["POST"]),
    Route("/api/skills/{skill_id}/remove", remove_global_skill, methods=["POST"]),
    Route("/api/mcp/calls", mcp_calls, methods=["GET"]),
    Route("/api/connect/providers/{provider}/version", provider_version, methods=["GET", "POST"]),
    Route("/api/connect/providers/{provider}/install", provider_install, methods=["POST"]),
    Route("/api/connect/providers/{provider}/uninstall", provider_uninstall, methods=["POST"]),
    Route("/api/connect/providers/{provider}/login", provider_login_start, methods=["POST"]),
    Route("/api/connect/providers/{provider}/login", provider_login_status_view, methods=["GET"]),
    Route("/api/connect/providers/{provider}/login/input", provider_login_input, methods=["POST"]),
    Route("/api/connect/providers/{provider}/login/cancel", provider_login_cancel, methods=["POST"]),
    Route("/api/connect/logs", connect_logs, methods=["GET"]),
    Route("/api/connect/start", connect_start, methods=["POST"]),
    Route("/api/connect/save", connect_save, methods=["POST"]),
    Route("/api/connect/stop", connect_stop, methods=["POST"]),
    Route("/api/connect/forget", connect_forget, methods=["POST"]),
    Route("/api/browse", browse),
    Route("/api/projects", list_projects, methods=["GET"]),
    Route("/api/project-grouping", project_groups, methods=["GET", "POST"]),
    Route("/api/projects/{project_id}/security-score", project_security_score, methods=["GET"]),
    Route("/api/agent-runtime", runtime_options, methods=["POST"]),
    Route("/api/project-activity", project_activity, methods=["GET"]),
    Route("/api/projects/add", add_project, methods=["POST"]),
    Route("/api/projects/create", create_project, methods=["POST"]),
    Route("/api/projects/import", import_project, methods=["POST"]),
    Route("/api/projects/{project_id}/export", export_project, methods=["GET"]),
    Route("/api/projects/{project_id}/authorize", authorize_project, methods=["POST"]),
    Route("/api/projects/{project_id}/authorize-preview", authorize_preview, methods=["GET"]),
    Route("/api/projects/{project_id}/revoke", revoke_project, methods=["POST"]),
    Route("/api/projects/{project_id}/delete", delete_project, methods=["POST"]),
    Route("/api/projects/{project_id}/delete-preview", deregister_preview, methods=["GET"]),
    Route("/api/projects/{project_id}/remove", remove_project, methods=["POST"]),
    Route("/api/projects/{project_id}/remove-preview", remove_preview, methods=["GET"]),
    Route("/api/projects/{project_id}/storage", project_files, methods=["GET", "POST"]),
    Route("/api/projects/{project_id}/clear-history", clear_history, methods=["POST"]),
    Route(
        "/api/projects/{project_id}/clear-history-preview",
        clear_history_preview,
        methods=["GET"],
    ),
    Route("/api/projects/{project_id}/settings", get_settings, methods=["GET"]),
    Route("/api/projects/{project_id}/config/profile", set_profile, methods=["POST"]),
    Route("/api/projects/{project_id}/config/language", set_language, methods=["POST"]),
    Route("/api/projects/{project_id}/config/test-command", set_test_command, methods=["POST"]),
    Route("/api/projects/{project_id}/config/runtime", set_runtime, methods=["POST"]),
    Route("/api/projects/{project_id}/config/runtime/check", check_runtime, methods=["POST"]),
    Route("/api/projects/{project_id}/tasks", list_tasks, methods=["GET"]),
    Route("/api/projects/{project_id}/tasks/{task_id}", task_status, methods=["GET"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/result", task_result, methods=["GET"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/handoff", task_handoff, methods=["GET"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/liveness", task_liveness, methods=["GET"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/rename", task_rename, methods=["POST"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/credentials/find", task_find_credentials, methods=["POST"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/credentials/allow", task_allow_credentials, methods=["POST"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/tool", task_change_tool, methods=["POST"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/take-over", task_take_over, methods=["POST"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/continuation", task_continuation, methods=["GET"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/timeline", task_timeline, methods=["GET"]),
    Route("/api/projects/{project_id}/experience/{run_id}/images/{name}", experience_image, methods=["GET", "POST"]),
    Route("/api/projects/{project_id}/experience/{run_id}/action/{action}", experience_action, methods=["POST"]),
    Route("/api/projects/{project_id}/experience/{kind}/{work_id}/retry", experience_retry, methods=["POST"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/artifacts", task_artifacts, methods=["GET"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/changes", task_changes, methods=["GET"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/pause", task_pause, methods=["POST"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/resume", task_resume, methods=["POST"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/resume-dispatch", task_resume_dispatch,
          methods=["POST"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/run-tests", task_run_tests, methods=["POST"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/close", task_close, methods=["POST"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/stop", task_stop, methods=["POST"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/messages", task_message, methods=["POST"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/restart", task_restart, methods=["POST"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/delete", task_delete, methods=["POST"]),
    Route(
        "/api/projects/{project_id}/tasks/{task_id}/gate-decision", task_gate_decision,
        methods=["POST"],
    ),
    Route("/api/projects/{project_id}/config/team", save_team_settings, methods=["POST"]),
    Route("/api/projects/{project_id}/config/role", set_role, methods=["POST"]),
    Route("/api/projects/{project_id}/config/workflow", set_workflow, methods=["POST"]),
    Route("/api/projects/{project_id}/config/review-gate", set_review_gate, methods=["POST"]),
    Route("/api/projects/{project_id}/roles/pending", pending_roles, methods=["GET"]),
    Route("/api/projects/{project_id}/roles", create_role, methods=["POST"]),
    Route("/api/projects/{project_id}/roles/{role_ref}", get_role, methods=["GET"]),
    Route("/api/projects/{project_id}/roles/{role_ref}/update", update_role, methods=["POST"]),
    Route("/api/projects/{project_id}/roles/{role_ref}/status", set_role_status, methods=["POST"]),
    Route("/api/projects/{project_id}/workflows", save_workflow, methods=["POST"]),
    Route("/api/projects/{project_id}/workflows/{workflow_id}/delete", delete_workflow, methods=["POST"]),
    Route(
        "/api/projects/{project_id}/roles/{role_ref}/confirm-import", confirm_role_import,
        methods=["POST"],
    ),
    Route("/api/projects/{project_id}/work", work_get, methods=["GET"]),
    Route("/api/projects/{project_id}/work/provider", work_provider, methods=["POST"]),
    Route("/api/projects/{project_id}/work/tasks", work_task, methods=["POST"]),
    Route("/api/projects/{project_id}/work/goals", work_start, methods=["POST"]),
    Route("/api/projects/{project_id}/goals/{goal_id}/rename", goal_rename, methods=["POST"]),
    Route("/api/projects/{project_id}/goals/{goal_id}/delete", goal_delete, methods=["POST"]),
    Route("/api/projects/{project_id}/goals/{goal_id}", goal_get, methods=["GET"]),
    Route("/api/projects/{project_id}/reading-settings", save_reading_settings, methods=["POST"]),
    Route("/api/projects/{project_id}/goals/{goal_id}/model-check", goal_model_check, methods=["POST"]),
    Route("/api/projects/{project_id}/goals/{goal_id}/use-reading", goal_use_reading, methods=["POST"]),
    Route("/api/projects/{project_id}/goals/{goal_id}/role-settings", goal_save_role_settings,
          methods=["POST"]),
    Route("/api/projects/{project_id}/git-baseline", goal_git_baseline, methods=["POST"]),
    Route("/api/projects/{project_id}/goals/{goal_id}/plan", goal_plan, methods=["POST"]),
    Route("/api/projects/{project_id}/goals/{goal_id}/plan/cancel", goal_plan_cancel,
          methods=["POST"]),
    Route("/api/projects/{project_id}/goals/{goal_id}/import", goal_import, methods=["POST"]),
    Route("/api/projects/{project_id}/goals/{goal_id}/approve", goal_approve, methods=["POST"]),
    Route("/api/projects/{project_id}/goals/{goal_id}/cancel", goal_cancel, methods=["POST"]),
    Route("/api/projects/{project_id}/goals/{goal_id}/restart", goal_restart, methods=["POST"]),
    Route("/api/projects/{project_id}/goals/{goal_id}/phases/{phase_id}/team", goal_phase_team, methods=["POST"]),
    Route("/api/projects/{project_id}/goals/{goal_id}/run", goal_run_start, methods=["POST"]),
    Route("/api/projects/{project_id}/goal-runs/recover", goal_runs_recover, methods=["POST"]),
    Route("/api/projects/{project_id}/goal-runs/{run_id}", goal_run_get, methods=["GET"]),
    Route("/api/projects/{project_id}/goal-runs/{run_id}/pause", goal_run_pause, methods=["POST"]),
    Route("/api/projects/{project_id}/goal-runs/{run_id}/extend-time", goal_run_extend_time, methods=["POST"]),
    Route("/api/projects/{project_id}/goal-runs/{run_id}/resume", goal_run_resume, methods=["POST"]),
    Route("/api/projects/{project_id}/goal-runs/{run_id}/automate", goal_run_automate, methods=["POST"]),
    Route("/api/projects/{project_id}/goal-runs/{run_id}/tools", goal_run_tools, methods=["POST"]),
    Route("/api/projects/{project_id}/goal-runs/{run_id}/cancel", goal_run_cancel, methods=["POST"]),
    Route("/api/projects/{project_id}/goal-runs/{run_id}/accept", goal_run_accept, methods=["POST"]),
    Route("/api/projects/{project_id}/goal-runs/{run_id}/accept-preview", goal_run_accept_preview,
          methods=["GET"]),
    Route("/api/projects/{project_id}/goal-runs/{run_id}/revise", goal_run_revise, methods=["POST"]),
    Route("/api/projects/{project_id}/goals/{goal_id}/usage", goal_planning_usage, methods=["GET"]),
    Route("/api/projects/{project_id}/goal-runs/{run_id}/usage", goal_run_usage, methods=["GET"]),
    Route("/api/projects/{project_id}/goal-runs/{run_id}/solve", goal_run_solve, methods=["POST"]),
    Route("/api/projects/{project_id}/goal-runs/{run_id}/defer", goal_run_defer, methods=["POST"]),
    Route("/api/projects/{project_id}/goal-runs/{run_id}/accept-issue", goal_run_accept_issue, methods=["POST"]),
    Route("/api/projects/{project_id}/goal-runs/{run_id}/own-issue", goal_run_own_issue, methods=["POST"]),
    Route("/api/projects/{project_id}/goal-runs/{run_id}/plain", goal_run_plain, methods=["POST"]),
    Route("/api/projects/{project_id}/goal-runs/{run_id}/translate", goal_run_translate, methods=["POST"]),
    Route("/api/projects/{project_id}/goal-runs/{run_id}/skip-test", goal_run_skip_test, methods=["POST"]),
    Route("/api/projects/{project_id}/goal-runs/{run_id}/security", goal_run_security, methods=["POST"]),
    Route("/api/deferred-issues", deferred_list, methods=["GET"]),
    Route("/api/projects/{project_id}/chat-options", chat_options_view, methods=["GET"]),
    Route("/api/projects/{project_id}/chats", chats_list, methods=["GET"]),
    Route("/api/projects/{project_id}/chats", chats_create, methods=["POST"]),
    Route("/api/projects/{project_id}/chats/{chat_id}", chat_get, methods=["GET"]),
    Route("/api/projects/{project_id}/chats/{chat_id}", chat_settings_update, methods=["POST"]),
    Route("/api/projects/{project_id}/chats/{chat_id}/reviews", chat_review, methods=["POST"]),
    Route("/api/projects/{project_id}/chats/{chat_id}/file", chat_file, methods=["POST"]),
    Route("/chat-download", chat_download, methods=["POST"]),
    Route("/api/projects/{project_id}/chats/{chat_id}/rename", chat_rename, methods=["POST"]),
    Route("/api/projects/{project_id}/chats/{chat_id}/work", chat_work, methods=["POST"]),
    Route("/api/projects/{project_id}/chats/{chat_id}/messages", chat_send, methods=["POST"]),
    Route("/api/projects/{project_id}/chats/{chat_id}/stop", chat_stop, methods=["POST"]),
    Route("/api/projects/{project_id}/chat-attachments", chat_attach, methods=["POST"]),
    Route("/api/projects/{project_id}/chat-attachments/{attachment_id}/drop", chat_unattach, methods=["POST"]),
    Route("/api/projects/{project_id}/chats/{chat_id}/delete", chat_delete, methods=["POST"]),
    Route("/api/projects/{project_id}/deferred-issues/solve", deferred_solve, methods=["POST"]),
    Route("/api/projects/{project_id}/deferred-issues/dismiss", deferred_dismiss, methods=["POST"]),
    Route("/api/projects/{project_id}/phase-runs/recover", phase_runs_recover, methods=["POST"]),
    Route("/api/projects/{project_id}/phase-runs/{run_id}", phase_run_get, methods=["GET"]),
    Route("/api/projects/{project_id}/phase-runs/{run_id}/pause", phase_run_pause, methods=["POST"]),
    Route("/api/projects/{project_id}/phase-runs/{run_id}/resume", phase_run_resume,
          methods=["POST"]),
    Route("/api/projects/{project_id}/phase-runs/{run_id}/cancel", phase_run_cancel,
          methods=["POST"]),
    Route("/api/projects/{project_id}/phase-runs/{run_id}/accept", phase_run_accept,
          methods=["POST"]),
    Route("/api/projects/{project_id}/phase-runs/{run_id}/accept-preview", phase_run_accept_preview,
          methods=["GET"]),
    Route("/api/projects/{project_id}/tasks/{task_id}/contract", task_contract, methods=["GET"]),
    Route(
        "/api/projects/{project_id}/tasks/{task_id}/contract/accept", accept_task_contract,
        methods=["POST"],
    ),
    Route("/shot/{shot_id}", snapshot_page, methods=["GET"]),
    Mount("/", app=StaticFiles(directory=STATIC_DIR, html=True), name="static"),
]


async def _token_guard(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        token = request.headers.get("x-ccc-ui-token", "")
        if not hmac.compare_digest(token, request.app.state.ui_token):
            return JSONResponse(
                {"error": "Missing or invalid local UI session token"}, status_code=401
            )
    response = await call_next(request)
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    # This console's own frontend (app.js/app.css/i18n.js) changes between ccc-mcp
    # versions; force revalidation on every load instead of letting the browser's
    # heuristic cache (no explicit Cache-Control, so freshness is guessed from
    # Last-Modified) serve a stale UI after an upgrade. Harmless locally — every
    # request is sub-millisecond loopback, not a real network round trip.
    response.headers.setdefault("Cache-Control", "no-cache")
    return response


GOAL_WATCHDOG_SECONDS = 4


def _goal_watchdog(bridge, stop):
    """While the console runs: start again, once, an AI step whose process is gone without having changed
    anything (or close it as interrupted so the person is asked), and wake any live goal run whose
    supervisor died and that has been quiet for a while. It never answers anything a person must. A
    console that is not running does nothing, which is why `goal run-recover` exists."""
    from ..core.repository_recovery import recover_waiting
    from ..core.review_revision import retry_waiting

    try:
        recover_waiting(bridge)
        retry_waiting(bridge)
        for row in bridge.store.all(
                "SELECT id FROM goal_runs WHERE status='WAITING_USER' AND reason='TIME_BUDGET' AND detail='{}'"):
            if bridge.resume_final_checks(row["id"]):
                bridge.wake_goal_run(row["id"])
    except Exception:
        pass  # Never disable normal worker recovery if a legacy record is unreadable.
    from ..core import review_handoff

    idle = set()
    while not stop.wait(GOAL_WATCHDOG_SECONDS):
        try:
            idle = review_handoff.watch(bridge, idle)
        except Exception:
            pass
        try:
            bridge.retry_dead_workers()
        except Exception:
            pass
        try:
            bridge.wake_stalled_goal_runs()
        except Exception:
            continue
        try:
            bridge.settle_late_security_reviews()
        except Exception:
            continue


def _warm_pages(bridge):
    """Read what the pages show first, once, in the background, so the first click after the console starts is
    not the one that pays for a cold database file and empty caches. Reads only; a failure is ignored, since the
    page does the same read itself when it is opened."""
    from ..adapters.skills import discover_skills

    try:
        projects = bridge.list_projects()
        bridge.project_activity()
        for project in projects:
            bridge.work_overview(project["id"])
        discover_skills(bridge.home)
    except Exception:
        pass


@asynccontextmanager
async def _console_lifetime(app):
    try:
        yield
    finally:
        from ..adapters.runtime_profiles import Profiles
        from . import github_browser

        github_browser.cancel(Profiles(app.state.bridge.home).service)
        app.state.bridge.chat_workers.close()
        if stop := getattr(app.state, "goal_watchdog_stop", None):
            stop.set()


def create_app(home=None, token=None, goal_watchdog=False):
    from ..core.chat_stream import ChatWorkers

    app = Starlette(routes=ROUTES, lifespan=_console_lifetime)
    app.state.bridge = CCCMCP(home)
    app.state.bridge.chat_workers = ChatWorkers()
    if goal_watchdog:
        import threading

        stop = threading.Event()
        threading.Thread(
            target=_goal_watchdog, args=(app.state.bridge, stop), daemon=True,
            name="goal-run-watchdog").start()
        # Once at start: a console that was closed while a goal ran picks it up again, the same way
        # `goal run-recover` would, but only waking, never recovering dead workers by itself.
        for look in (app.state.bridge.retry_dead_workers, app.state.bridge.wake_stalled_goal_runs):
            try:
                look()
            except Exception:
                pass
        app.state.goal_watchdog_stop = stop
        threading.Thread(target=_warm_pages, args=(app.state.bridge,), daemon=True, name="warm-pages").start()
    app.state.ui_token = token or secrets.token_urlsafe(32)
    app.state.snapshots = {}
    app.state.copilot_plan = CopilotPlan(app.state.bridge.home)
    app.state.chat_downloads = collections.OrderedDict()
    app.state.connection_manager = ConnectionManager()
    app.state.skill_install = InstallJob()
    app.state.harness_job = InstallJob()
    app.state.provider_login_managers = {
        "codex": ProviderLoginManager("codex"),
        "claude": ProviderLoginManager("claude"),
        "gemini": ProviderLoginManager("gemini"),
    }
    if goal_watchdog:
        threading.Thread(target=cli_updates.watch, args=(app.state.bridge, app.state.provider_login_managers, stop),
                         daemon=True, name="cli-updates").start()
    app.add_middleware(BaseHTTPMiddleware, dispatch=_token_guard)
    return app
