import json
import platform
import re
import tempfile
from pathlib import Path

from ...core.roles import AGENT_ROLES, READ_ONLY_ROLES
from ...infra.errors import AgentProcessError, BridgeError
from ...infra.telemetry import ACTIVE_AUDIT, record_output
from .base import REPORT_MODELS, BaseAgentAdapter, parse_report, probe, run_process, schema_file


def toml_value(value):
    """A JSON string/array of strings is also valid TOML for the values used here."""
    return json.dumps(value, ensure_ascii=False)


def codex_mcp_flags(name, spec):
    """`-c` overrides that give Codex exactly one operator-installed MCP server.

    Each was needed in testing: `required` makes Codex wait for a slow-starting server
    (codebase-memory-mcp takes ~6 s) instead of starting the turn without its tools;
    `default_tools_approval_mode="approve"` is needed because the run uses `-a never`,
    under which an MCP call that needs approval is simply refused; `enabled_tools`
    limits the model to the tools the operator enabled at install time."""
    prefix = f"mcp_servers.{name}"
    pairs = {
        "command": toml_value(spec["command"]),
        "args": toml_value(list(spec["args"])),
        "enabled_tools": toml_value(list(spec["allowed_tools"])),
        "required": "true",
        "default_tools_approval_mode": toml_value("approve"),
        "startup_timeout_sec": "60",
    }
    return [item for key, value in pairs.items() for item in ("-c", f"{prefix}.{key}={value}")]


def codex_model_flags(model, effort):
    """`--model` and thinking level for one Codex run. A model on this computer ("ollama:<name>" or
    "lmstudio:<name>") is reached through Codex's own provider for that server, set with `-c` so `exec resume`
    takes it too, and gets no thinking level, which such a model may not accept."""
    from ..model_catalog import local_model

    local = local_model(model)
    if local:
        return ["-c", f"model_provider={toml_value(local[0])}", "--model", local[1]]
    return [*(["--model", model] if model else []), *(["-c", "model_reasoning_effort=" + effort] if effort else [])]


# What Codex says when a `required` server does not come up: no session is created, so nothing has run yet.
_SERVERS_DOWN = "required MCP servers failed to initialize"
_LEFT_OUT_NOTE = {
    "zh-TW": "（輔助工具 {names} 這次啟動失敗，已不帶它重跑，這份結果沒有用到它。）",
    "ch": "（辅助工具 {names} 这次启动失败，已不带它重跑，这份结果没有用到它。）",
    "en": "(The helper tool {names} did not start this time, so the step was run again without it.)",
}


def unstarted_servers(said, names):
    """Which of `names` Codex reports it could not start; none when it failed for another reason."""
    at = (said or "").find(_SERVERS_DOWN)
    if at < 0:
        return []
    return [name for name in names if re.search(rf"(?<![\w.-]){re.escape(name)}: ", said[at:])]


def left_out_note(names, language):
    return _LEFT_OUT_NOTE.get(language, _LEFT_OUT_NOTE["en"]).format(names="、".join(names))


