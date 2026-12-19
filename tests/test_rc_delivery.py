"""Regression cases for the automatic path and the evidence that allows it to finish."""

import json
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from ccc_mcp.adapters.agents.base import dispatch_payload
from ccc_mcp.adapters.skills import visual_guides
from ccc_mcp.adapters.usage import CodexUsage
from ccc_mcp.core.focused import verified
from ccc_mcp.core.visual_delivery import inspected, visual_check
from ccc_mcp.infra.tool_evidence import inventory, observe

REQUEST = "Only edit totals.py to implement function totals(items). Return the sum."
TEST = ["python", "checks.py"]


@pytest.mark.parametrize("text,selection,command,focused", [
    (REQUEST, "auto", TEST, True),
    ("實作 util.go 的 average(xs)，只改該檔，保留函式簽名", "auto", ["go", "test", "./..."], True),
    (REQUEST, "fixed", TEST, False),
    (REQUEST, "pm", TEST, False),
    (REQUEST, "auto", None, False),
    (REQUEST + " Also edit counts.js", "auto", TEST, False),
    (REQUEST + " This affects payment permissions", "auto", TEST, False),
    (REQUEST + " Needs independent review", "auto", TEST, False),
])
def test_pinned_auto_task_scope(bridge, human, text, selection, command, focused):
    bridge.authorize_project_local("demo")
    bridge.configure_workflow("demo", "standard")
    bridge.configure_workflow_selection("demo", selection)
    if command:
        bridge.configure_test_command("demo", command)
    task = bridge.create_task("demo", text)
    flow = bridge._task_flow("demo", task["id"], include_legacy=True)
    assert bool(flow.get("focused_file")) == focused
    assert [s["role"] for s in flow["steps"]][:2] == (["RD", "REVIEW"] if focused else ["SA", "SD"])


def test_only_unambiguous_verified_work_can_finish_without_a_reviewer():
    flow = dict(focused_file="totals.py", focused_test=TEST)
    report = dict(summary="Done", risks=[], findings=[])
    result = dict(report=report, changed_files=["totals.py"])
    evidence = dict(command=TEST, executed_by_host=True, passed=True, stdout="15 checks passed")
    assert verified(flow, result, evidence)
    for issue in (dict(risks=["uncertain"]), dict(findings=["wrong"]), dict(needs_revision=True), dict(simulated=True)):
        assert not verified(flow, dict(result, report=report | issue), evidence)
    for problem in (dict(command=["true"]), dict(stdout="success"), dict(stdout="1 passed, 1 skipped"),
                    dict(stdout="10 passed, 1 deselected"), dict(stdout="15 passed, failures: 1"),
                    dict(stdout="--- SKIP: TestExample\nok  pkg  0.02s"), dict(interrupted=True),
                    dict(no_tests_collected=True), dict(executed_by_host=False), dict(passed=False)):
        assert not verified(flow, result, evidence | problem)
    assert not verified(flow, dict(result, comment_check={"ok": False}), evidence)
    assert not verified(flow, dict(result, line_ending_only_files=["other.py"]), evidence)
    assert not verified(flow, dict(result, untracked_files=["other.py"]), evidence)


def test_deduplication_does_not_change_the_audit_record_or_drop_extra_feedback():
    package = {"content": {"task": {"requirement": REQUEST}, "approved_plan": {"content": REQUEST},
                           "reports": {"REQUIREMENT.md": REQUEST + " Keep cents", "SD-REPORT.md": "use decimal"},
                           "invariants": ["no floats"], "shared_context": {"invariants": ["no floats"]}}}
    before = json.dumps(package)
    wire = json.dumps(dispatch_payload(package, "Follow plan\nRequirement:\n" + REQUEST))
    for value in (REQUEST, "no floats", "Keep cents", "use decimal", "Follow plan"):
        assert wire.count(value) == 1
    assert json.dumps(package) == before


def test_optional_ui_guide_is_progressive_but_required_text_is_exact(tmp_path):
    folder = tmp_path / "skills" / "ui-ux-pro-max"
    folder.mkdir(parents=True)
    body = "## Query Contract\n### Step 2: Generate\npython3 scripts/search.py\n## Example Workflow\n" + "example" * 900
    (folder / "SKILL.md").write_text(body, encoding="utf-8")
    guide, = visual_guides(tmp_path, [(folder.name,)])
    assert guide["excerpt"] and "search.py" in guide["content"] and "example" not in guide["content"]
    assert visual_guides(tmp_path, [], folder.name)[0]["content"] == body


