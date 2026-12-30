"""What a turn used and what is left of the plan, read from what the CLIs themselves report."""

import json
from datetime import UTC, datetime

import pytest
from phase_support import drive_goal, make_ready_goal, scripted_test
from starlette.testclient import TestClient

from ccc_mcp.adapters import usage
from ccc_mcp.interfaces.web import create_app

START = 1_900_000_000.0


def stamp(seconds):
    return datetime.fromtimestamp(seconds, UTC).isoformat().replace("+00:00", "Z")


def count(at, total_in, total_out, last_in, last_out, used=None):
    limits = None if used is None else {
        "plan_type": "plus",
        "primary": {"used_percent": used[0], "window_minutes": 300, "resets_at": 1_900_010_000},
        "secondary": {"used_percent": used[1], "window_minutes": 10080, "resets_at": 1_900_500_000}}
    return {"timestamp": stamp(at), "type": "event_msg", "payload": {
        "type": "token_count", "rate_limits": limits, "info": {
            "total_token_usage": {"input_tokens": total_in, "cached_input_tokens": total_in // 2,
                                  "output_tokens": total_out},
            "last_token_usage": {"input_tokens": last_in, "output_tokens": last_out},
            "model_context_window": 400_000}}}


@pytest.fixture
def codex(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    folder = tmp_path / "sessions" / "2030" / "03" / "17"
    folder.mkdir(parents=True)

    def write(thread, *records):
        path = folder / f"rollout-2030-03-17T10-00-00-{thread}.jsonl"
        path.write_text("".join(json.dumps(item) + "\n" for item in records))
        return path

    return write


def test_a_codex_turn_is_counted_from_where_the_turn_began(codex):
    codex("thread-1",
          count(START - 100, 1000, 50, 1000, 50, (1, 40)),            # an earlier turn of the same chat
          {"timestamp": stamp(START + 1), "type": "event_msg", "payload": {"type": "agent_message"}},
          count(START + 5, 31_000, 250, 30_000, 200, (3, 41)),
          count(START + 9, 61_000, 400, 30_000, 150, (4, 42)))

    got = usage.codex_turn("thread-1", START)

    assert got["turn"] == {"input": 60_000, "cached": 30_000, "output": 350}
    assert got["context"] == {"used": 30_150, "window": 400_000}
    five, week = got["quota"]["windows"]
    assert (five["kind"], five["used_percent"], five["resets_at"]) == ("five_hour", 4, 1_900_010_000)
    assert (week["kind"], week["used_percent"]) == ("weekly", 42) and got["quota"]["plan"] == "plus"


def test_the_newest_codex_record_gives_the_quota_even_before_a_chat_message(codex):
    older = codex("thread-old", count(START - 5000, 10, 1, 10, 1, (90, 90)))
    newer = codex("thread-new", count(START, 10, 1, 10, 1, (12, 70)), count(START + 1, 20, 2, 10, 1))
    import os
    os.utime(older, (START - 5000, START - 5000))
    os.utime(newer, (START, START))

    got = usage.codex_quota()

    assert [w["used_percent"] for w in got["windows"]] == [12, 70] and got["captured_at"] == START


def test_a_missing_or_unreadable_codex_record_is_simply_unknown(codex):
    codex("thread-bad", {"timestamp": "never", "payload": {"type": "token_count", "info": "nonsense"}})

    assert usage.codex_turn("thread-bad", START) is None
    assert usage.codex_turn("no-such-thread", START) is None
    assert usage.codex_turn("../../etc/passwd", START) is None
    assert usage.codex_quota() is None


def test_claude_reports_its_tokens_and_when_it_resets_but_no_percentage():
    seen = usage.ClaudeUsage()
    for item in (
        {"type": "system", "subtype": "init"},
        {"type": "assistant", "message": {"usage": {"input_tokens": 100, "cache_read_input_tokens": 900,
                                                    "output_tokens": 20}, "content": []}},
        {"type": "assistant", "message": {"usage": {"input_tokens": 10, "cache_read_input_tokens": 2000,
                                                    "cache_creation_input_tokens": 30, "output_tokens": 40},
                                          "content": []}},
        {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "resetsAt": 1_900_010_000,
                                                         "rateLimitType": "five_hour"}},
        {"type": "result", "usage": {"input_tokens": 110, "cache_read_input_tokens": 2900,
                                     "cache_creation_input_tokens": 30, "output_tokens": 60},
         "modelUsage": {"claude-x": {"contextWindow": 200_000}}},
    ):
        seen.feed(json.dumps(item))
    seen.feed("not json")

    got = seen.result(START)

    assert got["turn"] == {"input": 3040, "cached": 2900, "output": 60}
    assert got["context"] == {"used": 2080, "window": 200_000}, "the last call is what fills the conversation"
    assert got["quota"]["windows"] == [{"kind": "five_hour", "used_percent": None, "resets_at": 1_900_010_000,
                                        "status": "allowed"}]
    assert usage.ClaudeUsage().result(START) is None


