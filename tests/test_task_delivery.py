"""Exercise the host paths without using an installed model, guide or application."""
from pathlib import Path
from zipfile import ZipFile

import pytest

from ccc_mcp.adapters.skills import nested_guides
from ccc_mcp.core import delivery
from ccc_mcp.core.goal_plan import normalize_proposal_ids
from ccc_mcp.core.output_checks import has_python_tests, inspect_outputs, outputs, script_check
from ccc_mcp.core.phase_runner import phase_requirement
from ccc_mcp.core.visual_delivery import phase_kinds
from ccc_mcp.worker import run_execution


def test_proposal_ids_reserve_real_ids_and_rebind_edges():
    plan = {"phases": [{"id": "前置", "depends_on": [], "acceptance": [{"id": "檢查"}]},
                       {"id": "P1", "depends_on": ["前置"], "acceptance": [{"id": "C1"}]}],
            "final_acceptance": [{"id": "完成"}]}
    normalize_proposal_ids(plan)
    first, second = plan["phases"]
    assert first["id"] == "P2" and second["depends_on"] == ["P2"]
    assert [c["id"] for c in first["acceptance"] + second["acceptance"] + plan["final_acceptance"]] == [
        "C2", "C1", "C3"]
    for other, dependency in [("前置", "前置"), ("P2", "P1")]:
        first["id"], second["id"], second["depends_on"] = "前置", other, [dependency]
        normalize_proposal_ids(plan)
        assert first["id"] == "前置" and second["depends_on"] == [dependency]


@pytest.mark.parametrize("phrase", ["命令列查詢介面", "命令行的操作界面", "函式介面", "模組公開介面", "CLI 介面"])
def test_technical_interface_preserves_mixed_ui(phrase):
    phase = {"title": "新增" + phrase, "scope": "維持相容", "outputs": ["tool.py"]}
    assert phase_kinds(phase) == []
    assert phase_kinds({**phase, "scope": "另製作登入頁，保留桌面介面"}) == ["ui"]


def test_named_checks_are_local_and_unambiguous(tmp_path):
    for name in ("verify_data.py", "test.py", "contest.py"):
        (tmp_path / name).touch()
    assert script_check(tmp_path, "在此執行 python3 verify_data.py。") == ["python", "verify_data.py"]
    for instruction in ("do not run python test.py", "python test.py --delete", "python ../test.py",
                        "python test.py。python verify_data.py", "python contest.py", "不要執行 python test.py"):
        assert not script_check(tmp_path, instruction)
    assert not has_python_tests(tmp_path / "other")
    (tmp_path / "other").mkdir()
    (tmp_path / "other/math_test.py").touch()
    assert has_python_tests(tmp_path / "other")


def test_explicit_artifacts_must_be_real(tmp_path):
    assert outputs("交付 report.html。不要改 old.html。參考 base.pdf。") == ["report.html"]
    assert outputs("out/demo.pptx", declared=True) == ["out/demo.pptx"]
    assert not outputs("export ../x.pdf")
    paths = ["report.html", "deck.pptx"]
    assert len(inspect_outputs(tmp_path, paths)) == 2
    (tmp_path / paths[0]).write_text("placeholder")
    (tmp_path / paths[1]).write_bytes(b"broken")
    assert len(inspect_outputs(tmp_path, paths)) == 2
    (tmp_path / paths[0]).write_text("<main>Title</main>")
    with ZipFile(tmp_path / paths[1], "w") as z:
        z.writestr("ppt/presentation.xml", "<presentation/>")
    assert len(inspect_outputs(tmp_path, paths)) == 1
    with ZipFile(tmp_path / paths[1], "a") as z:
        z.writestr("ppt/slides/slide1.xml", "<sld/>")
    assert not inspect_outputs(tmp_path, paths)


def test_project_guide_is_explicit_and_local(tmp_path):
    name = ".claude/skills/example/SKILL.md"
    path = tmp_path / name
    path.parent.mkdir(parents=True)
    path.write_text("Local instructions")
    assert not list(nested_guides(tmp_path, "use skills"))
    assert not list(nested_guides(tmp_path, ".agents/skills/example/SKILL.md"))
    item, = nested_guides(tmp_path, name)
    assert item["content"] == "Local instructions" and item["project_reference"]
    path.unlink()
    try:
        path.symlink_to(tmp_path / "outside")
    except OSError:
        pytest.skip("Creating file symlinks requires Windows Developer Mode or administrator privileges")
    (tmp_path / "outside").write_text("not allowed")
    assert not list(nested_guides(tmp_path, name))