class CodexAdapter(BaseAgentAdapter):
    # Appended to the shared operator policy for every Codex dispatch. A class constant
    # (not built inline in run()) so `config prompt`/preview_role_prompt can show exactly
    # this text without actually dispatching Codex.
    EXTRA_INSTRUCTION = (
        "\nUse permitted shell and file tools for the assigned role; SA/REVIEW is read-only. "
        "If an external skill file or graph tool is unavailable or denied, record that "
        "limitation and continue independent permitted repository reads. Do not retry "
        "denied paths, change permissions, request escalation, or claim graph validation "
        "without evidence. A failed external read does not prove repository reads are "
        "unavailable. Cite actual source paths and line numbers in your findings."
    )

    def run(self, package, instruction, cwd, timeout, cancelled):
        if package["role"] not in AGENT_ROLES:
            raise BridgeError("Unsupported Codex role")
        report_schema = package.get("report_schema", "agent_report")
        model = REPORT_MODELS[report_schema]
        # Requesting anything other than the normal AgentReport schema is itself the
        # read-only signal (Meeting Mode's clarification-ask, role SD/RD, and
        # clarification-answer, role SA which is already read-only anyway).
        readonly = (
            package["role"] in READ_ONLY_ROLES
            or report_schema != "agent_report"
            or bool(package.get("read_only"))
        )
        options = package.get("agent_settings", {})
        executable = probe(
            "codex",
            ["exec"],
            [
                "--sandbox",
                "--json",
                "--output-schema",
                "--output-last-message",
                "--ignore-user-config",
                "--skip-git-repo-check",
            ],
        )
        with tempfile.TemporaryDirectory(prefix="ccc-mcp-codex-") as folder:
            output = Path(folder) / "report.json"
            schema = schema_file(folder, model)
            argv = [
                executable,
                "-a",
                "never",
                "exec",
                "--ignore-user-config",
                "-c",
                'approval_policy="never"',
                *(["-c", 'windows.sandbox="elevated"'] if platform.system() == "Windows" else []),
                "--skip-git-repo-check",
                "--sandbox",
                "read-only" if readonly else "workspace-write",
                "--json",
                "--output-schema",
                str(schema),
                "--output-last-message",
                str(output),
                "--cd",
                str(cwd),
                "-",
            ]
            if not readonly and package.get("local_tools") is True:
                argv[-1:-1] = ["-c", "sandbox_workspace_write.network_access=true"]
            mcp = package.get("mcp_servers") or {}
            for name, spec in mcp.items():
                if not Path(spec["command"]).is_file():
                    raise BridgeError(
                        f"MCP server '{name}' command is gone: {spec['command']}. Re-run "
                        f"`memowagon skill install mcp {name}` in the environment where it works."
                    )
            # `--ignore-user-config` keeps their permissions and MCP servers out of a run, but it also drops
            # their model and thinking level: pass those, or "Default" is not what the console says it is.
            from ..model_catalog import own_defaults

            own = own_defaults("codex")
            chosen = options.get("model") or own["model"]
            argv[4:4] = codex_model_flags(chosen, options.get("effort") or own["effort"])
            # A rewording works from its text alone: it is not told to go and look through files.
            prompt = self.sent(self.prompt(package, instruction)
                               + ("" if report_schema in ("plain_note", "translation_note", "environment_fix") else self.EXTRA_INSTRUCTION))

            def attempt(servers):
                # Placed just before the "-" stdin marker, after every other option.
                flags = [flag for name, spec in servers.items() for flag in codex_mcp_flags(name, spec)]
                return run_process([*argv[:-1], *flags, argv[-1]], cwd, prompt, timeout, cancelled)

            left_out = []
            try:
                stdout, stderr = attempt(mcp)
            except AgentProcessError as exc:
                left_out = unstarted_servers(f"{exc.stdout}\n{exc.stderr}\n{exc}", mcp)
                audit = ACTIVE_AUDIT.get()
                if audit and audit.get("resources"):
                    audit["resources"]["excluded"] = sorted(left_out)
                required = ((audit or {}).get("resources") or {}).get("required", {})
                if required.get("mcp") in left_out:
                    audit["resources"]["blocked"] = "missing"
                if not left_out or required.get("mcp") in left_out:
                    if not audit or "stdout_sha256" not in audit:
                        record_output("codex", exc.stdout or "", exc.stderr or "")
                    raise
                # Once, without them: a helper that cannot start is no reason for the whole step not to happen. The
                # same text goes out again (it already says to carry on when a graph tool is unavailable).
                stdout, stderr = attempt({name: spec for name, spec in mcp.items() if name not in left_out})
            record_output("codex", stdout, stderr)
            if not output.is_file():
                raise BridgeError("Codex produced no final structured report")
            report = parse_report(output.read_text(encoding="utf-8"), model)
            if left_out and "summary" in report:
                report["summary"] = f"{left_out_note(left_out, package.get('language'))}\n{report['summary']}"
            return report
