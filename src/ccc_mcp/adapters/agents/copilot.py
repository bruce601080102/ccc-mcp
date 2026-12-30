"""The SDK owns the agent loop. No SDK imports during normal ccc-mcp startup."""
import asyncio
import json
import math
import os
import platform
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from urllib.parse import unquote, urlsplit

from ...core.roles import READ_ONLY_ROLES
from ...infra.config import PROJECT_RECORDS
from ...infra.errors import AgentCancelled, AgentTimeout, BridgeError
from ...infra.net import certificate_env
from ...infra.security import redact, safe_path
from .. import copilot_bundle, vscode_copilot
from ..runtime_profiles import SDK, Profiles, check_host, child_env, sdk_version
from .base import REPORT_MODELS, BaseAgentAdapter, parse_report


def provider_config(model, secret):
    if model.provider == "github":
        return None
    provider = {"type": "openai" if model.provider == "compatible" else model.provider, "base_url": model.url}
    if secret:
        provider[model.auth] = secret
    if model.context:
        provider["max_context_window_tokens"] = model.context
    if model.max_input:
        provider["max_prompt_tokens"] = model.max_input
    if model.output:
        provider["max_output_tokens"] = model.output
    if model.provider in ("openai", "compatible"):
        provider["wire_api"] = "completions"
    return provider


def workspace_path(root, name):
    root = Path(root).resolve()
    path = Path(name)
    if path.is_absolute():
        try:
            path = path.relative_to(root)
        except ValueError:
            raise BridgeError("Outside workspace") from None
    if any(p.lower() in (".git", *PROJECT_RECORDS, ".ssh") or p.lower().startswith(".env")
           for p in path.parts):
        raise BridgeError("Protected workspace path")
    return safe_path(root, str(path))


def runtime_command(profiles, prefs, cli, *, download=True):
    if prefs.get("runtime"):
        return prefs["runtime"], ()
    target = cli.get_runtime_platform()
    mac = platform.mac_ver()[0] if target.startswith("darwin-") else ""
    script = bool(mac and tuple(map(int, mac.split(".")[:2])) < (13, 5))
    if script:
        from ..runtime import discover_runtimes

        # GUI apps bundle private Node binaries that reject other vendors’ native modules.
        node = next((item["executable"] for item in discover_runtimes("javascript")
                     if int(item["short_version"]) >= 22 and Path(item["executable"]).is_absolute()
                     and ".app/Contents/" not in Path(item["executable"]).resolve().as_posix()), None)
        if not node:
            raise BridgeError("This Mac needs Node.js 22 or later to run Copilot. Install Node.js and try again.")
        folder = copilot_bundle.script_root(cli)
        command = node, (str(folder / "app.js"),)
        ready = copilot_bundle.installed(folder)
    else:
        windows = target.startswith("win32-")
        name = "copilot-runtime.exe" if windows else "copilot-runtime"
        folder = cli.get_cache_dir(cli.CLI_VERSION) / "prebuilds" / target
        # Let the SDK launch its cached Windows executable with CreateProcess's
        # application name, including when the profile path exceeds MAX_PATH.
        command = (None if windows else str(folder / name)), ()
        ready = cli._runtime_bundle_is_complete(folder, name)
    if ready:
        return command
    if not download:
        raise BridgeError("Install the supported Copilot SDK version")
    # The SDK downloads before creating the child process. Run that first download
    # separately so it gets the office proxy even when the model is on the LAN.
    profile, password = profiles.default_connection()
    check_host(profile, "https://github.com")
    env = {**certificate_env(), **child_env(profile, password)}
    for key in ("HOME", "USERPROFILE", "LOCALAPPDATA", "XDG_CACHE_HOME", "COPILOT_CLI_EXTRACT_DIR",
                "COPILOT_SKIP_CLI_DOWNLOAD"):
        if key in os.environ:
            env[key] = os.environ[key]
    try:
        subprocess.run([sys.executable, "-I", str(Path(copilot_bundle.__file__).resolve()),
                        str(Path(cli.__file__).resolve().parents[1]), "node" if script else "native"], env=env, cwd=profiles.home, check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=150)
    except (OSError, subprocess.SubprocessError):
        raise BridgeError("Could not download Copilot. Check the default proxy and CA or select a local runtime.") from None
    return command