def used(uncached, cached, visible, reasoning):
    return json.dumps({"invocation": {"usage": {"canonical": {"fields": {
        "input_uncached": uncached, "cache_read": cached, "cache_write": 0,
        "output_visible": visible, "reasoning": reasoning}}}}})


def test_a_goal_says_what_its_steps_used_and_what_is_left(bridge, human, codex, tmp_path, monkeypatch):
    bridge.planning_adapter_default = bridge.phase_adapter_default = bridge.goal_adapter_default = "fake"
    bridge.spawn_phase_worker = lambda run_id: None
    bridge.spawn_goal_worker = lambda run_id: None
    codex("thread-new", count(START, 10, 1, 10, 1, (12, 70)))
    goal = make_ready_goal(bridge, scripted_test(tmp_path, ["pass"]), phases=1)
    run = bridge.start_goal_run("demo", goal["id"], adapter="fake")
    drive_goal(bridge, run["id"])
    steps = [row["id"] for row in bridge.store.all("SELECT id FROM agent_executions ORDER BY created")]
    assert len(steps) >= 3
    bridge.store.execute("UPDATE agent_executions SET result=?", (used(100, 900, 40, 10),))
    bridge.store.execute("UPDATE agent_executions SET result=? WHERE id=?", ('{"report": {}}', steps[0]))

    got = bridge.goal_run_usage("demo", run["id"])

    counted = len(steps) - 1
    assert got["spent"] == {"steps": counted, "without": 1, "input": 1000 * counted, "cached": 900 * counted,
                            "output": 50 * counted}
    ran = {row["agent"] for row in bridge.store.all("SELECT agent FROM agent_executions")}
    assert got["tools"] == sorted(ran & {"codex", "claude"}), "the tools this goal's steps really ran on"
    assert [w["used_percent"] for w in got["quota"]["codex"]["windows"]] == [12, 70]
    assert got["quota"]["claude"] is None

    client = TestClient(create_app(bridge.home, token="t"))
    url = f"/api/projects/demo/goal-runs/{run['id']}/usage"
    assert client.get(url).status_code == 401
    assert client.get(url, headers={"X-CCC-UI-Token": "t"}).json()["spent"] == got["spent"]

    # A tool that reported nothing is "no figure", not a step that used 0
    empty = json.dumps({"invocation": {"usage": {"canonical": {"fields": {
        "input_uncached": None, "cache_read": None, "cache_write": None, "output_visible": None, "reasoning": None}}}}})
    bridge.store.execute("UPDATE agent_executions SET result=?", (empty,))
    nothing = bridge.goal_run_usage("demo", run["id"])["spent"]
    assert nothing == {"steps": 0, "without": len(steps), "input": 0, "cached": 0, "output": 0}


def test_claude_task_stream_keeps_quota_and_final_report_only():
    from ccc_mcp.adapters.agents.claude import result_output
    from ccc_mcp.infra.telemetry import audit_scope

    audit = {}
    end = '{"type":"result","structured_output":{"summary":"ok"}}'
    with audit_scope(audit):
        assert result_output('\n'.join([
            '{"type":"assistant","message":"private"}',
            '{"type":"rate_limit_event","rate_limit_info":{"rateLimitType":"five_hour","utilization":0.42}}',
            '{"type":"rate_limit_event","rate_limit_info":{"rateLimitType":"seven_day","status":"allowed"}}',
            end])) == end
    assert [w["used_percent"] for w in audit["quota"]["windows"]] == [42, None]
    assert "private" not in str(audit)
    assert result_output('{"result":"ok"}') == '{"result":"ok"}'