def test_script_evidence_needs_success_for_the_supplied_path():
    guide = dict(id="demo", content="instructions", path="/private/demo")
    proof = inventory({"content": {"available_skills": [guide]}})
    pending = {}
    cmd = "python3 -B /private/demo/scripts/search.py"
    for command, status in [(cmd, 1), ("echo " + cmd, 0), (cmd.replace("private", "other"), 0)]:
        observe(proof, dict(type="item.completed", item=dict(type="command_execution", command=command,
                status="completed", exit_code=status)), pending)
    assert not proof.get("skill_scripts")
    observe(proof, dict(type="assistant", message={"content": [
        dict(type="tool_use", name="Bash", id="one", input={"command": cmd})]}), pending)
    assert not proof.get("skill_scripts")
    observe(proof, dict(type="user", message={"content": [
        dict(type="tool_result", tool_use_id="one", content="output", is_error=False)]}), pending)
    assert proof["skill_scripts"] == ["demo/search.py"] and "private" not in str(proof)


def test_usage_only_counts_completed_native_events():
    meter = CodexUsage()
    usage = dict(input_tokens=32, cached_input_tokens=20, output_tokens=3)
    meter.feed(dict(type="item.completed", usage=usage))
    meter.feed(dict(type="turn.completed", usage=dict(usage, cached_input_tokens=50)))
    assert meter.turn is None
    meter.feed(dict(type="turn.completed", usage=usage))
    assert meter.turn == {"input": 32, "cached": 20, "output": 3}


def test_each_visual_stage_needs_fresh_views(tmp_path):
    note = "VISUAL_UI: 1440x900 390x844 tested focus, selection and reset"
    def row(phase, views):
        return dict(phase_id=phase, role="RD", views=views, summary=note, id=phase)
    rows = [row("a", 2), row("a", 0), row("b", 2)]
    bridge = SimpleNamespace(store=SimpleNamespace(all=lambda *_: rows, one=lambda *_: None))
    checks = visual_check(bridge, dict(project_id="x", goal_id="y", id="z"),
                          dict(phases=[dict(id=k, title="Build a website") for k in "ab"]), tmp_path)
    assert [bool(c["evidence"]) for c in checks] == [False, True]
    assert not inspected("ui", note + "\nVISUAL_DOCUMENT: 2 Read the entire file", 2, [], tmp_path)
    assert not inspected("ui", note.replace("tested", "not tested"), 2, [], tmp_path)
    with ZipFile(tmp_path / "demo.xlsx", "w") as book:
        for i in (1, 2):
            book.writestr(f"xl/worksheets/sheet{i}.xml", "test")
    assert not inspected("document", "VISUAL_DOCUMENT: 1 Read the headings", 1, ["demo.xlsx"], tmp_path)


def test_new_projects_detect_scope_without_resetting_an_explicit_workflow(bridge, human):
    bridge.apply_new_project_workflow("demo")
    assert bridge.get_project_settings("demo")["workflow_selection"] == "auto"
    bridge.configure_workflow_selection("demo", "fixed")
    bridge.apply_new_project_workflow("demo")
    assert bridge.get_project_settings("demo")["workflow_selection"] == "fixed"


def test_requested_native_chart_needs_an_embedded_workbook(tmp_path):
    args = ("slides", "VISUAL_SLIDES: 1 labels match source data", 1, ["deck.pptx"], tmp_path)
    with ZipFile(tmp_path / "deck.pptx", "w") as deck:
        deck.writestr("ppt/slides/slide1.xml", "slide")
        deck.writestr("ppt/charts/chart1.xml", "chart")
    assert inspected(*args, "不用原生圖表")
    assert not inspected(*args, "原生形狀、字體與圖表")
    with ZipFile(tmp_path / "deck.pptx", "a") as deck:
        deck.writestr("ppt/embeddings/data.xlsx", "data")
    assert inspected(*args, "Use an editable bar chart")


def test_piped_skill_command_is_a_mention_until_a_direct_call_succeeds():
    guide = dict(id="ui-ux-pro-max", content="instructions", path="/private/demo")
    proof = inventory({"content": {"available_skills": [guide]}})
    cmd = "python3 -I /private/demo/scripts/search.py"
    for suffix in (" | head", ""):
        observe(proof, dict(type="item.completed", item=dict(type="command_execution", command=cmd + suffix,
                status="completed", exit_code=0)), {})
        assert bool(proof.get("script_mentions")) == bool(suffix)
        assert bool(proof.get("skill_scripts")) == (not suffix)
    assert "private" not in str(proof)


def test_new_project_routes_everyday_work_without_a_software_plan(bridge, human):
    bridge.apply_new_project_workflow("demo")
    bridge.authorize_project_local("demo")
    task = bridge.create_task("demo", "Plan a trip")
    flow = bridge._task_flow("demo", task["id"])
    assert flow["id"] == "life" and flow["selected_by"] == "auto"
    assert flow["steps"][0]["role"] != "SA"