def sdk_client(profiles, prefs, connection, root, folder, *, account=False, token="", download=True):
    if sdk_version() != SDK:
        raise BridgeError("Install the supported Copilot SDK version")
    from copilot import CopilotClient, RuntimeConnection, _cli_download

    path, args = runtime_command(profiles, prefs, _cli_download, download=download)
    base = folder
    env = dict(connection, HOME=folder, USERPROFILE=folder, XDG_CONFIG_HOME=folder,
               APPDATA=folder, LOCALAPPDATA=folder, COPILOT_DISABLE_AUTOUPDATE="1")
    if account:
        base = str(profiles.home / "copilot-account")
        Path(base).mkdir(mode=0o700, exist_ok=True)
        for key in ("DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR"):
            if key in os.environ:
                env[key] = os.environ[key]
    env["COPILOT_HOME"] = base
    return CopilotClient(connection=RuntimeConnection.for_stdio(path=path, args=args), env=env,
                         working_directory=str(root), mode="copilot-cli" if account else "empty",
                         base_directory=base, use_logged_in_user=account, log_level="error",
                         **({"github_token": token} if token else {}))


def _credit_amount(data):
    """Keep the SDK's nano-AIU precision. A premium request multiplier is not a credit count."""
    status = getattr(data, "ai_credits_status", None)
    status = getattr(status, "value", status)
    value = getattr(getattr(data, "copilot_usage", data), "total_nano_aiu", None)
    if (status in (None, "complete", "partial") and type(value) in (int, float)
            and math.isfinite(value) and value >= 0):
        return value, status == "partial"
    return None, False


async def _reply_credits(session, calls):
    # One SDK session per project chat reply, possibly several calls around tools.
    amounts = [amount for amount, _ in calls if amount is not None]
    partial = len(amounts) != len(calls) or any(flag for _, flag in calls)
    if not amounts or partial:
        try:
            # Older runtimes may omit either the events or the metrics RPC.
            metrics = await session.rpc.usage.get_metrics(timeout=1)
            total, incomplete = _credit_amount(metrics)
            if total is not None and (total > 0 or getattr(metrics, "ai_credits_status", None)):
                return {"nano_aiu": total, "partial": incomplete}
        except Exception:
            pass  # Missing billing data must never invalidate a successful reply.
    return {"nano_aiu": sum(amounts), "partial": partial} if amounts else {}


