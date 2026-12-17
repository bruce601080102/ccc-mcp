import json

from ccc_mcp.adapters.agents.claude import result_output
from ccc_mcp.core.phase_repair import repeated_failure
from ccc_mcp.infra.telemetry import audit_scope, record_output
from ccc_mcp.infra.tool_evidence import confirmed, inventory


def test_cli_evidence_distinguishes_configured_failed_and_successful():
    resources = inventory({"mcp_servers": {"memory": {}}, "content": {"available_skills": [
        {"id": "guide", "content": "private"}, {"id": "cut", "content": ""}]}})
    assert resources["included"] == ["guide"] and resources["omitted"] == ["cut"]
    assert not confirmed(resources, "memory")
    with audit_scope({"resources": resources}):
        stream = json.dumps({"type": "item.completed", "item": {
            "type": "mcp_tool_call", "server": "memory", "tool": "lookup",
            "status": "completed", "result": {"isError": True, "content": "private"}}})
        record_output("codex", stream)
        record_output("codex", stream)
        assert resources["calls"][0]["count"] == 1
        assert not confirmed(resources, "memory")
        result_output('\n'.join(json.dumps(row) for row in [
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "1", "name": "mcp__memory__lookup", "input": "private"}]}},
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "1", "content": "private"}]}},
            {"type": "result"}]))
    assert confirmed(resources, "memory")
    assert "private" not in json.dumps(resources)


def test_oscillation_and_stagnation_require_failure_evidence():
    rows = [{"status": "FAILED", "evidence": {"kind": "host_test_failed", "signature": "same",
             "failing_lines": ["A"], "tree": tree}} for tree in "ABA"]
    assert repeated_failure(rows, False)
    rows[-1]["evidence"]["tree"] = "C"
    assert repeated_failure(rows, True) and not repeated_failure(rows, False)
    rows[-1]["evidence"]["signature"] = "new"
    assert not repeated_failure(rows, True)


def test_a_late_or_empty_call_does_not_meet_a_required_tool_check():
    from ccc_mcp.infra.tool_evidence import observe

    evidence = inventory({"mcp_servers": {"memory": {}}})
    evidence["required"] = {"mcp": "memory"}
    item = {"type": "mcp_tool_call", "server": "memory", "tool": "lookup", "status": "completed"}
    observe(evidence, {"type": "item.completed", "item": {**item, "result": {"content": []}}}, {})
    assert not confirmed(evidence, "memory")
    observe(evidence, {"type": "item.started", "item": {"type": "file_change"}}, {})
    observe(evidence, {"type": "item.completed", "item": item}, {})
    assert evidence["edit_before_call"] and not confirmed(evidence, "memory")


def test_code_index_revalidates_locations_before_reuse(tmp_path, monkeypatch):
    import hashlib
    import sqlite3
    from pathlib import Path

    from ccc_mcp.adapters.code_index import hints

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    root = tmp_path / "project"
    root.mkdir()
    name = root.resolve().as_posix().strip("/").replace("/", "-").replace(":", "")
    db = tmp_path / ".cache" / "codebase-memory-mcp" / (name + ".db")
    db.parent.mkdir(parents=True)
    path = root / "handler.py"
    path.write_bytes(b"abc")
    con = sqlite3.connect(db)
    try:
        con.executescript("CREATE TABLE projects(name,root_path,indexed_at);"
                          "CREATE TABLE file_hashes(project,rel_path,sha256);"
                          "CREATE TABLE nodes(project,name,file_path,start_line,label);")
        con.execute("INSERT INTO projects VALUES(?,?,'today')", (name, str(root.resolve())))
        con.execute("INSERT INTO file_hashes VALUES(?,'handler.py',?)", (name, hashlib.sha256(b"abc").hexdigest()))
        con.execute("INSERT INTO nodes VALUES(?,'run_handler','handler.py',1,'Method')", (name,))
        con.commit()
    finally:
        con.close()
    assert hints(root, "check run_handler")["verified_in_project"][0]["line"] == 1
    assert hints(root, "修正錯字", preview=True)["indexed_at"] == "today"
    path.write_bytes(b"xyz")
    assert hints(root, "check run_handler")["recheck_from_source"] == ["handler.py"]


