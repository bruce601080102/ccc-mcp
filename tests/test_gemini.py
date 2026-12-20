"""Native Gemini CLI boundary. No account, real API traffic or installed CLI required."""
import asyncio
import json
import sys
from pathlib import Path

import pytest

from ccc_mcp.adapters import agent_setup, cli_updates, gemini_cli
from ccc_mcp.adapters.agents import gemini
from ccc_mcp.adapters.usage import GeminiUsage
from ccc_mcp.core.smart_delivery import pick
from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.infra.telemetry import canonical_usage, token_counts, usage_from_output
from ccc_mcp.interfaces.web import ProviderLoginManager


async def test_google_sign_in_never_records_auth_messages(tmp_path, monkeypatch):
    script = tmp_path / "login.py"
    script.write_text("""
import json, sys
assert "--acp" in sys.argv
a=json.loads(input())
assert a["method"]=="initialize"
print(json.dumps(dict(id=a["id"],result=dict(authMethods=[dict(id="oauth-personal")]))),flush=True)
a=json.loads(input())
assert a["method"]=="authenticate" and a["params"]["methodId"]=="oauth-personal"
print('secret not to store',flush=True)
print(json.dumps(dict(id=a["id"],result=None)),flush=True)
""")
    monkeypatch.setattr(gemini_cli, "command", lambda _: [sys.executable, str(script)])
    login = ProviderLoginManager("gemini")
    await login.start("fake")
    await asyncio.wait_for(login._reader_task, 12)
    assert login.status() == {"provider": "gemini", "state": "success", "error": None, "log": []}


def test_install_and_update_only_google_package(tmp_path, monkeypatch):
    cmds = []
    monkeypatch.setattr(agent_setup, "_resolve_or_none", lambda _: None)
    monkeypatch.setattr(agent_setup, "_ensure_npm", lambda: None)
    monkeypatch.setattr(agent_setup, "_check_npm_prefix", lambda: None)
    monkeypatch.setattr(agent_setup, "_node_major_version", lambda: 20)
    monkeypatch.setattr(agent_setup, "native_executable", lambda _: "gemini")
    monkeypatch.setattr(agent_setup.subprocess, "run", lambda args, **kw: cmds.append(args))
    monkeypatch.setenv("GEMINI_API_KEY", "stand-in")
    assert agent_setup.setup_provider("gemini")["logged_in"]
    assert cmds == [["npm", "install", "-g", "@google/gemini-cli@latest"]]
    script = tmp_path / "node_modules/@google/gemini-cli/bundle/gemini.js"
    monkeypatch.setattr(cli_updates.shutil, "which", lambda name: name)
    monkeypatch.setattr(cli_updates, "_run", lambda _: str(tmp_path / "node_modules"))
    assert cli_updates._installation("gemini", script) == "npm"
    assert cli_updates._command("gemini", script, "npm") == cmds[0]
    assert cli_updates._command("gemini", script, "brew") == ["brew", "upgrade", "gemini-cli"]


def test_gemini_permissions_prompts_and_models(tmp_path, monkeypatch):
    monkeypatch.setattr(gemini, "native_executable", lambda _: "gemini")
    for readonly, local in ((True, True), (False, False), (False, True)):
        folder = tmp_path / f"{readonly}-{local}"
        env = gemini.environment(folder, tmp_path, readonly=readonly, local=local)
        config = json.loads((Path(env["GEMINI_CLI_HOME"]) / ".gemini/settings.json").read_text())
        assert ("replace" in config["tools"]["core"]) == (not readonly)
        assert ("run_shell_command" in config["tools"]["core"]) == (local and not readonly)
        args = gemini.arguments("gemini-test", readonly=readonly, servers=["one", "two"])
        assert args.count("--allowed-mcp-server-names") == 2
        policy = folder / ".gemini/policies/local-tools.toml"
        assert policy.is_file() == (local and not readonly)
        if policy.exists():
            import tomllib
            assert tomllib.loads(policy.read_text())["rule"] == [
                dict(toolName=["run_shell_command", "web_fetch"], decision="allow", priority=50, modes=["autoEdit"])]
        assert "--allowed-tools" not in args
        assert "--effort" not in args and "--yolo" not in args
    choices = {"choices": {"gemini": {"models": {"auto": [], "gemini-2.5-pro": []}}}}
    role = dict(provider="gemini", model=None, effort=None)
    assert pick(role, "RD", "medium", choices)[0]["model"] == "auto"
    assert pick(role, "SEC", "medium", choices)[0]["model"] == "gemini-2.5-pro"
    assert pick(dict(role, model="operator-model"), "RD", "high", choices)[0]["model"] == "operator-model"


def test_stream_usage_and_reporting_do_not_double_count_cache():
    event = dict(type="result", status="success", stats=dict(
        total_tokens=56, input_tokens=51, output_tokens=5, cached=7, input=44))
    meter = GeminiUsage()
    meter.feed(event)
    assert meter.result(12)["turn"] == dict(input=51, cached=7, output=5)
    assert meter.result(12)["quota"]["windows"] == []
    meter.feed(dict(type="quota", quota=dict(buckets=[
        dict(modelId="test", remainingFraction=.75, resetTime="2039-01-01T00:00:00Z"),
        dict(modelId="unknown", remainingFraction=2, resetTime="invalid")])))
    assert [w["used_percent"] for w in meter.result(13)["quota"]["windows"]] == [25]
    usage = usage_from_output("gemini", json.dumps(event))
    usage["canonical"] = canonical_usage("gemini", usage["tokens"])
    assert token_counts(usage)["total"] == 56
    with pytest.raises(BridgeError):
        gemini.validated_report('{"type":"message","role":"assistant","content":"{}"}', None)