@pytest.mark.parametrize("options,enabled", [({}, True), ({"local_tools": False}, False), ({"adapter": "fake"}, False)])
def test_local_grant_pinned_to_new_authorized_task(bridge, human, monkeypatch, options, enabled):
    bridge.authorize_project_local("demo")
    bridge.save_workflow("demo", ["RD"], name="Writer", select=True)
    monkeypatch.setattr(bridge, "_flow_start", lambda *args, **kwargs: {"id": "not-run"})
    task = bridge.start_project_request("demo", "Create a document", **options)["workstream"]["id"]
    assert delivery.task_enabled(bridge, "demo", task) is enabled
    monkeypatch.setattr(bridge, "task_root", lambda *_: Path("elsewhere"))
    assert not delivery.task_enabled(bridge, "demo", task)


def test_missing_file_is_sent_back_once_then_stops(bridge, human, monkeypatch):
    bridge.authorize_project_local("demo")
    bridge.save_workflow("demo", ["RD"], name="Builder", select=True)
    task = bridge.start_project_request("demo", "Deliver site.html", adapter="fake")["workstream"]["id"]
    calls = []

    def dispatch(*args, **kwargs):
        calls.append(kwargs["feedback"])
        return {"id": "retry"}

    monkeypatch.setattr(bridge, "_flow_dispatch", dispatch)
    source = bridge.store.one("SELECT id FROM agent_executions WHERE task_id=?", (task,))["id"]
    run_execution(bridge, source)
    pointer = dict(task_id=task, source_execution_id=source, adapter="real", fake_scenario="success")
    assert bridge._flow_advance("demo", pointer)["next_execution"]["id"] == "retry"
    assert "site.html" in calls[0]
    bridge.store.execute("UPDATE agent_executions SET instruction=? WHERE id=?", (calls[0], source))
    assert bridge._flow_advance("demo", pointer)["escalated"]
    assert len(calls) == 1


def test_failure_recovery_requires_actual_assertions():
    from ccc_mcp.core.output_checks import assertion_failure

    test = {"passed": False, "executed_by_host": True, "stderr": "AssertionError: expected 1"}
    assert "expected 1" in assertion_failure(test)
    for extra in ({"executed_by_host": False}, {"no_tests_collected": True}, {"passed": True},
                  {"timed_out": True}, {"runtime_blocked": True}, {"interrupted": True},
                  {"dependencies": {"installed": False}}, {"stderr": "ModuleNotFoundError"}):
        assert not assertion_failure({**test, **extra})


def test_structural_evidence_does_not_claim_functional_success(bridge, human, monkeypatch, tmp_path):
    from ccc_mcp.core.tasks import verification_summary

    bridge.authorize_project_local("demo")
    bridge.save_workflow("demo", ["RD"], name="Builder", select=True)
    task = bridge.start_project_request("demo", "Deliver view.html", adapter="fake")["workstream"]["id"]
    root = tmp_path / "site"
    root.mkdir()
    monkeypatch.setattr("ccc_mcp.adapters.test_runner._implementation_workspace", lambda *_: root)
    monkeypatch.setattr(bridge, "_only_documents_changed", lambda *_: False)
    source = bridge.store.one("SELECT id FROM agent_executions WHERE task_id=?", (task,))["id"]
    run_execution(bridge, source)
    (root / "view.html").write_text("<h1>Title</h1>")
    result = bridge.run_configured_test_command("demo", task)
    assert result["passed"] and result["structural_only"], result
    assert verification_summary({}, result, False, "en")["host_verification"] == "file_checked"
    assert "structural_only" in bridge.get_task_status("demo", task)["brief"]["tests"]


def test_explicit_source_file_is_a_precondition_not_test_evidence(bridge):
    from ccc_mcp.core.output_checks import expected

    task = bridge.create_task("demo", "第一階段先看 sample.py。接著新增 export.py，保留 app.py。不要建立 other.py。")
    assert expected(bridge, "demo", task["id"], include_sources=True) == ["export.py"]
    assert expected(bridge, "demo", task["id"]) == []


def test_phase_prompt_retains_original_constraints_with_scope():
    goal = {"id": "G", "title": "工作流程", "requirement": "送出後立即產生報表，不得另外確認。"}
    phase = {"id": "P1", "title": "送出", "scope": "送出與報表", "outputs": ["report.csv"]}
    prompt = phase_requirement(goal, phase)
    assert goal["requirement"] in prompt and "binding for this phase" in prompt
    assert "Other phases of the goal are out of scope" in prompt
    assert "- 送出後立即產生報表，不得另外確認" in prompt
    assert "actual resulting state" in prompt


