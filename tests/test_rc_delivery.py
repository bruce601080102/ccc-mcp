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


def test_selected_ui_guide_keeps_the_complete_method_and_checklist(tmp_path):
    folder = tmp_path / "skills" / "ui-ux-pro-max"
    folder.mkdir(parents=True)
    body = "## Query Contract\n### Step 2: Generate\npython3 scripts/search.py\n## Example Workflow\n" + "example" * 900
    (folder / "SKILL.md").write_text(body, encoding="utf-8")
    guide, = visual_guides(tmp_path, [(folder.name,)])
    assert guide["content"] == body and "excerpt" not in guide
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
                           scope_notes=["outside scope"], pending_host_checks=["check errors"],
                           defects_affecting_delivery=["bug"],
                           unresolved_risks_needing_review=["ambiguous"])
    assert report.model_dump()["summary"] == "done\noutside scope"
    assert report.model_dump()["next_action"] == "check\ncheck errors"
    assert "pending_host_checks" not in report.model_dump()
    assert "scope_notes" not in report.model_dump()
    assert report.model_dump()["findings"] == ["bug"]
    assert report.model_dump()["risks"] == ["ambiguous"]
    schema = FocusedReport.model_json_schema()["properties"]["unresolved_risks_needing_review"]
    assert schema["items"]["$ref"].endswith("/ReviewRisk")
    issue = {"requirement": "保留原檔", "evidence": "寫入會覆蓋原檔"}
    parsed = FocusedReport.model_validate(report.model_dump() | {"risks": [issue]})
    assert "保留原檔" in parsed.risks[0] and "會覆蓋原檔" in parsed.risks[0]


def test_visual_delegation_does_not_assign_two_renderers():
    from ccc_mcp.core.visual_delivery import brief

    for target in ("ui", "slides", "word"):
        normal, external = brief([target]), brief([target], external=True)
        assert "VISUAL_" in normal and "VISUAL_" not in external
        assert "assigned externally" in external and "headless renderer" not in external
    design = brief(["ui"], "設計有大幅主視覺的深色工作坊場次網頁")
    assert "No separate hero" not in design and "Do not default to a dark theme" not in design
    # Check creative choice and its selection criterion, independent of any fixed style.
    assert "compare two different compositions" in design
    assert "Pick the one that communicates the subject even without its logo" in design
    assert "keyboard access" in design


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

    from benchmarks.compare_runs import compare, compare_four_way

    originals = {sha256(t.encode()).hexdigest(): t for t in ("需求\r\n", "開發", "複審", "無關")}
    request, first, review, other = originals
    row = dict(task="work", revision="rev", model="model high", checks="suite", environment="os-a",
               trial="1", passed="1", seconds="2", input="8", cached="5", output="1", launches="1",
               interventions="0", request_sha256=request, prompt_sha256=first, route="direct")
    pair = [row, dict(row, route="ccc", launches="2", followup_sha256=review)]
    matrix = [dict(r, skill=mode) for mode in ("off", "on") for r in pair]
    assert compare_four_way(matrix, same_prompt=True, originals=originals)["on"]["both_passed"] == 1
    for bad in [matrix[:2], matrix[:-1], matrix + matrix[:1], matrix[:3] + [dict(matrix[3], model="other")],
                matrix[:2] + [dict(r, request_sha256=other) for r in matrix[2:]]]:
        with pytest.raises(ValueError):
            compare_four_way(bad, originals=originals)
    result = compare(pair, same_prompt=True, originals=originals)
    assert result["prompts"] == {request: "需求\r\n", first: "開發", review: "複審"}
    assert result["prompt_runs"][1]["calls"] == [first, review]
    for bad in [dict(pair[1], followup_sha256=""), dict(pair[1], prompt_sha256=other)]:
        with pytest.raises(ValueError):
            compare([row, bad], same_prompt=True, originals=originals)
    with pytest.raises(ValueError):
        compare(pair, originals=originals | {request: "需求\n"})
    assert compare([dict(row, prompt_sha256=other), pair[1]], originals=originals)["prompt_scope"] == "request"


def test_long_reference_keeps_methods_fences_and_full_explicit_guides():
    from ccc_mcp.core.guide_delivery import reference

    guide = dict(id="atlas", path="/skills/atlas", content=(
        "# Atlas\n## Instructions\n~~~python\n## Example\ncode()\n~~~\n"
        "### Nested\nKEEP\n## 列印\nPRINT-DETAILS\n## Appendix\n" + "detail " * 3000))
    selected = reference(guide, "製作可列印的海報")
    assert selected["excerpt"] and selected["content"].endswith("PRINT-DETAILS\n")
    assert "## Example\ncode()\n~~~\n### Nested\nKEEP" in selected["content"]
    assert "Appendix" in selected["content"] and "detail " not in selected["content"]
    assert reference(guide, "Use ATLAS") == guide
    for body in ("unstructured " * 2000, guide["content"].replace("~~~\n", "")):
        assert reference(dict(guide, content=body), "make it")["content"] == body