def test_console_reads_claude_plan_once_outside_projects_and_ignores_private_text(bridge, monkeypatch):
    import subprocess
    import time
    from pathlib import Path

    reset = int(time.time()) + 1800
    app = create_app(bridge.home, token="t")
    console = app.state.bridge
    calls = []

    def fake(argv, **kwargs):
        calls.append(argv)
        assert not list(Path(kwargs["cwd"]).iterdir())
        if argv[1:] == ["--version"]:
            return subprocess.CompletedProcess(argv, 0, b"2.1.352 (Claude Code)")
        assert argv[1:3] == ["-p", "/usage"] and "--no-session-persistence" in argv
        assert "--strict-mcp-config" in argv and argv[argv.index("--tools") + 1] == ""
        assert json.loads(argv[argv.index("--settings") + 1])["disableAllHooks"] is True
        limits = [{"kind": "session", "percent": 2, "resets_at": stamp(reset), "is_active": False},
                  {"kind": "weekly_all", "percent": 27, "resets_at": stamp(reset + 90000)},
                  {"kind": "weekly_sonnet", "percent": 97, "resets_at": stamp(reset + 90000)}]
        report = {"type": "assistant", "message": "private", "usage_report": {"rate_limits": {"limits": limits}}}
        return subprocess.CompletedProcess(argv, 0, json.dumps(report).encode() + b'\n{"type":"result","result":"private"}')

    monkeypatch.setattr("ccc_mcp.adapters.agents.base.native_executable", lambda name: "test-claude")
    monkeypatch.setattr(usage.subprocess, "run", fake)
    client = TestClient(app)
    assert client.get("/api/agent-usage").status_code == 401
    assert console.agent_usage()["claude"] is None and not calls
    for _ in range(2):
        response = client.get("/api/agent-usage", headers={"X-CCC-UI-Token": "t"})
        assert "private" not in response.text
        plan = response.json()["claude"]
        assert [(w["kind"], w["used_percent"]) for w in plan["windows"]] == [("five_hour", 2), ("weekly", 27)]
    assert len(calls) == 2
    assert console.agent_usage()["claude"] == plan
    status = {"kind": "five_hour", "captured_at": time.time() + 1, "status": "allowed", "resets_at": reset}
    assert console.claude_plan.merge({"windows": [status]})["windows"][0]["used_percent"] == 2
    status["status"] = "rejected"
    assert console.claude_plan.merge({"windows": [status]})["windows"][0] == status


def test_claude_plan_requires_valid_unexpired_structured_percentages():
    def parse(value, reset):
        row = {"kind": "session", "percent": value, "resets_at": reset}
        result = {"type": "assistant", "usage_report": {"rate_limits": {"limits": [row]}}}
        return usage._plan_windows("99% used\nnull\n" + json.dumps(result), START)

    assert parse(0, stamp(START + 1))["five_hour"]["used_percent"] == 0
    for value in (True, "10", None, -1, 101, float("nan")):
        assert not parse(value, stamp(START + 1))
    for reset in ("", None, stamp(START), stamp(START - 1)):
        assert not parse(20, reset)


@pytest.mark.parametrize("version", [b"2.1.100 (Claude Code)", b"2.1.352 (Claude Code)"])
def test_old_or_unresponsive_claude_keeps_the_stream_status_without_retrying(monkeypatch, version):
    import subprocess

    calls = []

    def fake(argv, **kwargs):
        calls.append(argv[1])
        if argv[1] == "--version":
            return subprocess.CompletedProcess(argv, 0, version)
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

    monkeypatch.setattr("ccc_mcp.adapters.agents.base.native_executable", lambda name: "test-claude")
    monkeypatch.setattr(usage.subprocess, "run", fake)
    plan = usage.ClaudePlan()
    for _ in range(2):
        plan.refresh()
        status = {"kind": "five_hour", "status": "allowed", "used_percent": None, "captured_at": START}
        assert plan.merge({"windows": [status]})["windows"] == [status]
    assert calls == (["--version"] if b"100" in version else ["--version", "-p"])