def test_assertion_then_missing_output_cannot_loop(bridge, human, monkeypatch):
    bridge.authorize_project_local("demo")
    bridge.save_workflow("demo", ["RD"], name="Builder", select=True)
    task = bridge.start_project_request("demo", "Deliver site.html", adapter="fake")["workstream"]["id"]
    source = bridge.store.one("SELECT id FROM agent_executions WHERE task_id=?", (task,))["id"]
    run_execution(bridge, source)
    calls = []

    def dispatch(*args, **kwargs):
        calls.append(kwargs["feedback"])
        return {"id": "retry"}

    checks = iter([[], ["site.html (missing or empty)"]])
    monkeypatch.setattr("ccc_mcp.core.output_checks.inspect_outputs", lambda *_: next(checks))
    monkeypatch.setattr(bridge, "_flow_dispatch", dispatch)
    monkeypatch.setattr(bridge, "run_configured_test_command", lambda *_: {
        "executed_by_host": True, "passed": False, "command": ["python", "check.py"],
        "stderr": "AssertionError: missing title"})
    pointer = dict(task_id=task, source_execution_id=source, adapter="real", fake_scenario="success")
    assert bridge._flow_advance("demo", pointer)["next_execution"]["id"] == "retry"
    assert "missing title" in calls[0]
    bridge.store.execute("UPDATE agent_executions SET instruction=? WHERE id=?", (calls[0], source))
    assert bridge._flow_advance("demo", pointer)["escalated"]
    assert len(calls) == 1


def test_agent_skipping_its_own_run_does_not_cancel_host_verification(bridge, human, monkeypatch, tmp_path):
    import sys

    bridge.authorize_project_local("demo")
    bridge.save_workflow("demo", ["RD"], name="Builder", select=True)
    request = "實作總計，只改程式。驗收由主機跑 python3 check.py，不需要自行跑測試，不連網。"
    task = bridge.start_project_request("demo", request, adapter="fake")["workstream"]["id"]
    root = tmp_path / "runner"
    root.mkdir()
    (root / "check.py").write_text("print('host-checked')", encoding="utf8")
    monkeypatch.setattr("ccc_mcp.adapters.test_runner._implementation_workspace", lambda *_: root)
    monkeypatch.setattr(bridge, "_only_documents_changed", lambda *_: False)
    source = bridge.store.one("SELECT id FROM agent_executions WHERE task_id=?", (task,))["id"]
    run_execution(bridge, source)
    result = bridge.run_configured_test_command("demo", task)
    assert result["command"] == [sys.executable, "check.py"]
    assert result["executed_by_host"] and result["passed"] and "host-checked" in result["stdout"]
    for blocked in ("不要由主機跑 python3 check.py，不需要自行跑測試",
                    "由主機跑 python3 check.py，不需要自行跑測試，但不要執行",
                    "由主機跑 python3 check.py --extra，不需要自行跑測試",
                    "由主機跑 python3 check.py，不需要自行跑測試，禁止執行"):
        assert script_check(root, blocked) is None


def test_colloquial_deck_request_checks_the_archive_instead_of_empty_pytest(bridge, human, monkeypatch, tmp_path):
    bridge.authorize_project_local("demo")
    bridge.save_workflow("demo", ["RD"], name="Builder", select=True)
    request = "幫我們做一份 pptx 招生簡報 recruit.pptx，參考 sample.pptx。"
    assert outputs(request) == ["recruit.pptx"]
    assert not outputs("不要做一份 sample.pptx。做一個讀取 sample.pptx 的程式。")
    task = bridge.start_project_request("demo", request, adapter="fake")["workstream"]["id"]
    root = tmp_path / "deck"
    root.mkdir()
    monkeypatch.setattr("ccc_mcp.adapters.test_runner._implementation_workspace", lambda *_: root)
    source = bridge.store.one("SELECT id FROM agent_executions WHERE task_id=?", (task,))["id"]
    run_execution(bridge, source)
    path = root / "recruit.pptx"
    path.write_bytes(b"invalid")
    invalid = bridge.run_configured_test_command("demo", task)
    assert invalid.get("structural_only") and not invalid["passed"]
    with ZipFile(path, "w") as book:
        book.writestr("ppt/presentation.xml", "<presentation/>")
        book.writestr("ppt/slides/slide1.xml", "<sld/>")
    checked = bridge.run_configured_test_command("demo", task)
    assert checked["passed"] and checked["command"] == ["artifact-check", path.name]


@pytest.mark.parametrize("brief", [
    "做 3 頁 16:9 的簡報 deck.pptx，文字可編輯。",
    "做四頁的簡報 deck.pptx",
    "做一份交接簡報，檔名由你決定。",
])
def test_document_delivery_selects_file_validation_without_empty_pytest(bridge, human, monkeypatch, tmp_path, brief):
    bridge.authorize_project_local("demo")
    bridge.save_workflow("demo", ["RD"], name="Builder", select=True)
    task = bridge.start_project_request("demo", brief, adapter="fake")["workstream"]["id"]
    run_execution(bridge, bridge.store.one("SELECT id FROM agent_executions WHERE task_id=?", (task,))["id"])
    root = tmp_path / "only"
    root.mkdir()
    monkeypatch.setattr("ccc_mcp.adapters.test_runner._implementation_workspace", lambda *_: root)
    monkeypatch.setattr(bridge, "_single_task_changes", lambda *_: ["deck.pptx"])
    if "deck.pptx" in brief:
        assert outputs(brief) == ["deck.pptx"]
    (root / "deck.pptx").write_bytes(b"broken")
    report = bridge.run_configured_test_command("demo", task)
    assert report["command"] == ["artifact-check", "deck.pptx"]
    assert report["passed"] is False


