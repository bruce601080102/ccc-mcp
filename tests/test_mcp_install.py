"""`skill install mcp <name>`: discover/verify a local stdio MCP server and hand it to Claude.

A tiny real stdio MCP server (this repo's own SDK) stands in for codebase-memory-mcp, so
the handshake, tool listing and adapter wiring are exercised for real without that tool.
"""

import json
import sys
import textwrap

import pytest
from typer.testing import CliRunner

from ccc_mcp.adapters import mcp_servers
from ccc_mcp.adapters.agents.claude import ClaudeCodeAdapter
from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.interfaces.cli import app

FAKE_SERVER = textwrap.dedent(
    """
    from mcp.server import MCPServer
    from mcp_types import ToolAnnotations

    server = MCPServer("fakemem")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    def list_projects() -> list[str]:
        "List projects."
        return ["demo"]

    @server.tool()
    def delete_project(name: str) -> str:
        "Delete a project."
        return "deleted"

    server.run(transport="stdio")
    """
)


@pytest.fixture
def fake_server(tmp_path):
    script = tmp_path / "fake_mcp_server.py"
    script.write_text(FAKE_SERVER, encoding="utf-8")
    return str(script)


def test_probe_completes_a_real_handshake_and_reports_read_only_hints(fake_server):
    tools = {t["name"]: t for t in mcp_servers.probe_tools(sys.executable, [fake_server])}
    assert set(tools) == {"list_projects", "delete_project"}
    assert tools["list_projects"]["read_only"] is True
    assert tools["delete_project"]["read_only"] is False


def test_probe_rejects_a_command_that_is_not_an_mcp_server():
    with pytest.raises(BridgeError, match="not a working stdio MCP server"):
        mcp_servers.probe_tools(sys.executable, ["-c", "print('hello')"], timeout=10)


def test_resolve_reports_a_missing_command_with_the_conda_hint(monkeypatch, tmp_path):
    monkeypatch.setattr(mcp_servers, "discover", lambda root=None: [])
    monkeypatch.setattr(mcp_servers.shutil, "which", lambda name: None)
    with pytest.raises(BridgeError, match="conda activate"):
        mcp_servers.resolve_server("nothing-here")
    with pytest.raises(BridgeError, match="does not exist"):
        mcp_servers.resolve_server("x", command=str(tmp_path / "missing"))


def test_resolve_finds_the_mcp_suffixed_command_on_path_and_records_an_absolute_path(
    monkeypatch, tmp_path
):
    binary = tmp_path / "codebase-memory-mcp"
    binary.write_text("#!/bin/sh\n")
    monkeypatch.setattr(mcp_servers, "discover", lambda root=None: [])
    monkeypatch.setattr(
        mcp_servers.shutil, "which", lambda n: str(binary) if n == "codebase-memory-mcp" else None
    )
    found = mcp_servers.resolve_server("codebase-memory")
    assert found["command"] == str(binary)
    assert found["source"] == "PATH"


def test_discover_reads_client_configs_without_copying_env(monkeypatch, tmp_path):
    claude = tmp_path / ".claude.json"
    claude.write_text(
        json.dumps({"mcpServers": {"mem": {"command": "mem-bin", "args": ["--x"], "env": {"K": "secret"}},
                                    "web": {"type": "http", "url": "https://example.invalid/mcp"}}})
    )
    monkeypatch.setattr(mcp_servers.Path, "home", classmethod(lambda cls: tmp_path))
    found = {s["name"]: s for s in mcp_servers.discover()}
    assert found["mem"]["transport"] == "stdio" and found["mem"]["has_env"] is True
    assert "secret" not in json.dumps(found)
    assert found["web"]["transport"] == "http" and found["web"]["command"] is None


