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