def test_claude_wire_separates_notes_before_review_without_dropping_risks():
    from ccc_mcp.adapters.agents.claude import FocusedReport

    schema = FocusedReport.model_json_schema()
    assert schema["required"][:3] == ["summary", "scope_notes", "pending_host_checks"]
    assert "unresolved_risks_needing_review" in schema["required"]
    assert "defects_affecting_delivery" in schema["required"]
    issue = dict(requirement="preserve history", evidence="deletes metadata", impact="records lost")
    result = FocusedReport(summary="edit", next_action="verify", needs_revision=False, simulated=False,
                           scope_notes=[], pending_host_checks=["tests"], defects_affecting_delivery=[],
                           unresolved_risks_needing_review=[issue])
    assert result.risks == ["preserve history · deletes metadata · records lost"]


def test_nested_hint_only_probes_named_ancestors(tmp_path):
    from ccc_mcp.core.delivery_runtime import nested_hint

    (tmp_path / "parent" / ".git").mkdir(parents=True)
    child = tmp_path / "parent" / "app"
    child.mkdir()
    (child / ".git").write_text("gitdir: ../x", encoding="utf-8")
    (tmp_path / "other" / ".git").mkdir(parents=True)
    (tmp_path / "node_modules" / ".git").mkdir(parents=True)
    hint = nested_hint(tmp_path, r"Open parent/app/a.py and parent\app\b.py")
    assert '["parent","parent/app"]' in hint and "other" not in hint and str(tmp_path) not in hint
    assert not nested_hint(tmp_path, "../other/file.py /other/file.py https://other/file.py node_modules/x")
    assert not nested_hint(tmp_path, "other and parent")


def test_optional_manual_does_not_expand_all_examples_under_prerequisites():
    from ccc_mcp.core.guide_delivery import reference

    body = ("# Field guide\n# Prerequisites\nCheck the version.\n"
            "## Workflow\nChoose a scale.\n### Calibration\nKEEP-METHOD\n"
            "## Example Workflow\n### Step 1\n" + ("unused specimen\n" * 530)
            + "### Safety\nKEEP-WARNING\n## Notes\nYou must keep this intact.\n"
              "## Checklist\nKEEP-CHECK\n")
    guide = dict(id="lens", path="/library/lens", content=body)
    result = reference(guide, "Create a diagram")
    assert result["excerpt"] and "unused specimen" not in result["content"]
    for item in ("Check the version.", "KEEP-METHOD", "KEEP-WARNING", "You must keep this intact.", "KEEP-CHECK"):
        assert item in result["content"]
    assert reference(guide, "Use lens to create a diagram") == guide


def test_visual_directions_contrast_structure_and_use_before_color():
    from ccc_mcp.core.visual_delivery import brief, preferences

    for target in ("slides", "ui", "graphic", "word"):
        prompt = brief([target], "New identity for a museum")
        assert "how the audience uses" in prompt and "material or process" in prompt
        assert "structure, imagery and rhythm" in prompt
    assert "design" not in preferences(["word"])[0]
    assert "design" in preferences(["graphic"])[0]


def test_visual_brief_links_recommendations_to_evidence_and_play_to_feedback():
    from ccc_mcp.core.visual_delivery import brief

    for external in (True, False):
        deck = brief(["slides"], "A transit proposal", external=external)
        game = brief(["ui"], "Build a rhythm game", external=external)
        assert "proposed change" in deck and "without inventing targets" in deck
        assert "transform the object in place" in game and "proposed change" not in game


def test_native_outline_offsets_include_frontmatter_blank_lines_and_ignore_fenced_headings(tmp_path, monkeypatch):
    from ccc_mcp.adapters import skills
    from ccc_mcp.core.guide_delivery import reference

    root = tmp_path / "native"
    monkeypatch.setattr(skills, "_provider_skill_roots", lambda: [("Codex", root)])
    folder = root / "lens"
    folder.mkdir(parents=True)
    body = ("---\nname: lens\n---\n\n# Field guide\n## Steps\n~~~\n## Not a heading\n~~~\n"
            "## Safety\n## Checks\n" + "long example " * 850)
    (folder / "SKILL.md").write_text(body, encoding="utf-8")
    guide, = visual_guides(tmp_path, [("lens",)], provider="codex")
    result = reference(guide, "Design a map")
    assert result["index_only"] and "5 Field guide | 6 Steps | 10 Safety | 11 Checks" in result["content"]
    assert "Not a heading" not in result["content"]
    assert reference(guide, "Use lens for the map") == guide


