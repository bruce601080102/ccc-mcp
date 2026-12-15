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
    path.write_bytes(b"xyz")
    assert hints(root, "check run_handler")["recheck_from_source"] == ["handler.py"]