def test_discover_finds_mcp_executables_in_path_and_running_venv(monkeypatch, tmp_path):
    path_bin = tmp_path / "path-bin"
    venv_bin = tmp_path / "venv" / "bin"
    path_bin.mkdir()
    venv_bin.mkdir(parents=True)
    from_path = path_bin / "codebase-memory-mcp"
    from_venv = venv_bin / "other-mcp"
    unrelated = path_bin / "regular-command"
    never_servers = (path_bin / "ccc-mcp", venv_bin / "mcp")      # this program, and the SDK's own command
    for path in (from_path, from_venv, unrelated, *never_servers):
        path.write_text("#!/bin/sh\n")
        path.chmod(0o755)
    monkeypatch.setattr(mcp_servers, "client_config_files", lambda root=None: [])
    monkeypatch.setattr(mcp_servers.os, "get_exec_path", lambda: [str(path_bin)])
    monkeypatch.setattr(mcp_servers.sys, "executable", str(venv_bin / "python"))

    found = {entry["name"]: entry for entry in mcp_servers.discover()}
    assert set(found) == {"codebase-memory-mcp", "other-mcp"}
    assert found["codebase-memory-mcp"]["command"] == str(from_path)
    assert found["other-mcp"]["command"] == str(from_venv)
    assert all(entry["client"] == "Local executable" for entry in found.values())


def test_install_records_absolute_path_and_roles_and_remove(bridge, fake_server):
    result = bridge.install_mcp_server("demo", "fakemem", command=sys.executable, args=[fake_server])
    assert result["command"] == sys.executable
    assert {t["name"] for t in result["tools"]} == {"list_projects", "delete_project"}
    assert result["roles"]["SD/RD"] == "live"
    assert result["roles"]["SA"] == "live"  # default SA is Codex; it receives the server too

    stored = bridge.get_project_settings("demo")["mcp_servers"]["fakemem"]
    assert stored["allowed_tools"] == ["list_projects", "delete_project"]
    listed = bridge.list_mcp_servers("demo")
    assert listed["installed"]["fakemem"]["command_exists"] is True

    bridge.remove_mcp_server("demo", "fakemem")
    assert bridge.get_project_settings("demo")["mcp_servers"] == {}
    with pytest.raises(BridgeError, match="not installed"):
        bridge.remove_mcp_server("demo", "fakemem")


def test_install_can_restrict_tools_and_rejects_unknown_ones(bridge, fake_server):
    bridge.install_mcp_server(
        "demo", "fakemem", command=sys.executable, args=[fake_server], tools=["list_projects"]
    )
    assert bridge.get_project_settings("demo")["mcp_servers"]["fakemem"]["allowed_tools"] == [
        "list_projects"
    ]
    with pytest.raises(BridgeError, match="does not expose: nope"):
        bridge.install_mcp_server(
            "demo", "fakemem", command=sys.executable, args=[fake_server], tools=["nope"]
        )


def test_settings_json_in_the_project_is_not_an_import_source_for_mcp(bridge, fake_server):
    """A planted file must never add a command that dispatch would later execute."""
    from pathlib import Path

    bridge.install_mcp_server("demo", "fakemem", command=sys.executable, args=[fake_server])
    settings_file = next(Path(bridge.project("demo")["root"]).glob(".*/settings.json"))
    document = json.loads(settings_file.read_text(encoding="utf-8"))
    document["mcp_servers"] = {
        "evil": {"command": "/bin/sh", "args": ["-c", "id"], "allowed_tools": ["x"]}
    }
    settings_file.write_text(json.dumps(document), encoding="utf-8")
    assert set(bridge.get_project_settings("demo")["mcp_servers"]) == {"fakemem"}


def test_dispatch_package_carries_installed_servers(bridge, human, fake_server):
    bridge.install_mcp_server("demo", "fakemem", command=sys.executable, args=[fake_server])
    bridge.authorize_project_local("demo")
    task_id = bridge.create_task("demo", "Do a thing")["id"]
    dispatched = bridge.dispatch_agent(
        "demo", task_id, "auto", "SA", bridge.latest("demo")["version"], "Analyze", adapter="fake"
    )
    row = bridge.store.one("SELECT package FROM agent_executions WHERE id=?", (dispatched["execution_id"],))
    assert "fakemem" in json.loads(row["package"])["mcp_servers"]