def test_goal_dispatch_folds_only_the_identical_phase_and_keeps_approval_and_evidence():
    from ccc_mcp.core.phase_repair import PhaseRepairMixin
    from ccc_mcp.core.phase_runner import phase_requirement

    goal = dict(id="G", title="Safety", requirement="Prepare a presentation on safe cycling")
    phase = dict(id="P", title="Cycling", scope="做簡報", outputs=["cycling.pptx"])
    task = phase_requirement(goal, phase, reader=True)
    original = PhaseRepairMixin().phase_requirement_text(goal, phase, reader=True)
    assert "assigned externally" in original and "headless renderer" not in original
    header = "Approved phase (fixed; the analyst's notes below cannot change it)\n\n"
    tail = "\n\nAcceptance criteria:\n- C1 preserve all labels\nAnalyst's notes: approved example"
    for changed in (False, True):
        plan = header + original + ("\nKeep units." if changed else "") + tail
        package = dict(content=dict(task=dict(requirement=task), approved_plan=dict(content=plan)))
        wire = dispatch_payload(package, "Build")["context_package"]["content"]
        sent = wire["approved_plan"]["content"]
        assert (sent == plan) == changed
        assert wire["task"]["requirement"] == original and sent.startswith(header) and sent.endswith(tail)
        assert package["content"]["approved_plan"]["content"] == plan


def test_approved_chart_does_not_displace_the_requested_artwork_in_dispatch():
    from ccc_mcp.core.visual_delivery import team_focus

    for role, expected in [("SA", "acceptance"), ("SD/RD", "editable parts"), ("REVIEW", "slide objects")]:
        focus = team_focus(role, ["slides"])
        package = {"role": role, "content": {"task": {"requirement": "畫出海岸潮汐變化"},
                   "approved_plan": {"content": "比較時段"}, "visual_focus": focus}}
        wire = dispatch_payload(package, "Follow the approved plan.")
        assert expected in wire["instruction"]
        assert json.dumps(wire).count(focus) == 1
        assert wire["context_package"]["content"]["approved_plan"]["content"] == "比較時段"
        assert package["content"]["visual_focus"] == focus


def test_team_claude_builder_handoff_requests_both_required_report_fields():
    package = {"role": "RD", "target_agent": "claude", "content": {"task": {"requirement": "Add a CLI"}}}
    wire = dispatch_payload(package, "Build")
    assert '"summary"' in wire["instruction"] and '"next_action"' in wire["instruction"]
    for role in ("SA", "SD"):
        assert '"next_action"' in dispatch_payload({**package, "role": role}, "Analyze")["instruction"]
    for other in ({"target_agent": "codex"}, {"report_schema": "clarification_request"}):
        assert dispatch_payload({**package, **other}, "Build")["instruction"] == "Build"


def test_dispatch_folds_only_verbatim_analyst_notes_and_keeps_risks():
    from ccc_mcp.infra.security import canonical

    doc = "一段含有換行與引號的長文件\n" * 14
    report = "# SA-REPORT.md\n\n" + canonical({"document": doc, "risks": ["仍須核對"], "needs_revision": True})
    for note in (doc, doc[:-2] + "不同"):
        package = {"content": {"task": {"requirement": "設計報表"},
                               "approved_plan": {"content": "核准的內容\n" + note},
                               "reports": {"SA-REPORT.md": report}}}
        content = dispatch_payload(package, "Implement")["context_package"]["content"]
        wire = json.loads(content["reports"]["SA-REPORT.md"].split("\n\n")[1])
        assert (wire["document"] == doc) == (note != doc)
        assert wire["risks"] == ["仍須核對"] and wire["needs_revision"]
        assert content["approved_plan"]["content"].endswith(note)
        assert package["content"]["reports"]["SA-REPORT.md"] == report


