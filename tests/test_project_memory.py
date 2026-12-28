"""The person reads and changes the project's shared memory on a page; every change is a new version of theirs."""

from pathlib import Path

import pytest
from conftest import dispatch

from ccc_mcp.infra.errors import BridgeError, PermissionDenied, VersionConflict


def test_a_change_becomes_a_new_version_the_ai_reads_and_the_built_in_rule_stays(bridge, human):
    before = bridge.project_memory("demo")
    assert before["rules"][0]["locked"] is True and before["busy"] is None

    after = bridge.save_project_memory("demo", before["version"], {
        "next_action": "先看 README", "questions": ["要不要支援 Windows？"],
        "rules": [{"text": "畫面文字一律用白話中文。"}]})              # the built-in one was not sent back

    assert after["version"] == before["version"] + 1 and after["next_action"] == "先看 README"
    assert [rule["locked"] for rule in after["rules"]] == [True, False]
    assert after["rules"][0]["text"] == before["rules"][0]["text"]
    assert after["history"][0]["by"] == "operator" and after["history"][0]["why"] == "Edited in the console"
    written = Path(bridge.project("demo")["root"]) / ".memowagon" / "CONTEXT.md"
    assert "畫面文字一律用白話中文" in written.read_text(encoding="utf-8")

    # their own rule can be rewritten and then removed; the built-in one cannot
    own = after["rules"][1]
    changed = bridge.save_project_memory("demo", after["version"], {"rules": [{"id": own["id"], "text": "改過了"}]})
    assert [rule["text"] for rule in changed["rules"]][1] == "改過了"
    assert [r["id"] for r in bridge.save_project_memory("demo", changed["version"], {"rules": []})["rules"]] == [
        "RULE-COMMENTS"]


def test_an_outdated_page_an_empty_text_and_other_fields_are_refused(bridge, human):
    version = bridge.project_memory("demo")["version"]
    bridge.save_project_memory("demo", version, {"summary": "第一次"})
    with pytest.raises(VersionConflict):
        bridge.save_project_memory("demo", version, {"summary": "舊頁面"})
    for changes in ({"summary": "  "}, {"purpose": "x"}, {}, {"rules": [{"text": ""}]}):
        with pytest.raises(BridgeError):
            bridge.save_project_memory("demo", version + 1, changes)


def test_nothing_is_changed_under_a_step_that_is_working(bridge, human, monkeypatch):
    monkeypatch.setattr(bridge, "spawn_worker", lambda *args: None)
    bridge.create_task("demo", "look around")
    dispatch(bridge, "SA")
    memory = bridge.project_memory("demo")
    assert memory["busy"]["task_id"] == "TASK-0001"
    with pytest.raises(PermissionDenied):
        bridge.save_project_memory("demo", memory["version"], {"summary": "太早了"})


def test_what_each_task_saved_is_listed_and_read_in_plain_parts(bridge, human):
    from ccc_mcp.worker import run_execution

    bridge.create_task("demo", "look around")
    run_execution(bridge, dispatch(bridge, "SA")["execution_id"])

    task = bridge.project_memory("demo")["tasks"][0]
    assert task["id"] == "TASK-0001" and "REQUIREMENT.md" in task["documents"] and "SA-REPORT.md" in task["documents"]
    bridge.store.execute("UPDATE tasks SET acceptance=? WHERE id='TASK-0001'", ('["it can be read"]',))
    assert bridge.shared_document("demo", "REQUIREMENT.md", "TASK-0001")["parts"][-1]["text"] == "• it can be read"
    report = bridge.shared_document("demo", "SA-REPORT.md", "TASK-0001")
    assert report["by"] and [part["title"] for part in report["parts"]][0] == "Summary"
    assert not report["parts"][0]["text"].startswith("{")
    assert bridge.shared_document("demo", "")["parts"][0]["text"].startswith("#")      # the handoff
    for name in ("../CONTEXT.md", "executions/x.md", "nothing.md"):
        with pytest.raises(BridgeError):
            bridge.shared_document("demo", name, "TASK-0001")


def test_a_new_project_writes_in_the_language_the_console_is_used_in(bridge, tmp_path):
    assert bridge.console_language() == "zh-TW"
    bridge.set_console_language("en")
    created = bridge.create_project("english-demo")
    assert bridge.get_project_settings(created["id"])["language"] == "en"
    kept = bridge.create_project("pinned-demo", language="zh-TW")         # said outright: not changed
    assert bridge.get_project_settings(kept["id"])["language"] == "zh-TW"
    with pytest.raises(BridgeError):
        bridge.set_console_language("fr")