def test_project_score_checks_existing_files_without_reading_contents(bridge):
    from pathlib import Path

    from ccc_mcp.adapters.git import git

    root = Path(bridge.project("demo")["root"])
    sub = root / "sub"
    sub.mkdir()
    (sub / "package.json").write_text("{}")
    (sub / ".env").write_text("private contents")
    git(root, "add", "-f", "sub/.env")
    client = TestClient(create_app(bridge.home, token="t"))
    url = "/api/projects/demo/security-score"
    assert client.get(url).status_code in (401, 403)
    result = client.get(url, headers={"X-CCC-UI-Token": "t"}).json()
    assert "private contents" not in str(result)
    assert result["score"] <= 40
    (sub / "package-lock.json").write_text("{}")
    assert bridge.project_security_score("demo")["score"] == result["score"] + 15


def test_resumed_codex_session_beats_new_folders_and_later_non_quota_writes(codex):
    import os

    for i in range(usage._RECENT_FILES + 1):
        recent = codex(f"today-{i}", count(START, 5, 2, 5, 2, (12, 65)))
        os.utime(recent, (START + i, START + i))
    other = count(START + 101, 3, 1, 3, 1, (55, 90))
    other["payload"]["rate_limits"]["limit_id"] = "another-model"
    source = codex("ongoing", count(START + 100, 1, 1, 1, 1, (25, 71)), other)
    resumed = source.parent.parent / "14" / source.name
    resumed.parent.mkdir()
    source.rename(resumed)
    os.utime(resumed, (START + 101, START + 101))
    os.utime(recent, (START + 102, START + 102))
    result = usage.codex_quota()
    assert result["captured_at"] == START + 100
    assert [100 - w["used_percent"] for w in result["windows"]] == [75, 29]
    assert usage.codex_turn("ongoing", START)["quota"] == result


def test_claude_refresh_preserves_a_recent_measurement_until_reset_or_recovery(monkeypatch):
    import subprocess
    from types import SimpleNamespace

    now = START
    percent = 19

    def fake(argv, **kwargs):
        if argv[1] == "--version":
            return SimpleNamespace(stdout=b"2.1.352 (Claude Code)")
        if percent is None:
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        rows = [{"kind": k, "percent": percent, "resets_at": stamp(START + s)}
                for k, s in [("session", 380), ("weekly_all", 60000)]]
        return SimpleNamespace(stdout=json.dumps({"type": "assistant", "usage_report": {
            "rate_limits": {"limits": rows}}}).encode())

    monkeypatch.setattr(usage, "time", SimpleNamespace(time=lambda: now, monotonic=lambda: now))
    monkeypatch.setattr("ccc_mcp.adapters.agents.base.native_executable", lambda name: "test-claude")
    monkeypatch.setattr(usage.subprocess, "run", fake)
    plan = usage.ClaudePlan()
    plan.refresh()
    percent = None
    now += 301
    plan.refresh()
    plan.refresh()
    stale = plan.merge(None)["windows"]
    assert all(w["stale"] and w["captured_at"] == START and w["used_percent"] == 19 for w in stale)
    status = dict(kind="five_hour", status="allowed", captured_at=now, resets_at=START + 1234)
    assert plan.merge({"windows": [status]})["windows"][0] == status
    now += 80
    assert [w["kind"] for w in plan.merge(None)["windows"]] == ["weekly"]
    now += 220
    assert plan.merge(None) is None
    percent = 30
    plan.refresh()
    assert plan.merge(None)["windows"][0]["used_percent"] == 30


def test_codex_call_trace_excludes_prior_quota_replays(codex):
    records = [count(START + offset, total, 10, 2000, 10)
               for offset, total in [(-4, 2000), (1, 2000), (2, 4000), (3, 4000), (4, 6000)]]
    for entry in records:
        entry["payload"]["info"]["last_token_usage"]["cached_input_tokens"] = 1300
    codex("thread-sample", *records)
    trace = usage.CodexUsage().trace
    assert usage.codex_turn("thread-sample", START, trace) == usage.codex_turn("thread-sample", START)
    assert [row["pct"] for row in trace.report()["calls"]] == [65, 65]