def test_mcp_needs_content_beyond_metadata_and_a_project_list():
    from ccc_mcp.infra.tool_evidence import observe

    server = "codebase-memory"
    evidence = inventory({"mcp_servers": {server: {}}})
    item = {"type": "mcp_tool_call", "server": server, "status": "completed"}

    def codex(tool, result):
        observe(evidence, {"type": "item.completed", "item": {**item, "tool": tool, "result": result}}, {})

    for result in (None, {}, {"content": [{"type": "text", "text": " \n "}]}, {"structuredContent": {}}):
        codex("search_graph", result)
    codex("list_projects", {"content": "private"})
    assert not confirmed(evidence, server)
    assert evidence["calls"][-1]["state"] == "inventory"
    pending = {}
    for content in (None, "", [{"type": "text", "text": "   "}]):
        observe(evidence, {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "1", "name": "mcp__codebase-memory__search_graph"}]}}, pending)
        observe(evidence, {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "1", "content": content}]}}, pending)
        assert not confirmed(evidence, server)
    codex("search_graph", {"content": [], "structuredContent": {"hits": ["private"]}})
    assert confirmed(evidence, server)
    assert "private" not in json.dumps(evidence)


def test_recorded_codex_edit_start_precedes_mcp_even_when_it_finishes_later():
    def event(kind, item):
        return json.dumps({"type": "item." + kind, "item": item})

    edit = {"type": "file_change"}
    query = {"type": "mcp_tool_call", "server": "memory", "tool": "lookup",
             "status": "completed", "result": {"content": "found"}}
    for late in (True, False):
        resources = inventory({"mcp_servers": {"memory": {}}})
        resources["required"] = {"mcp": "memory"}
        events = [event("started", edit), event("completed", query)]
        if not late:
            events.reverse()
        with audit_scope({"resources": resources}):
            record_output("codex", "\n".join([*events, event("completed", edit)]))
        assert confirmed(resources, "memory") is not late
        assert resources["calls"][0]["count"] == 1


def test_only_complete_pytest_summaries_can_be_compared():
    from ccc_mcp.core.goal_repair import comparable_pytest_run

    test = {"executed_by_host": True, "returncode": 1, "command": ["pytest"],
            "stdout": "FAILED tests/test_example.py::test_a - AssertionError\n=== 1 failed, 5 passed in 0.21s ==="}
    assert comparable_pytest_run(test) == {"failed": 1, "total": 6}
    for change in ({"truncated": True}, {"interrupted": True}, {"executed_by_host": False},
                   {"stdout": "2 failed in 0.21s"}, {"stdout": "FAILED a\n1 failed, 3 skipped in 0.21s"}):
        assert comparable_pytest_run({**test, **change}) is None


def test_retry_checks_pending_usage_before_launch_and_resets_the_required_call(bridge, human, tmp_path):
    import sys

    import pytest

    from ccc_mcp.adapters.agents.base import run_process
    from ccc_mcp.core.phase_runner import BudgetExhausted
    from ccc_mcp.infra.telemetry import invocation_counts

    events = "\n".join(json.dumps(row) for row in [
        {"type": "item.completed", "item": {"type": "mcp_tool_call", "server": "memory", "tool": "lookup",
                                             "status": "completed", "result": {"content": "private"}}},
        {"type": "turn.completed", "usage": {"input_tokens": 80, "output_tokens": 20}}])

    def launch(stream):
        return run_process([sys.executable, "-c", "import sys; print(sys.argv[1])", stream],
                           tmp_path, "", 15, lambda: False)

    for limit in (100, 101):
        goal = bridge.create_goal("demo", f"Retry within {limit} tokens", token_limit=limit)
        resources = inventory({"mcp_servers": {"memory": {}}})
        resources["required"] = {"mcp": "memory"}
        audit = {"provider": "codex", "resources": resources}
        with audit_scope(audit, retry_check=bridge.retry_check("demo", goal["id"])):
            launch(events)
            assert confirmed(resources, "memory")
            if limit == 100:
                with pytest.raises(BudgetExhausted):
                    launch("{}")
                assert audit["cli_starts"] == 1
            else:
                launch(json.dumps({"type": "item.started", "item": {"type": "file_change"}}))
                assert not confirmed(resources, "memory") and resources["edit_before_call"]
                assert resources["previous_launches"][0]["calls"][0]["state"] == "ok"
                assert audit["cli_starts"] == 2 and invocation_counts(audit)[0]["total"] == 100
                assert "private" not in json.dumps(resources)