def test_bounded_multi_file_edit_combines_only_matching_automatic_roles(bridge, human):
    bridge.authorize_project_local("demo")
    for role in ("SD", "RD", "SD/RD"):
        bridge.configure_role("demo", role, "claude", "claude-haiku-5-5", "low")
    bridge.configure_workflow("demo", "standard")
    bridge.configure_workflow_selection("demo", "auto")
    bridge.configure_test_command("demo", TEST)
    request = "Fix parser.py and lexer.py. Preserve public interfaces. Run checks.py."
    task = bridge.create_task("demo", request)
    flow = bridge._task_flow("demo", task["id"])
    assert flow["id"] == "classic" and not flow["legacy"]
    assert [s["role"] for s in flow["steps"]] == ["SA", "SD/RD", "REVIEW"]
    assert flow["steps"][1]["runtime"]["model"] == "claude-haiku-5-5"
    assert bridge.get_project_settings("demo")["workflow"] == "standard"


@pytest.mark.parametrize("reason", ["visual", "design", "risk", "different", "fixed", "no_command"])
def test_combined_builder_respects_role_boundaries(reason):
    from ccc_mcp.core.flows import flow_definition
    from ccc_mcp.core.focused import candidate

    flow = dict(flow_definition("standard"), selected_by="fixed" if reason == "fixed" else "auto")
    team = {r: dict(provider="claude", model="claude-haiku-5-5", effort="low")
            for r in ("SA", "SD", "RD", "SD/RD", "REVIEW")}
    if reason == "different":
        team["SD"]["effort"] = "high"
    settings = dict(workflow="standard", roles=team, test_command=None if reason == "no_command" else TEST,
                    review_gate=dict(ar_strictness="normal"))
    extra = {"visual": "製作操作畫面", "design": "需要獨立設計", "risk": "部署到正式環境"}
    request = "修正 core.py 和 util.py，保持公開介面。"
    assert candidate(flow, request, [extra.get(reason, "")], settings) is flow


@pytest.mark.parametrize(("choice", "other_effort", "expected"), [
    ("auto", "low", "classic"), ("auto", "high", "standard"), ("standard", "low", "standard"),
])
def test_automatic_goal_preserves_separate_review_and_pinned_models(bridge, human, tmp_path, choice, other_effort, expected):
    bridge.authorize_project_local("demo")
    bridge.configure_workflow("demo", "standard")
    bridge.configure_test_command("demo", TEST)
    for name in ("parser.py", "lexer.py", "checks.py"):
        (tmp_path / "repository" / name).write_text("x=1", encoding="utf-8")
    tool = dict(provider="claude", model="claude-haiku-5-5", effort="low")
    team = {r: tool for r in ("SA", "SD/RD", "RD", "REVIEW")}
    team["SD"] = {**tool, "effort": other_effort}
    goal = bridge.start_goal_work("demo", "Fix parser.py and lexer.py offline. Preserve public interfaces. Run checks.py.",
                                  workflow=choice, chat_team=dict(delivery="team", planner=tool, roles=team))
    assert bridge._goal_workflow_choice("demo", goal) == expected
    assert bridge.selected_workflow_for_plans("demo") == "standard"
    flow = next(f for f in bridge.workflow_catalog("demo")["workflows"] if f["id"] == expected)
    assert flow["steps"][0]["role"] == "SA" and flow["steps"][-1]["role"] == "REVIEW"


@pytest.mark.parametrize(("signature", "extra", "expected"), [
    ("deploy(label, target)", "", "classic"),
    ("deploy(label, target)", " Then deploy the result.", "standard"),
    ("deploy(label, target)", " Call deploy(label, target).", "standard"),
    ("deploy(label, target)", " This requires security review.", "standard"),
    ("deploy(label, other)", "", "standard"),
    ("publish()", "", "standard"),
])
def test_offline_signature_must_match_a_declared_function_before_combining_roles(tmp_path, signature, extra, expected):
    from ccc_mcp.core.flows import flow_definition
    from ccc_mcp.core.focused import candidate

    flow = dict(flow_definition("standard"), selected_by="auto")
    roles = {r: dict(provider="claude", model="claude-haiku-5-5", effort="low")
             for r in ("SA", "SD", "RD", "SD/RD", "REVIEW")}
    settings = dict(workflow="standard", roles=roles, test_command=TEST, review_gate=dict(ar_strictness="normal"))
    (tmp_path / "moves.py").write_text("def deploy(label, target): return target", encoding="utf-8")
    (tmp_path / "units.py").write_text("x = 1", encoding="utf-8")
    text = "Fix moves.py and units.py offline. Preserve public interfaces including " + signature + "." + extra
    assert candidate(flow, text, [], settings) is flow
    assert candidate(flow, text, [], settings, root=tmp_path)["id"] == expected
    assert candidate(flow, text, ["push"], settings, root=tmp_path) is flow