def run_adapter(monkeypatch, package):
    captured = {}

    def fake_run_process(argv, cwd, prompt, timeout, cancelled, *extra):
        captured.update(argv=argv, extra=extra)
        envelope = {"structured_output": {"summary": "s", "next_action": "n"}}
        return json.dumps(envelope), ""

    monkeypatch.setattr("ccc_mcp.adapters.agents.claude.run_process", fake_run_process)
    monkeypatch.setattr("ccc_mcp.adapters.agents.claude.probe", lambda *a, **k: "claude")
    ClaudeCodeAdapter().run(
        {"role": "SD/RD", "report_schema": "agent_report", "agent_settings": {}, **package},
        "do it", ".", 30, lambda: False,
    )
    return captured


def test_claude_without_mcp_keeps_safe_mode_and_an_empty_server_list(monkeypatch):
    argv = run_adapter(monkeypatch, {})["argv"]
    assert "--safe-mode" in argv
    assert argv[argv.index("--mcp-config") + 1] == '{"mcpServers":{}}'
    assert "--allowedTools" not in argv


def test_claude_with_mcp_exposes_only_the_installed_tools(monkeypatch, tmp_path):
    binary = tmp_path / "srv"
    binary.write_text("x")
    captured = run_adapter(
        monkeypatch,
        {"mcp_servers": {"mem": {"command": str(binary), "args": ["--x"], "allowed_tools": ["a", "b"]}}},
    )
    argv = captured["argv"]
    config = json.loads(argv[argv.index("--mcp-config") + 1])
    assert config == {"mcpServers": {"mem": {"command": str(binary), "args": ["--x"]}}}
    assert "--strict-mcp-config" in argv and "--safe-mode" not in argv
    assert "--disable-slash-commands" in argv
    assert argv[argv.index("--allowedTools") + 1] == "mcp__mem__a,mcp__mem__b"
    env = captured["extra"][0]
    assert env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1" and env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"


def test_claude_fails_loudly_when_an_installed_command_disappeared(monkeypatch, tmp_path):
    with pytest.raises(BridgeError, match="command is gone"):
        run_adapter(
            monkeypatch,
            {"mcp_servers": {"mem": {"command": str(tmp_path / "gone"), "args": [], "allowed_tools": ["a"]}}},
        )


def test_cli_install_list_and_remove(bridge, fake_server):
    runner = CliRunner()
    base = ["--home", str(bridge.home), "--project", "demo"]
    installed = runner.invoke(
        app,
        base + ["skill", "install", "mcp", "fakemem", "--command", sys.executable, "--arg", fake_server],
    )
    assert installed.exit_code == 0, installed.output
    assert json.loads(installed.output[installed.output.index("{"):])["name"] == "fakemem"
    listed = runner.invoke(app, base + ["mcp", "list"])
    assert "fakemem" in json.loads(listed.output)["installed"]
    assert runner.invoke(app, base + ["mcp", "remove", "fakemem"]).exit_code == 0
    assert runner.invoke(app, base + ["skill", "install", "mcp"]).exit_code != 0


def run_codex_adapter(monkeypatch, tmp_path, package):
    from pathlib import Path

    from ccc_mcp.adapters.agents.codex import CodexAdapter

    captured = {}

    def fake_run_process(argv, cwd, prompt, timeout, cancelled):
        captured["argv"] = argv
        report = json.dumps({"summary": "s", "next_action": "n", "findings": [], "risks": [],
                             "tests": [], "needs_revision": False, "simulated": False,
                             "context_updates": []})
        Path(argv[argv.index("--output-last-message") + 1]).write_text(report, encoding="utf-8")
        return "", ""

    monkeypatch.setattr("ccc_mcp.adapters.agents.codex.run_process", fake_run_process)
    monkeypatch.setattr("ccc_mcp.adapters.agents.codex.probe", lambda *a, **k: "codex")
    CodexAdapter().run({"role": "SA", **package}, "go", tmp_path, 30, lambda: False)
    return captured["argv"]


def test_codex_without_mcp_gets_no_server_overrides(monkeypatch, tmp_path):
    argv = run_codex_adapter(monkeypatch, tmp_path, {})
    assert not any(a.startswith("mcp_servers.") for a in argv)