def test_focused_prompt_retains_constraints_and_one_multiline_request():
    from ccc_mcp.infra.security import canonical

    text = REQUEST + '\nKeep "every" currency.'
    plan = "Requirement:\n" + text
    package = dict(focused_file="totals.py", content=dict(
        task=dict(requirement=text, acceptance=["preserve cents"]),
        approved_plan=dict(content=plan), reports={"APPROVED-PLAN.md": canonical({"content": plan})},
        shared_context={"invariants": ["preserve decimals"]},
        context_sync={"needs_pm_refinement": True, "pending_reports": ["question"]}))
    wire = canonical(dispatch_payload(package, plan))
    assert wire.count(REQUEST) == 1
    assert all(x in wire for x in ("preserve cents", "preserve decimals", "question"))
    assert package["content"]["approved_plan"]["content"] == plan


def test_only_clean_named_source_can_be_sent_with_a_focused_patch(tmp_path):
    from ccc_mcp.core.focused import current_source

    path = tmp_path / "totals.py"
    data = b"def f(): return 123"
    path.write_bytes(data)
    package = dict(target_agent="codex", focused_file=path.name)
    assert current_source(package, tmp_path, {path.name: data}) == data.decode()
    for change in (dict(token_budget=100), dict(read_only=True), dict(target_agent="claude"),
                   dict(mcp_servers={"required": {}}), dict(focused_file="../totals.py")):
        assert current_source(package | change, tmp_path, {path.name: data}) is None
    assert current_source(package, tmp_path, {}) is None
    assert current_source(package, tmp_path, {path.name: b"old"}) is None
    for blob in (b"x" * 4097, b"\xff", b"password = 'example1234567890'"):
        path.write_bytes(blob)
        assert current_source(package, tmp_path, {path.name: blob}) is None


def test_scoped_report_preserves_every_issue_in_the_normal_gate():
    from ccc_mcp.adapters.agents.claude import FocusedReport

    report = FocusedReport(summary="done", next_action="check", needs_revision=False, simulated=False,
                           defects_affecting_delivery=["bug"], unresolved_risks_needing_review=["ambiguous"])
    assert report.model_dump()["findings"] == ["bug"]
    assert report.model_dump()["risks"] == ["ambiguous"]


def test_visual_delegation_does_not_assign_two_renderers():
    from ccc_mcp.core.visual_delivery import brief

    for target in ("ui", "slides", "word"):
        normal, external = brief([target]), brief([target], external=True)
        assert "VISUAL_" in normal and "VISUAL_" not in external
        assert "assigned externally" in external and "headless renderer" not in external
    assert "schedule" in brief(["ui"], "設計工作坊場次網頁")
    assert "schedule" not in brief(["ui"], "設計資料儀表板")


def test_repeat_benchmark_separates_platforms_and_keeps_failed_costs():
    from benchmarks.compare_runs import compare

    row = dict(task="work", revision="rev", model="model high", checks="suite", environment="os-a",
               trial="1", passed="1", seconds="2", input="8", cached="5", output="1", launches="1",
               interventions="0", request_sha256="a" * 64, prompt_sha256="b" * 64)
    pair = [dict(row, route=route) for route in ("direct", "ccc")]
    for field in ("request_sha256", "prompt_sha256", "environment"):
        with pytest.raises(ValueError):
            compare([pair[0], pair[1] | {field: "c" * 64}], same_prompt=True)
    with pytest.raises(ValueError):
        compare([{k: v for k, v in r.items() if k != "prompt_sha256"} for r in pair], same_prompt=True)
    rows = pair + [dict(r, trial="2") for r in pair]
    assert compare(rows, same_prompt=True)["groups"][0]["repeated_success_within_target"]
    rows[-1].update(passed="0", input="90")
    data = compare(rows + [dict(r, environment="os-b") for r in pair], same_prompt=True)
    assert data["ccc"]["all_trials"]["tokens"] == 109 and data["ccc"]["matched_successes"]["tokens"] == 18
    assert len(data["groups"]) == 2 and not any(g["repeated_success_within_target"] for g in data["groups"])


def test_report_verifies_and_includes_only_used_prompts():
    from hashlib import sha256

    from benchmarks.compare_runs import compare

    originals = {sha256(t.encode()).hexdigest(): t for t in ("需求\r\n", "開發", "複審", "無關")}
    request, first, review, other = originals
    row = dict(task="work", revision="rev", model="model high", checks="suite", environment="os-a",
               trial="1", passed="1", seconds="2", input="8", cached="5", output="1", launches="1",
               interventions="0", request_sha256=request, prompt_sha256=first, route="direct")
    pair = [row, dict(row, route="ccc", launches="2", followup_sha256=review)]
    result = compare(pair, same_prompt=True, originals=originals)
    assert result["prompts"] == {request: "需求\r\n", first: "開發", review: "複審"}
    assert result["prompt_runs"][1]["calls"] == [first, review]
    for bad in [dict(pair[1], followup_sha256=""), dict(pair[1], prompt_sha256=other)]:
        with pytest.raises(ValueError):
            compare([row, bad], same_prompt=True, originals=originals)
    with pytest.raises(ValueError):
        compare(pair, originals=originals | {request: "需求\n"})
    assert compare([dict(row, prompt_sha256=other), pair[1]], originals=originals)["prompt_scope"] == "request"