class CopilotRuntime:
    def __init__(self, home, key, readonly=False, servers=None, probe=False, *, project_chat=False):
        self.profiles = Profiles(home)
        self.model, self.network, self.env, self.secret, self.prefs = self.profiles.resolve(key)
        self.hook_scope = None
        self.model_id = key or self.prefs.get("default_model")
        self.headers = self.profiles.headers(key or self.prefs.get("default_model")) if self.model.has_headers else {}
        self.effort = self.model.effort
        self.sensitive = {s for s in (self.secret, *self.headers.values()) if s}
        for key, value in self.env.items():
            if key.upper() in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
                password = urlsplit(value).password
                if password:
                    self.sensitive.update((password, unquote(password)))
        self.readonly = readonly
        self.original_servers = servers or {}
        self.servers = self.original_servers
        self.editor_options = {}
        self.file_hooks = {}
        self.instruction_rules = []
        self.probe = probe
        self.project_chat = project_chat
        self.called = False
        self.streamed = False

    def client(self, root, folder, *, download=True):
        github = self.model.provider == "github"
        return sdk_client(self.profiles, self.prefs, self.env, root, folder,
                          account=github and not self.secret, token=self.secret if github else "", download=download)

    async def start_client(self, client):
        await client.start()
        if self.model.provider == "github" and not self.secret:
            auth = await client.get_auth_status()
            if not auth.isAuthenticated or not auth.login or auth.login != self.prefs.get("account"):
                raise BridgeError("Sign in to GitHub again")

    def clean(self, value):
        for secret in sorted(self.sensitive, key=len, reverse=True):
            value = value.replace(secret, "[redacted]")
        return redact(value)

    async def approve(self, categories, detail):
        choices = [self.prefs.get(k, "allow" if k == "read" else "ask") for k in categories]
        if "deny" in choices or self.probe:
            return False
        if all(x == "allow" for x in choices):
            return True
        key = uuid.uuid4().hex
        with self.profiles.db() as db:
            db.execute("INSERT INTO approvals VALUES(?,?,?,NULL)",
                       (key, self.clean(f"{self.model.name} · {self.root} · {','.join(categories)} · {detail}")[:2000],
                        time.time() + 120))
        try:
            for _ in range(240):
                await asyncio.sleep(.5)
                with self.profiles.db() as db:
                    row = db.execute("SELECT answer FROM approvals WHERE id=?", (key,)).fetchone()
                if not row or row[0]:
                    return bool(row and row[0] == "allow")
            return False
        finally:
            with self.profiles.db() as db:
                db.execute("DELETE FROM approvals WHERE id=?", (key,))

    async def permission(self, req, invocation):
        from copilot.generated.rpc import PermissionDecisionApproveOnce, PermissionDecisionReject
        deny = PermissionDecisionReject()
        if (self.probe or getattr(req, "managed_approval_required", False)
                or getattr(req, "request_sandbox_bypass", False)):
            return deny
        try:
            if req.kind in ("read", "write"):
                name = req.path if req.kind == "read" else req.file_name
                detail = str(workspace_path(self.root, name))
                if getattr(req, "resolved_path", None):
                    workspace_path(self.root, req.resolved_path)
                categories = [req.kind]
            elif req.kind == "shell":
                detail = req.full_command_text
                if len(detail) > 1500:
                    return deny
                for path in req.possible_paths or []:
                    workspace_path(self.root, path)
                # A general shell can also install, use Git and access the network.
                categories = ["terminal", "git", "install", "network", "write"]
            elif req.kind == "url":
                parts = urlsplit(req.url)
                detail = f"{parts.scheme}://{parts.netloc}"
                check_host(self.network, detail)
                categories = ["network"]
            elif (req.kind == "mcp" and req.server_name in self.servers
                  and req.tool_name in self.servers[req.server_name].get("allowed_tools", [])):
                detail = f"{req.server_name}/{req.tool_name}"
                categories = ["mcp", "browser", "desktop", "network"]
            else:
                return deny
            if self.readonly and categories != ["read"] and not (
                    req.kind == "mcp" and "editor" in self.servers[req.server_name]):
                return deny
            self.emit("tool", redact(detail))
            if await self.approve(categories, detail):
                return PermissionDecisionApproveOnce()
        except (BridgeError, ValueError, OSError, AttributeError):
            pass
        return deny

    async def execute(self, prompt, root, emit, cancelled, timeout):
        self.root = Path(root).resolve()

        def publish(kind, text):
            emit(kind, self.clean(text))

        self.emit = publish
        connection_dir = Path.home() / ".memowagon-vscode"
        if (self.profiles.home.is_relative_to(self.root) or self.root.is_relative_to(connection_dir)
                or connection_dir.is_relative_to(self.root)):
            raise BridgeError("The workspace must not contain the credential store")
        try:
            async with asyncio.timeout(min(timeout, self.model.timeout) if timeout is not None else self.model.timeout):
                if self.model.provider == "vscode":
                    url, secret, models = await vscode_copilot.connect()
                    selected = next((m for m in models if m["id"] == self.model.model), None)
                    if not selected:
                        raise BridgeError(vscode_copilot.UNAVAILABLE)
                    self.sensitive.add(secret)
                    # Leave the saved model and hook trust signature independent of the session port.
                    endpoint = self.model.model_copy(update={"provider": "compatible", "url": url,
                                                            "auth": "api_key", "max_input": selected["max_input"]})
                    self.editor_provider = provider_config(endpoint, secret)
                    if self.effort:
                        if self.effort not in selected.get("efforts", []):
                            raise BridgeError("Update MemoWagon for Copilot in VS Code and reconnect to choose a thinking level.")
                        self.editor_provider["headers"] = {"X-MemoWagon-Effort": self.effort}
                with tempfile.TemporaryDirectory(prefix="ccc-agent-") as folder:
                    client = await asyncio.to_thread(self.client, self.root, folder)
                    try:
                        await self.start_client(client)
                        if self.hook_scope and not self.probe:
                            from .session_hook import prepare

                            prompt = await prepare(self, prompt, cancelled)
                        return await self._turn(client, folder, prompt, cancelled)
                    finally:
                        await client.force_stop()
        except (BridgeError, AgentCancelled):
            raise
        except TimeoutError:
            raise AgentTimeout("Copilot session timed out") from None
        except Exception as exc:
            message = str(exc).lower()
            if "dlopen" in message or "process exited" in message:
                raise BridgeError("Runtime failed to load. Check OS compatibility and runtime path.") from None
            if "401" in message or "unauthorized" in message:
                raise BridgeError("Authentication failed. Sign in or replace the model key.") from None
            raise BridgeError("Copilot failed. Check runtime, model, endpoint, credentials and proxy.") from None

    async def _turn(self, client, folder, prompt, cancelled):
        from copilot import define_tool

        options = dict(self.editor_options)
        if self.probe:
            @define_tool(name="connection_probe", description="Return the connection test result.", skip_permission=True)
            def connection_probe() -> str:
                self.called = True
                return "probe-ok"

            options.update(tools=[connection_probe], available_tools=["connection_probe"])
        else:
            options["available_tools"] = ["view", "grep", "glob"]
            if not self.readonly:
                options["available_tools"] += ["edit", "create", "powershell" if os.name == "nt" else "bash",
                                               "web_fetch"]
            if self.file_hooks:
                directory = Path(folder) / "approved-hooks"
                directory.mkdir(mode=0o700)
                (directory / "hooks.json").write_text(json.dumps({"version": 1, "hooks": self.file_hooks}), encoding="utf-8")
                options["hook_directories"] = [str(directory)]
            if options.get("skill_directories"):
                options["available_tools"].append("skill")
            servers = {k: v for k, v in self.servers.items() if not self.readonly or "editor" in v}
            if servers and self.prefs.get("network") != "deny" and await self.approve(
                    ["mcp"], "MCP · " + ", ".join(servers)):

                allowed = options["available_tools"]
                options["mcp_servers"] = {
                    name: {**(server.get("editor") or {"type": "stdio", "command": server["command"], "args": server.get("args", [])}),
                           "tools": list(server["allowed_tools"])}
                    for name, server in servers.items()
                    if server.get("allowed_tools") and ("editor" in server or Path(server["command"]).is_file())
                }
                for name, config in options["mcp_servers"].items():
                    for tool in config["tools"]:
                        allowed.extend([name + "-" + tool, name + "__" + tool, "mcp__" + name + "__" + tool])

        registered = set(options["available_tools"]) - {"view", "grep", "glob", "edit", "create", "skill",
                                                         "powershell", "bash", "web_fetch", "connection_probe"}

        async def before(event, _):
            tool = event["toolName"]
            args = event.get("toolArgs") or {}
            try:
                if isinstance(args, str):
                    args = json.loads(args)
                if not isinstance(args, dict):
                    return {"permissionDecision": "deny"}
                if not self.probe and tool in ("view", "grep", "glob", "edit", "create"):
                    if tool in ("grep", "glob") and args.get("glob"):
                        workspace_path(self.root, args["glob"])
                    path = args.get("path", ".")
                    target = workspace_path(self.root, path)
                    if tool == "glob":
                        workspace_path(self.root, args.get("pattern", "."))
                    if tool in ("edit", "create") and self.readonly:
                        return {"permissionDecision": "deny"}
                    self.emit("tool", redact(f"{tool} {path}"))
                    if not await self.approve(["write" if tool in ("edit", "create") else "read"], path):
                        return {"permissionDecision": "deny"}
                    if self.instruction_rules and tool in ("view", "create", "edit"):
                        from .editor_sources import instructions_for

                        if context := instructions_for(self, target.relative_to(self.root)):
                            return {"permissionDecision": "allow", "additionalContext": context}
                    return {"permissionDecision": "allow"}
                if self.probe and tool == "connection_probe":
                    return {"permissionDecision": "allow"}
                if tool == "skill" and options.get("skill_directories") and not self.probe:
                    if await self.approve(["read"], "Skill"):
                        return {"permissionDecision": "allow"}
                    return {"permissionDecision": "deny"}
                if (not self.probe and (not self.readonly or tool in registered) and
                        tool in options["available_tools"]):
                    if tool in ("bash", "powershell"):
                        detail = args.get("command", "")
                        if not detail or len(detail) > 1500:
                            return {"permissionDecision": "deny"}
                        categories = ["terminal", "git", "install", "network", "write"]
                    elif tool == "web_fetch":
                        parsed = urlsplit(args["url"])
                        detail = f"{parsed.scheme}://{parsed.netloc}"
                        check_host(self.network, detail)
                        categories = ["network"]
                    else:
                        detail = tool + " " + json.dumps(args, ensure_ascii=False)
                        if len(detail) > 1500:
                            return {"permissionDecision": "deny"}
                        categories = ["mcp", "network", "browser", "desktop"]
                    self.emit("tool", redact(detail))
                    if await self.approve(categories, detail):
                        return {"permissionDecision": "allow"}
            except (BridgeError, AttributeError, OSError, ValueError, KeyError, TypeError):
                pass
            return {"permissionDecision": "deny"}

        provider = (self.editor_provider if self.model.provider == "vscode"
                    else provider_config(self.model, self.secret))
        if self.headers:
            provider["headers"] = self.headers
        if self.effort and self.effort not in self.model.efforts:
            raise BridgeError("Effort not supported by this provider")
        session = await client.create_session(
            model=self.model.model, provider=provider,
            reasoning_effort=None if self.model.provider == "vscode" else self.effort or None,
            working_directory=str(self.root), config_directory=folder, streaming=True,
            enable_config_discovery=False, enable_session_store=False, enable_skills=bool(options.get("skill_directories")),
            # Enabling SDK instruction discovery also reads unchecked AGENTS.md and
            # copilot-instructions.md even with enable_config_discovery=False.
            skip_custom_instructions=True, enable_on_demand_instruction_discovery=False,
            on_permission_request=self.permission,
            hooks={"on_pre_tool_use": before}, **options)
        done = asyncio.Event()
        messages, errors = [], []
        credits = self.project_chat and self.model.provider in ("github", "vscode")
        calls = []
        pending = ""

        def receive(event):
            nonlocal pending
            kind = getattr(event.type, "value", event.type)
            data = event.data
            if kind == "assistant.message_delta":
                self.streamed = True
                pending += data.delta_content
                for secret in self.sensitive:
                    pending = pending.replace(secret, "[redacted]")
                # Hold back partial secrets split between consecutive stream chunks.
                hold = max((i for secret in self.sensitive for i in range(1, min(len(secret), len(pending)+1))
                            if pending.endswith(secret[:i])), default=0)
                if len(pending) > hold:
                    self.emit("text", pending[:len(pending)-hold])
                    pending = pending[len(pending)-hold:]
            elif kind == "assistant.message" and data.content:
                messages.append(data.content)
                if getattr(self, "on_message", None):
                    self.on_message(data.content)
            elif kind == "assistant.usage":
                if credits:
                    calls.append(_credit_amount(data))
                    return
                usage = {k: v for k, field in (("input", "input_tokens"), ("output", "output_tokens"),
                                                ("cached", "cache_read_tokens"))
                         if isinstance((v := getattr(data, field, None)), int)}
                if usage:
                    self.emit("usage", json.dumps({"turn": usage}))
            elif kind == "tool.execution_complete":
                self.emit("tool", "Tool finished" if data.success else "Tool did not finish")
                result = getattr(data, "result", None)
                content = getattr(result, "content", None)
                if isinstance(content, str) and content:
                    self.emit("output", content[:2000])
            elif kind == "session.error":
                reason = str(getattr(data, "message", "")).lower()
                if self.model.provider == "vscode" and any(code in reason for code in (
                        "401", "403", "econnrefused", "connection refused", "socket hang up")):
                    errors.append(vscode_copilot.DISCONNECTED)
                elif any(code in reason for code in ("401", "403", "unauthorized", "authentication")):
                    errors.append("Authentication failed. Sign in or replace the model key.")
                elif "429" in reason or "quota" in reason:
                    errors.append("Quota reached. Check your plan before retrying.")
                elif "tool" in reason and "support" in reason:
                    errors.append("Tool calling is unsupported. Choose a model with tool support.")
                else:
                    errors.append("No answer. Check model access, provider compatibility and quota.")
                done.set()
            elif kind == "session.idle":
                done.set()

        unsubscribe = session.on(receive)
        try:
            await session.send(prompt)
            while not done.is_set():
                if cancelled():
                    await session.abort()
                    raise AgentCancelled("Cancelled")
                await asyncio.sleep(.15)
            if errors:
                raise BridgeError(errors[0])
            if not messages:
                raise BridgeError("No answer. Check model access, provider compatibility and quota.")
            if not self.streamed:
                self.emit("text", messages[-1])
            if pending:
                self.emit("text", pending)
            if any(secret in messages[-1] for secret in self.sensitive):
                raise BridgeError("Credential detected in model response")
            if credits:
                # The VS Code bridge streams text and tools without per-call billing.
                summary = await _reply_credits(session, calls) if self.model.provider == "github" else {}
                self.emit("usage", json.dumps({"copilot": {"provider": self.model.provider, **summary}}))
            return messages[-1]
        finally:
            unsubscribe()


class CopilotAdapter(BaseAgentAdapter):
    def __init__(self, home):
        self.home = home
        self.emit = lambda *_: None

    def run(self, package, instruction, cwd, timeout, cancelled):
        model = REPORT_MODELS[package.get("report_schema", "agent_report")]
        readonly = package["role"] in READ_ONLY_ROLES or package.get("read_only") or model != REPORT_MODELS["agent_report"]
        runtime = CopilotRuntime(self.home, package["agent_settings"].get("model"), readonly,
                                 package.get("mcp_servers"))
        runtime.hook_scope = getattr(self, "hook_scope", None)
        runtime.effort = package["agent_settings"].get("effort") or runtime.effort
        runtime.on_message = getattr(self, "on_message", None)
        prompt = self.sent(self.prompt(package, instruction) + "\nReturn only JSON matching this schema:\n"
                           + json.dumps(model.model_json_schema()))
        answer = asyncio.run(runtime.execute(prompt, cwd, self.emit, cancelled, timeout))
        return parse_report(answer, model)