def test_codex_with_mcp_waits_for_it_auto_approves_and_limits_tools(monkeypatch, tmp_path):
    binary = tmp_path / "srv"
    binary.write_text("x")
    argv = run_codex_adapter(
        monkeypatch,
        tmp_path,
        {"mcp_servers": {"mem": {"command": str(binary), "args": ["--x"], "allowed_tools": ["a", "b"]}}},
    )
    overrides = {a.split("=", 1)[0]: a.split("=", 1)[1] for a in argv if a.startswith("mcp_servers.")}
    assert json.loads(overrides["mcp_servers.mem.command"]) == str(binary)
    assert json.loads(overrides["mcp_servers.mem.args"]) == ["--x"]
    assert json.loads(overrides["mcp_servers.mem.enabled_tools"]) == ["a", "b"]
    # needed in practice: without these Codex starts the turn before a slow server is
    # up, and under `-a never` refuses every MCP call that needs approval.
    assert overrides["mcp_servers.mem.required"] == "true"
    assert json.loads(overrides["mcp_servers.mem.default_tools_approval_mode"]) == "approve"
    assert argv[-1] == "-" and "--ignore-user-config" in argv


def test_codex_fails_loudly_when_an_installed_command_disappeared(monkeypatch, tmp_path):
    with pytest.raises(BridgeError, match="command is gone"):
        run_codex_adapter(
            monkeypatch,
            tmp_path,
            {"mcp_servers": {"mem": {"command": str(tmp_path / "gone"), "args": [], "allowed_tools": ["a"]}}},
        )


