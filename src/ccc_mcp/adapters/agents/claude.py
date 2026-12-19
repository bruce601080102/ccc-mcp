import json
import os
import time
from pathlib import Path

from pydantic import ConfigDict, Field

from ...core.models import AgentReport
from ...core.roles import AGENT_ROLES, READ_ONLY_ROLES
from ...infra.errors import AgentProcessError, BridgeError
from ...infra.security import redact
from ...infra.telemetry import ACTIVE_AUDIT, record_output
from ...infra.tool_evidence import observe
from ..mcp_servers import claude_tool_patterns
from ..usage import ClaudeUsage
from .base import REPORT_MODELS, BaseAgentAdapter, parse_report, probe, run_process


def result_output(stdout):
    """Keep only the final report and quota metadata, never the verbose tool transcript."""
    usage = ClaudeUsage()
    pending = {}
    resources = (ACTIVE_AUDIT.get() or {}).get("resources")
    result = None
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        observe(resources, event, pending)
        if event.get("type") == "rate_limit_event":
            usage.feed(line)
        elif event.get("type") == "result":
            result = line
    audit = ACTIVE_AUDIT.get()
    if audit is not None and usage.limits:
        audit["quota"] = usage.result(time.time())["quota"]
    if result is None and len(stdout.strip().splitlines()) > 1:
        try:
            json.loads(stdout)
        except ValueError:
            return "{}"
    return result or stdout


def error_detail(stdout):
    try:
        envelope = json.loads(stdout)
    except (ValueError, TypeError):
        return redact(stdout.strip())[:1500] or "CLI returned no diagnostic text"
    if not isinstance(envelope, dict):
        return "CLI returned no diagnostic text"
    errors = envelope.get("errors", [])
    if not isinstance(errors, list):
        errors = [errors]
    messages = [item for item in errors if isinstance(item, str)]
    if isinstance(envelope.get("result"), str):
        messages.append(envelope["result"])
    return redact("; ".join(messages).strip())[:1500] or "CLI returned no diagnostic text"


class FocusedReport(AgentReport):
    """Separate observed edits from actionable concerns on the wire. Store every concern unchanged."""

    model_config = ConfigDict(populate_by_name=True)
    summary: str = Field(description="Brief edit, location, and any out-of-scope assumptions.")
    findings: list[str] = Field(alias="defects_affecting_delivery")
    risks: list[str] = Field(
        alias="unresolved_risks_needing_review",
        description="Every remaining risk for valid inputs, required errors, safety or compatibility. "
                    "Check against the actual specification. Put unrelated edge cases in summary.")
    needs_revision: bool
    simulated: bool


class ClaudeCodeAdapter(BaseAgentAdapter):
    def run(self, package, instruction, cwd, timeout, cancelled):
        if package["role"] not in AGENT_ROLES:
            raise BridgeError("Unsupported Claude role")
        report_schema = package.get("report_schema", "agent_report")
        model = REPORT_MODELS[report_schema]
        if model is AgentReport and package.get("focused_file"):
            model = FocusedReport
        # Requesting anything other than the normal AgentReport schema is itself the
        # read-only signal (Meeting Mode's clarification-ask, role SD/RD, and
        # clarification-answer, role SA which is already read-only anyway).
        readonly = (
            package["role"] in READ_ONLY_ROLES
            or report_schema != "agent_report"
            or bool(package.get("read_only"))
        )
        options = package.get("agent_settings", {})
        # Only servers an operator installed with the local CLI (`skill install mcp`).
        mcp = package.get("mcp_servers") or {}
        for name, spec in mcp.items():
            if not Path(spec["command"]).is_file():
                raise BridgeError(
                    f"MCP server '{name}' command is gone: {spec['command']}. Re-run "
                    f"`ccc-mcp skill install mcp {name}` in the environment where it works."
                )
        local = not readonly and package.get("local_tools") is True
        executable = probe(
            "claude",
            [],
            [
                "--print",
                "--output-format",
                "--json-schema",
                "--tools",
                "--permission-mode",
                "--setting-sources",
                "--strict-mcp-config",
                "--mcp-config",
                "--no-session-persistence",
                *(["--disable-slash-commands", "--allowedTools"] if mcp or local else ["--safe-mode"]),
            ],
        )
        # Only explicitly authorised builders receive shell and fetch tools.
        # --safe-mode also switches off every --mcp-config server, so a project with
        # installed MCP runs without it; the surfaces it would have closed are closed
        # individually (settings/hooks via --setting-sources "", skills via
        # --disable-slash-commands, CLAUDE.md and auto-memory via the env vars below).
        argv = [
            executable,
            *([] if mcp or local else ["--safe-mode"]),
            "--setting-sources",
            "",
            "--strict-mcp-config",
            "--mcp-config",
            json.dumps(
                {
                    "mcpServers": {
                        name: {"command": spec["command"], "args": spec["args"]}
                        for name, spec in mcp.items()
                    }
                },
                separators=(",", ":"),
            ),
            "--print",
            "--no-session-persistence",
            "--output-format",
            "stream-json",
            "--verbose",
            "--json-schema",
            json.dumps(model.model_json_schema()),
            "--permission-mode",
            "plan" if readonly else "acceptEdits",
            "--tools",
            "Read,Glob,Grep" if readonly else "Read,Edit,Write,Glob,Grep",
        ]
        if local:
            argv[-1] += ",Bash,WebFetch"
        if mcp or local:
            allowed = list(claude_tool_patterns(mcp))
            if local:
                allowed.extend(["Bash", "WebFetch"])
            argv += ["--disable-slash-commands", "--allowedTools", ",".join(allowed)]
        # Settings files are switched off above, so the person's model and level have to be passed.
        from ..model_catalog import own_defaults

        own = own_defaults("claude")
        if options.get("model") or own["model"]:
            argv += ["--model", options.get("model") or own["model"]]
        if options.get("effort") or own["effort"]:
            argv += ["--effort", options.get("effort") or own["effort"]]
        extra = (
            [{**os.environ, "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1"}]
            if mcp or local
            else []
        )
        try:
            stdout, stderr = run_process(
                argv, cwd, self.sent(self.prompt(package, instruction)), timeout, cancelled, *extra
            )
            stdout = result_output(stdout)
            record_output("claude", stdout, stderr)
        except AgentProcessError as exc:
            exc.stdout = result_output(exc.stdout)
            record_output("claude", exc.stdout, exc.stderr)
            detail = redact(exc.stderr.strip())[:1500] or error_detail(exc.stdout)
            raise BridgeError(f"Claude exited {exc.returncode}: {detail}") from None
        try:
            envelope = json.loads(stdout)
            if envelope.get("is_error"):
                raise BridgeError(f"Claude CLI reported an execution error: {error_detail(stdout)}")
            structured = envelope.get("structured_output")
            return parse_report(
                json.dumps(structured) if structured is not None else envelope.get("result", ""),
                model,
            )
        except (ValueError, AttributeError):
            raise BridgeError("Claude produced invalid JSON output") from None
