"""Non-interactive Gemini CLI. Use the same role schemas and validation as the other CLIs."""
import json
import os
import re
import tempfile
from pathlib import Path

from ...core.roles import AGENT_ROLES, writes_files
from ...infra.errors import AgentProcessError, BridgeError
from ...infra.security import redact
from .. import gemini_cli
from .base import REPORT_MODELS, BaseAgentAdapter, native_executable, parse_report, run_process


def arguments(model, session=None, *, readonly=False, servers=None, directories=()):
    mode = "plan" if readonly else "auto_edit"
    argv = [*gemini_cli.command(native_executable("gemini")), "--output-format", "stream-json",
            "--approval-mode", mode, "--extensions", "__none__"]
    if model:
        argv += ["--model", model]
    if session:
        argv += ["--resume", session]
    for path in directories:
        if path:
            argv += ["--include-directories", str(path)]
    for name in servers or ["__none__"]:
        argv += ["--allowed-mcp-server-names", name]
    return argv


def environment(folder, root, *, readonly=False, local=False, servers=None):
    # Use a private CLI home, never edit the operator's settings or trust a directory permanently.
    # Project-local settings can register hooks and override the role's tool list.
    root = Path(root).resolve()
    project_settings = root / ".gemini/settings.json"
    if project_settings.exists():
        try:
            project = json.loads(project_settings.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            project = None
        if isinstance(project, dict) and not project.keys() - {"ui", "theme", "accessibility"}:
            project = {}
        if project != {}:
            raise BridgeError("Project .gemini/settings.json can override role permissions. Choose another CLI for this project.")
    directory = Path(folder) / ".gemini"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    tools = ["read_file", "list_directory", "glob", "grep_search"]
    if not readonly:
        tools += ["write_file", "replace"]
        if local:
            # Use the CLI's per-user policy engine inside the disposable home. Admin
            # policy still takes precedence and no permission survives this launch.
            commands = ["run_shell_command", "web_fetch"]
            tools.extend(commands)
            policies = directory / "policies"
            policies.mkdir(mode=0o700)
            (policies / "local-tools.toml").write_text(
                f'[[rule]]\ntoolName = {json.dumps(commands)}\ndecision = "allow"\npriority = 50\n'
                'modes = ["autoEdit"]\n', encoding="utf-8")
    mcp = {}
    for name, spec in (servers or {}).items():
        if not Path(spec["command"]).is_file() or not spec.get("allowed_tools"):
            raise BridgeError(f"Check the installation and allowed tools for MCP server {name}")
        # Gemini also filters discovered MCP names through tools.core, even with includeTools.
        tools.extend(f"mcp_{name}_{tool}" for tool in spec["allowed_tools"])
        mcp[name] = {"command": spec["command"], "args": spec["args"], "includeTools": spec["allowed_tools"],
                     "trust": True, **({"env": spec["env"]} if name == "ccc-mcp" and "env" in spec else {})}
    env = {**os.environ, "GEMINI_CLI_HOME": str(folder), "GEMINI_CLI_TRUST_WORKSPACE": "true"}
    method = gemini_cli.auth_type()
    if method == "oauth-personal":
        credentials = gemini_cli.profile() / "oauth_creds.json"
        if credentials.is_file():
            env["GOOGLE_APPLICATION_CREDENTIALS"] = str(credentials)
    config = {"tools": {"core": tools}, "hooksConfig": {"enabled": False}, "skills": {"enabled": False},
              "security": {"disableYoloMode": True, "auth": {"selectedType": method} if method else {}},
              "general": {"enableAutoUpdate": False}, "mcpServers": mcp}
    (directory / "settings.json").write_text(json.dumps(config), encoding="utf-8")
    return env


def parse_event(data):
    kind = data.get("type")
    if kind == "init":
        return data.get("session_id"), []
    if kind == "message" and data.get("role") == "assistant":
        return None, [("text", str(data.get("content") or ""))]
    if kind == "tool_use":
        name = str(data.get("tool_name", ""))
        args = data.get("parameters")
        args = args if isinstance(args, dict) else {}
        if name == "run_shell_command":
            return None, [("command", redact("$ " + str(args.get("command", ""))))]
        return None, [("file" if name in ("replace", "write_file") else "tool",
                       f"{name} {args.get('file_path', '')}".strip())]
    if kind == "tool_result":
        return None, [("output", redact(str(data.get("output") or data.get("status") or "")[-2000:]))]
    if (kind == "result" and data.get("status") != "success") or (
            kind == "error" and data.get("severity") != "warning"):
        error = data.get("error") or data
        message = error.get("message") if isinstance(error, dict) else error
        return None, [("error", redact(str(message or "Gemini CLI failed"))[:1200])]
    return None, []


def validated_report(stdout, schema):
    parts = []
    success = False
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "tool_use":
            parts.clear()
        if event.get("type") == "result":
            success = event.get("status") == "success"
        for kind, text in parse_event(event)[1]:
            if kind == "error":
                raise BridgeError("Gemini CLI: " + text)
            if kind == "text":
                parts.append(text)
    if not success:
        raise BridgeError("Gemini CLI did not finish the report")
    answer = "".join(parts).strip()
    fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", answer, re.DOTALL)
    return parse_report(fence[1] if fence else answer, schema)


def report_instruction(key):
    schema = REPORT_MODELS[key].model_json_schema()
    return ("\nReturn only one JSON object matching this schema, no markdown:\n"
            + json.dumps(schema, ensure_ascii=False, separators=(",", ":")))


class GeminiAdapter(BaseAgentAdapter):
    def run(self, package, instruction, cwd, timeout, cancelled):
        if package["role"] not in AGENT_ROLES:
            raise BridgeError("Unsupported Gemini role")
        key = package.get("report_schema", "agent_report")
        schema = REPORT_MODELS[key]
        readonly = not writes_files(package["role"], package, key)
        options = package.get("agent_settings") or {}
        model = options.get("model") or gemini_cli.default_model()
        scope = dict(readonly=readonly, servers=package.get("mcp_servers"))
        argv = arguments(model, **scope)
        prompt = self.prompt(package, instruction) + report_instruction(key)
        with tempfile.TemporaryDirectory(prefix="ccc-gemini-") as folder:
            env = environment(folder, cwd, local=package.get("local_tools") is True, **scope)
            try:
                stdout, _ = run_process(argv, cwd, self.sent(prompt), timeout, cancelled, env)
            except AgentProcessError as exc:
                detail = redact(exc.stderr.strip())[-1000:]
                for line in exc.stdout.splitlines():
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(event, dict):
                        for kind, text in parse_event(event)[1]:
                            if kind == "error":
                                detail = text
                raise BridgeError(f"Gemini exited {exc.returncode}: {detail}") from None
        return validated_report(stdout, schema)