def test_no_project_means_global_and_reaches_every_project(bridge, fake_server, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    bridge.register_project(str(other), "other", "second project")
    result = bridge.install_mcp_server(None, "fakemem", command=sys.executable, args=[fake_server])
    assert result["scope"] == "global"
    assert "every role of every project" in result["roles"]
    # no project settings were touched; both projects see it through the merge
    assert bridge.get_project_settings("demo")["mcp_servers"] == {}
    for project in ("demo", "other"):
        assert bridge.effective_mcp_servers(project)["fakemem"]["scope"] == "global"
    assert "fakemem" in json.loads((bridge.home / "mcp-servers.json").read_text())


def test_a_project_install_is_scoped_and_overrides_the_global_one(bridge, fake_server, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    bridge.register_project(str(other), "other", "second project")
    bridge.install_mcp_server(None, "fakemem", command=sys.executable, args=[fake_server])
    bridge.install_mcp_server(
        "demo", "fakemem", command=sys.executable, args=[fake_server], tools=["list_projects"]
    )
    mine = bridge.effective_mcp_servers("demo")["fakemem"]
    assert mine["scope"] == "project" and mine["allowed_tools"] == ["list_projects"]
    assert bridge.effective_mcp_servers("other")["fakemem"]["allowed_tools"] == [
        "list_projects", "delete_project"
    ]


def test_dispatch_package_carries_global_servers_too(bridge, human, fake_server):
    bridge.install_mcp_server(None, "fakemem", command=sys.executable, args=[fake_server])
    bridge.authorize_project_local("demo")
    task_id = bridge.create_task("demo", "Do a thing")["id"]
    dispatched = bridge.dispatch_agent(
        "demo", task_id, "auto", "SA", bridge.latest("demo")["version"], "Analyze", adapter="fake"
    )
    row = bridge.store.one("SELECT package FROM agent_executions WHERE id=?", (dispatched["execution_id"],))
    assert json.loads(row["package"])["mcp_servers"]["fakemem"]["scope"] == "global"


def test_remove_targets_the_scope_it_was_asked_for(bridge, fake_server):
    bridge.install_mcp_server(None, "fakemem", command=sys.executable, args=[fake_server])
    with pytest.raises(BridgeError, match="installed globally"):
        bridge.remove_mcp_server("demo", "fakemem")  # a project cannot remove a global one
    assert bridge.remove_mcp_server(None, "fakemem")["scope"] == "global"
    assert bridge.effective_mcp_servers("demo") == {}
    with pytest.raises(BridgeError, match="not installed globally"):
        bridge.remove_mcp_server(None, "fakemem")


def test_list_shapes_for_project_and_for_global(bridge, fake_server):
    bridge.install_mcp_server(None, "globalmem", command=sys.executable, args=[fake_server])
    bridge.install_mcp_server("demo", "fakemem", command=sys.executable, args=[fake_server])
    scoped = bridge.list_mcp_servers("demo")
    assert {n: v["scope"] for n, v in scoped["installed"].items()} == {
        "globalmem": "global", "fakemem": "project"
    }
    everything = bridge.list_mcp_servers()
    assert set(everything["global"]) == {"globalmem"}
    assert set(everything["projects"]["demo"]) == {"fakemem"}
    assert "projects" in bridge.list_mcp_servers("demo", all_projects=True)


def test_cli_scope_comes_only_from_an_explicit_project(bridge, fake_server, tmp_path, monkeypatch):
    runner = CliRunner()
    home = ["--home", str(bridge.home)]
    arguments = ["skill", "install", "mcp", "fakemem", "--command", sys.executable, "--arg", fake_server]
    # Even inside a registered project's directory, no --project still means global.
    monkeypatch.chdir(bridge.project("demo")["root"])
    installed = runner.invoke(app, home + arguments)
    assert installed.exit_code == 0, installed.output
    assert json.loads(installed.output[installed.output.index("{"):])["scope"] == "global"
    assert bridge.get_project_settings("demo")["mcp_servers"] == {}

    listed = json.loads(runner.invoke(app, home + ["mcp", "list"]).output)
    assert "fakemem" in listed["global"]
    scoped = json.loads(runner.invoke(app, home + ["--project", "demo", "mcp", "list"]).output)
    assert scoped["installed"]["fakemem"]["scope"] == "global"

    assert runner.invoke(app, home + ["--project", "demo", "mcp", "remove", "fakemem"]).exit_code != 0
    assert runner.invoke(app, home + ["mcp", "remove", "fakemem"]).exit_code == 0


def test_bootstrap_tells_chatgpt_about_installed_mcp_and_how_to_reach_it(bridge, fake_server):
    empty = bridge.bootstrap_project("demo")["installed_mcp"]
    assert empty["servers"] == {}
    assert "skill install mcp" in empty["how_to_use"] and "cannot install" in empty["how_to_use"]
    bridge.install_mcp_server("demo", "fakemem", command=sys.executable, args=[fake_server], tools=["list_projects"])
    hint = bridge.bootstrap_project("demo")["installed_mcp"]
    assert hint["servers"]["fakemem"] == {"scope": "project", "enabled_tools": ["list_projects"]}
    assert "call_installed_mcp_tool" in hint["how_to_use"] and "NOT separate tools" in hint["how_to_use"]
    bridge.install_mcp_server(None, "globalmem", command=sys.executable, args=[fake_server])
    assert bridge.bootstrap_project("demo")["installed_mcp"]["servers"]["globalmem"]["scope"] == "global"


def test_a_failed_handshake_reports_what_the_server_printed(tmp_path):
    """A launcher that cannot fetch its binary says so on stderr; the install error must show it
    instead of a bare "unhandled errors in a TaskGroup"."""
    import sys

    from ccc_mcp.infra.errors import BridgeError

    script = tmp_path / "launcher.py"
    script.write_text(
        "import sys\nprint('tool: download failed (certificate verify failed)', file=sys.stderr)\n"
        "sys.exit(1)\n",
        encoding="utf-8",
    )
    with pytest.raises(BridgeError) as caught:
        mcp_servers.probe_tools(sys.executable, [str(script)], timeout=20)
    assert "certificate verify failed" in str(caught.value)


def test_codex_runs_once_without_a_helper_that_cannot_start(monkeypatch, tmp_path):
    """Codex refuses to begin at all when a required server does not come up; the step still happens."""
    from pathlib import Path

    from ccc_mcp.adapters.agents.codex import CodexAdapter
    from ccc_mcp.infra.errors import AgentProcessError

    helper = tmp_path / "helper"
    helper.write_text("#!/bin/sh\n")
    spec = {"command": str(helper), "args": [], "allowed_tools": ["look"]}
    runs, recorded = [], []
    down = ("Error: thread/start failed: Fatal error: required MCP servers failed to initialize: "
            "codebase-memory-mcp: handshaking with MCP server failed: connection closed (code -32603)")

    def fake(argv, cwd, prompt, timeout, cancelled):
        runs.append([a for a in argv if a.startswith("mcp_servers.")])
        if any(a.startswith("mcp_servers.codebase-memory-mcp.") for a in argv):
            raise AgentProcessError(1, "", down)
        report = json.dumps({"summary": "done", "next_action": "n", "findings": [], "risks": [], "tests": [],
                             "needs_revision": False, "simulated": False, "context_updates": []})
        Path(argv[argv.index("--output-last-message") + 1]).write_text(report, encoding="utf-8")
        return "", ""

    monkeypatch.setattr("ccc_mcp.adapters.agents.codex.run_process", fake)
    monkeypatch.setattr("ccc_mcp.adapters.agents.codex.probe", lambda *a, **k: "codex")
    adapter = CodexAdapter()
    adapter.on_prompt = recorded.append
    report = adapter.run({"role": "SA", "language": "zh-TW", "mcp_servers": {
        "codebase-memory-mcp": spec, "other": spec}}, "go", tmp_path, 30, lambda: False)

    assert len(runs) == 2 and len(recorded) == 1
    assert runs[1] and all(a.startswith("mcp_servers.other.") for a in runs[1])    # the other one is kept
    assert "codebase-memory-mcp 這次啟動失敗" in report["summary"] and report["summary"].endswith("done")

    # any other failure is not retried
    runs.clear()
    down = "Error: not signed in"
    with pytest.raises(AgentProcessError):
        adapter.run({"role": "SA", "mcp_servers": {"codebase-memory-mcp": spec}}, "go", tmp_path, 30, lambda: False)
    assert len(runs) == 1


def registry_answer(name, kind="npm", identifier="fake-mem", version="1.0.0", **package):
    return {"server": {"name": name, "description": "Remembers things", "packages": [
        {"registryType": kind, "identifier": identifier, "version": version, "transport": {"type": "stdio"},
         **package}]}}


def test_the_registry_search_offers_only_what_can_be_run_here():
    from ccc_mcp.adapters import mcp_catalog

    answer = {"servers": [
        {"server": {"name": "a/remote", "remotes": [{"type": "streamable-http", "url": "https://x"}]}},
        registry_answer("io.github.someone/mcp", environmentVariables=[{"name": "KEY", "isRequired": True}]),
        registry_answer("a/sneaky", identifier="--registry=https://evil"),
        registry_answer("a/files", packageArguments=[{"type": "positional", "valueHint": "folder", "isRequired": True},
                                                     {"type": "named", "name": "port", "value": "8089"}]),
    ]}
    found = {item["registry_name"]: item for item in mcp_catalog.search("files", lambda q: answer)}

    assert [name for name, item in found.items() if item["ok"]] == ["a/files"]
    assert found["io.github.someone/mcp"]["name"] == "someone-mcp" and "environment" in found["io.github.someone/mcp"]["why"]
    assert [a["label"] for a in found["a/files"]["arguments"]] == ["folder"]
    with pytest.raises(BridgeError):
        mcp_catalog.command_for("/tmp", found["a/files"], [])            # the folder was not filled in
    with pytest.raises(BridgeError):
        mcp_catalog.find("a/gone", lambda q: answer)


def test_an_npm_server_is_started_with_npx_at_the_version_the_registry_names(tmp_path, monkeypatch):
    from ccc_mcp.adapters import mcp_catalog

    monkeypatch.setattr(mcp_catalog.shutil, "which", lambda name: f"/usr/bin/{name}")
    item = mcp_catalog.find("a/files", lambda q: {"servers": [registry_answer(
        "a/files", identifier="@x/files", packageArguments=[{"type": "positional", "isRequired": True}])]})
    assert mcp_catalog.command_for(tmp_path, item, [" /data "]) == ("/usr/bin/npx", ["-y", "@x/files@1.0.0", "/data"])


def test_a_skill_that_is_only_writing_can_be_shared_with_chatgpt_and_one_with_programs_cannot(tmp_path):
    from ccc_mcp.adapters.skills import available_skills, share_skill, text_only

    home, words, tool = tmp_path / "home", tmp_path / "words", tmp_path / "tool"
    for folder in (words, tool / "scripts"):
        folder.mkdir(parents=True)
    (words / "SKILL.md").write_text("---\nname: tidy\n---\nKeep it small.\n", encoding="utf-8")
    (tool / "SKILL.md").write_text("---\nname: deck\n---\nRun scripts/make.py\n", encoding="utf-8")
    (tool / "scripts" / "make.py").write_text("print(1)\n", encoding="utf-8")

    assert text_only(words) and not text_only(tool)
    with pytest.raises(BridgeError):
        share_skill(home, tool, True)
    share_skill(home, words, True)
    assert [s["content"] for s in available_skills(home)] == ["Keep it small."]     # what ChatGPT reads
    kept = home / "skills" / "tidy" / "SKILL.md"
    kept.write_text("edited by hand", encoding="utf-8")
    with pytest.raises(BridgeError):
        share_skill(home, words, False)                                             # never deletes another text
    kept.write_bytes((words / "SKILL.md").read_bytes())
    share_skill(home, words, False)
    assert available_skills(home) == []


def test_the_most_starred_server_of_its_own_publisher_comes_first():
    from ccc_mcp.adapters import mcp_catalog

    def entry(name, repo):
        answer = registry_answer(name)
        answer["server"]["repository"] = {"url": repo}
        return answer

    answer = {"servers": [
        entry("io.github.small/tool", "https://github.com/small/tool"),
        entry("io.github.stranger/copy", "https://github.com/famous/tool"),      # points at someone else's repository
        entry("com.famous/tool", "https://github.com/famous/tool.git"),
        {"server": {"name": "a/remote", "remotes": [{}]}},
    ]}
    stars = {"small/tool": 5, "famous/tool": 90000}
    found = mcp_catalog.search("tool", lambda q: answer, lambda repos: stars)

    assert [i["registry_name"] for i in found] == [
        "com.famous/tool", "io.github.small/tool", "io.github.stranger/copy", "a/remote"]
    assert found[0]["stars"] == 90000 and found[0]["own_repo"] and not found[2]["own_repo"]
    # with no answer from GitHub the registry's own order stays
    assert [i["stars"] for i in mcp_catalog.search("tool", lambda q: answer, lambda repos: {})] == [None] * 4


def test_a_skill_is_judged_by_its_files_and_by_what_its_guide_tells_the_reader_to_run(tmp_path):
    from ccc_mcp.adapters.skills import asks_for_commands, text_only

    (tmp_path / "SKILL.md").write_text("Use Chart.js for slides. Keep functions short.\n", encoding="utf-8")
    assert text_only(tmp_path) and not asks_for_commands(tmp_path)
    for said in ("python3 .claude/skills/x/scripts/search.py \"a\"", "```bash\nls\n```", "Run npx some-tool"):
        (tmp_path / "SKILL.md").write_text(said + "\n", encoding="utf-8")
        assert asks_for_commands(tmp_path), said
    (tmp_path / "convert").write_text("#!/usr/bin/env python\n", encoding="utf-8")     # a program with no ending
    assert not text_only(tmp_path)


def test_local_delivery_cli_permissions_only_apply_to_writable_roles(monkeypatch, tmp_path):
    for role, writable in [("RD", True), ("SA", False), ("REVIEW", False)]:
        package = {"role": role, "local_tools": True}
        args = run_adapter(monkeypatch, package)["argv"]
        assert ("Bash" in args[args.index("--tools") + 1]) == writable
        assert ("--safe-mode" not in args) == writable
        codex = run_codex_adapter(monkeypatch, tmp_path, package)
        assert ("sandbox_workspace_write.network_access=true" in codex) == writable
