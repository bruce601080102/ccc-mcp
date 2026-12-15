import json

import pytest

from ccc_mcp.core.flows import judge_gate
from ccc_mcp.core.phase_repair import PhaseRepairMixin
from ccc_mcp.core.platform_checks import foreign_check


@pytest.mark.parametrize(("host", "check"), [
    ("Darwin", "尚未在 Windows 實機驗證"),
    ("Linux", "Not tested on Windows"),
    ("Windows", "macOS verification unavailable"),
    ("Darwin", "Linux tests not run"),
])
def test_only_unavailable_native_checks_are_notes(monkeypatch, host, check):
    monkeypatch.setattr("platform.system", lambda: host)
    assert foreign_check(check)
    missing = "[major] " + check + " | evidence: unavailable"
    defect = "[blocker] Windows launcher drops arguments | evidence: app.py:1"
    report = {"needs_revision": True, "findings": [missing]}
    assert judge_gate("REVIEW", report, "normal")["verdict"] == "PASS"
    report["findings"].append(defect)
    gate = judge_gate("REVIEW", report, "normal")
    assert gate["verdict"] == "NEEDS_REVISION" and [i["claim"] for i in gate["blocking"]] == [defect]


def test_real_test_failure_never_becomes_a_pass(monkeypatch):
    monkeypatch.setattr("platform.system", lambda: "Linux")
    result = {"executed_by_host": True, "passed": False, "stderr": "No module named 'winreg'"}
    assert PhaseRepairMixin._classify(result, {}) == "platform_unavailable"
    assert not foreign_check("未在 Windows 實測，但程式會刪錯檔案")
    assert not foreign_check("Not tested on Linux")
    monkeypatch.setattr("platform.system", lambda: "Windows")
    assert PhaseRepairMixin._classify(result, {}) == "host_test_failed"


def test_security_keeps_missing_platform_checks_out_of_deductions(monkeypatch):
    from ccc_mcp.core.goal_security import GoalSecurityMixin

    monkeypatch.setattr("platform.system", lambda: "Darwin")
    review = GoalSecurityMixin()
    records = []
    monkeypatch.setattr(review, "_previous_security_items", lambda run: [])
    monkeypatch.setattr(review, "_goal_changed_files", lambda run: (["app.py"], None))
    monkeypatch.setattr(review, "_event_now", lambda run, kind, detail: records.append(detail), raising=False)
    monkeypatch.setattr(review, "_security_report_read", lambda *args: None)
    lines = ["[critical] 尚未在 Windows 實機驗證 | file: app.py", "[check] Not tested on Linux"]
    for expected in (None, 90):
        review._record_security_review({"id": "g"}, "tree", {
            "id": "e", "result": json.dumps({"report": {"findings": lines}})})
        assert records[-1]["score"] == expected
        assert len(records[-1]["pending_checks"]) == 2
        lines.append("[medium] Windows launcher drops arguments | file: app.py")