def test_document_fallback_excludes_mixed_changes_fixtures_and_tools():
    from ccc_mcp.core.output_checks import delivered_documents

    assert delivered_documents(["report.pdf"], "需要 PDF 報告") == ["report.pdf"]
    assert not outputs("不要做 3 頁 deck.pptx，參考 existing.pdf")
    assert not delivered_documents([], "需要 PDF 報告")
    assert not delivered_documents(["report.pdf", "parse.py"], "需要 PDF 報告")
    assert not delivered_documents(["fixtures/report.pdf"], "需要 PDF 報告")
    assert not delivered_documents(["report.pdf"], "做一個解析 PDF 的程式")
    assert not delivered_documents(["report.pdf"], "做一份簡報")
    assert not delivered_documents(["report.pdf"], "請交付 another.pdf")
    assert not delivered_documents(["report.pdf"], "需要 PDF 和 Word 文件")


def test_numbered_slide_requests_get_both_visual_and_document_checks():
    from ccc_mcp.core.task_quality import guidance
    from ccc_mcp.core.visual_delivery import formats

    for request in ("做 4 頁投影簡報", "做兩頁投影片，後排也要看得清楚"):
        assert "slides" in formats(request)
        assert "distant viewers" in guidance("RD", requirement=request)
        assert "distant viewers" not in guidance("REVIEW", requirement=request)
    assert "distant viewers" not in guidance("RD", requirement="做 4 頁簡報給主管自行閱讀")


def test_single_task_skill_checks_effective_team_and_is_scoped_to_one_round(bridge, human):
    from test_visual_routing import guide

    from ccc_mcp.infra.errors import BridgeError

    bridge.authorize_project_local("demo")
    guide(bridge.home / "skills", "proof")
    bridge.configure_role("demo", "SD/RD", "chatgpt")
    with pytest.raises(BridgeError, match="local developer"):
        bridge.create_task("demo", "Update parser", required_skill="proof", workflow="classic")
    assert not bridge.list_tasks("demo")
    bridge.configure_role("demo", "SD/RD", "codex")
    task = bridge.create_task("demo", "Update parser", required_skill="proof", workflow="classic")["id"]
    assert bridge.get_task_status("demo", task)["brief"]["workflow"]["required_skill"] == "proof"
    other = bridge.create_task("demo", "Update help", new_stream=True, workflow="classic")["id"]
    assert bridge.get_task_status("demo", other)["brief"]["workflow"]["required_skill"] is None


@pytest.mark.parametrize("strip", ["empty", "excerpt", None])
def test_worker_checks_single_task_skill_before_editing(bridge, human, strip):
    import json

    from test_visual_routing import guide

    bridge.authorize_project_local("demo")
    bridge.configure_role("demo", "RD", "codex")
    bridge.save_workflow("demo", ["RD"], name="Writer", select=True)
    guide(bridge.home / "skills", "proof", "Do not truncate this.")
    result = bridge.start_project_request("demo", "Fix a typo", adapter="fake", required_skill="proof")
    key = result["workstream"]["id"]
    row = bridge.store.one("SELECT id,package FROM agent_executions WHERE task_id=?", (key,))
    if strip:
        package = json.loads(row["package"])
        if strip == "empty":
            package["content"]["available_skills"] = []
        else:
            package["content"]["available_skills"][0]["excerpt"] = True
        bridge.store.execute("UPDATE agent_executions SET package=? WHERE id=?", (json.dumps(package), row["id"]))
    run_execution(bridge, row["id"])
    saved = bridge.store.one("SELECT status,result,error FROM agent_executions WHERE id=?", (row["id"],))
    brief = bridge.get_task_status("demo", key)["brief"]
    if strip:
        assert saved["status"] == "FAILED" and "Required developer tools" in saved["error"]
        assert not brief["workflow"]["skill_deliveries"]
    else:
        assert saved["status"] == "SUCCEEDED", saved["error"]
        evidence = json.loads(saved["result"])["invocation"]["resources"]
        assert evidence["required"] == {"skill": "proof"} and evidence["included"] == ["proof"]
        assert brief["workflow"]["skill_deliveries"] == ["RD"]
