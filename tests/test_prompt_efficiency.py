"""Evidence, safety and cost boundaries of the compact dispatch path."""
import io
import json
import zipfile
from copy import deepcopy
from xml.etree import ElementTree as ET

import pytest

from benchmarks.compare_runs import compare
from ccc_mcp.adapters.agents.base import dispatch_payload
from ccc_mcp.core.context import sync_workflow
from ccc_mcp.core.guide_delivery import reference
from ccc_mcp.core.sheet_fit import fit
from ccc_mcp.core.visual_delivery import formats
from ccc_mcp.infra.security import canonical, digest


@pytest.mark.parametrize("role", ["SA", "SD", "RD", "SD/RD", "REVIEW", "QA"])
@pytest.mark.parametrize("folder", [".memowagon", ".ccc-mcp", ".agentbridge"])
def test_handoff_preserves_changes_and_pending_decisions(role, folder):
    body = "Required: handle partial rollback."
    ref = dict(path=f"{folder}/tasks/T1/Design.md", sha256=digest(body.encode()))
    keep = [dict(ref, sha256="changed"), dict(ref, page=4), dict(ref, path="project/Design.md")]
    sync = dict(context_version=2, needs_pm_refinement=False, pending_reports=[],
                workflow=sync_workflow("zh-TW"))
    task = dict(project_id="demo", id="T1", requirement="Keep public functions.", acceptance=["proof"])
    content = dict(task=task, reports={"Design.md": body}, context_sync=sync, required_skill="design")
    package = dict(role=role, task_id="T1", project_id="demo", language="zh-TW", context_version=2,
                   source_document_refs=[ref, *keep], content=content, estimated_tokens=100,
                   agent_settings={"effort": "low"}, token_budget=2000, git_revision="tag")
    original = deepcopy(package)
    out = dispatch_payload(package, "Work")["context_package"]
    assert package == original and out["source_document_refs"] == keep
    assert out["token_budget"] == 2000 and out["git_revision"] == "tag"
    assert "context_sync" not in out["content"] and "estimated_tokens" not in out
    assert out["content"]["reports"]["Design.md"] == body and out["content"]["required_skill"] == "design"
    assert out["content"]["task"]["acceptance"] == ["proof"]
    for change in (dict(budget_omitted=["review"]), dict(budget_exceeded=True), dict(role="CUSTOM"),
                   dict(content=dict(content, reports={"Design.md": "excerpt"}))):
        assert dispatch_payload(package | change, "Run")["context_package"]["source_document_refs"] == [ref, *keep]
    for change in (dict(pending_reports=["Review"]), dict(context_version=1), dict(workflow="Manual gate")):
        content["context_sync"] = sync | change
        assert dispatch_payload(package, "Run")["context_package"]["content"]["context_sync"] == sync | change


def test_optional_whole_manual_never_becomes_partial_instructions():
    guide = dict(id="publisher", path="/manual", content="# Guide\nRead entirely\n" +
                 "## Setup\n## Tools\n## Notes\n" + "example " * 3100)
    item = reference(guide, "Make a booklet")
    assert item["index_only"] and item["path"] == guide["path"] and "example" not in item["content"]
    assert reference(guide, "Use publisher") == guide
    local = dict(guide, project_reference=True)
    assert not reference(local, "Make a booklet").get("index_only")


def test_code_compatibility_is_not_a_visual_request():
    for text in ("修正 writer.py，保留介面。", "修改後端服務.go並維持公開介面", "函式保持原有介面不變",
                 "修改 parser.ts，沿用既有的公開介面及參數", "修正 library.py，保留原有公開介面與資料格式",
                 "實作命令列工具，交付工具和文件，不要另做網頁。", "產生 CSV，無需另外建立網頁"):
        assert not formats(text)
        assert "ui" in formats(text + "，並更新網頁表單")


def test_analysis_handoff_references_only_verbatim_approved_fields():
    summary = "Preserve the public contract. " * 8
    doc = "A second, independent finding. " * 6
    obj = dict(summary=summary, document=doc, risks=["new risk"], examples=["edge case"])
    report = "# SA-REPORT.md\n\n" + canonical(obj) + "\n"
    content = dict(task={"requirement": "Do the work"}, approved_plan={"content": "Plan\n" + summary + doc[:-7]},
                   reports={"SA-REPORT.md": report})
    payload = dispatch_payload(dict(role="RD", content=content), "Implement")
    sent = payload["context_package"]["content"]
    assert summary in sent["approved_plan"]["content"]
    wire = json.loads(sent["reports"]["SA-REPORT.md"].splitlines()[2])
    assert wire == {**obj, "summary": "[see content.approved_plan.content]"}
    assert content["reports"]["SA-REPORT.md"] == report


def test_strict_wins_require_same_trial_quality_cost_and_time():
    base = dict(task="data", revision="a", trial="1", checks="suite", model="same", passed="1", input="9",
                cached="3", output="2", seconds="4", launches="1", interventions="0")
    pair = [dict(base, route="direct"), dict(base, route="ccc", seconds="3", input="8")]
    second = [dict(row, trial="2") for row in pair]
    assert compare(pair + second)["groups"][0]["repeated_strict_win"]
    assisted = compare([pair[0] | dict(interventions="1"), pair[1]])
    assert assisted["strict_wins"] == 0 and assisted["direct"]["all_trials"]["interventions"] == 1
    for update in (dict(passed="0"), dict(seconds="4"), dict(input="9"), dict(interventions="1"),
                   dict(input="0", cached="0", output="0")):
        data = compare(pair + [second[0], second[1] | update])
        assert data["strict_wins"] == 1 and not data["groups"][0]["repeated_strict_win"]


def test_fit_new_workbook_preserves_cells_chart_and_page_layout():
    source = io.BytesIO()
    xml = b'<x:worksheet xmlns:x="urn:test"><x:sheetData/><x:pageSetup orientation="landscape" scale="95"/><x:drawing/></x:worksheet>'
    with zipfile.ZipFile(source, "w") as book:
        book.writestr("xl/worksheets/sheet1.xml", xml)
        book.writestr("xl/worksheets/sheet2.xml", '<worksheet><sheetPr/><sheetData><c v="42"/></sheetData><drawing/></worksheet>')
        book.writestr("xl/charts/chart1.xml", b"chart data")
    data = fit(source.getvalue())
    with zipfile.ZipFile(io.BytesIO(fit(data))) as book:
        assert book.read("xl/charts/chart1.xml") == b"chart data"
        for n in (1, 2):
            root = ET.fromstring(book.read(f"xl/worksheets/sheet{n}.xml"))
            assert root.find("{*}sheetPr/{*}pageSetUpPr").get("fitToPage") == "1"
            assert [e.tag.split("}")[-1] for e in root] == ["sheetPr", "sheetData", "pageSetup", "drawing"]
            assert root[2].get("fitToWidth") == root[2].get("fitToHeight") == "1"
            if n == 1:
                assert root[2].get("orientation") == "landscape" and "scale" not in root[2].attrib
            else:
                assert root[1][0].get("v") == "42"


def test_named_inputs_supply_metadata_but_no_contents_or_outside_paths(tmp_path):
    from ccc_mcp.core.delivery_runtime import local_files_hint

    (tmp_path / "records.csv").write_text("do-not-send", encoding="utf-8")
    result = local_files_hint(tmp_path, "離線轉 records.csv 到 summary.json。../outside.py .env.json credentials.json")
    assert "records.csv" in result and "summary.json" in result and "one local call" in result
    assert all(term not in result for term in ("do-not-send", "outside", ".env", "credentials"))
    assert not local_files_hint(tmp_path, "https://example.org/example.py ~/source.py")


def test_runtime_guide_tool_has_priority_over_an_optional_python_package(tmp_path, monkeypatch):
    import os

    from ccc_mcp.core import delivery_runtime as runtime

    monkeypatch.setattr(runtime.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(runtime, "_python_hint", lambda *args: "optional python package")
    node = tmp_path / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node"
    for file in [node / ("node.exe" if os.name == "nt" else "bin/node"),
                 node / "node_modules/@oai/artifact-tool/package.json"]:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.touch()
    common = dict(provider="claude", request="Print the workbook")
    assert "optional python package" in runtime.runtime_hint(["sheet"], **common)
    specific = runtime.runtime_hint(["sheet"], **common, skill_body="Use @oai/artifact-tool")
    assert "columnWidthPx" in specific and "optional python package" not in specific
    assert "sheet_fit" not in runtime.runtime_hint(["sheet"], provider="claude", skill_body="@oai/artifact-tool")


def test_partial_summary_and_amended_acceptance_are_not_folded():
    summary = "Follow signed customer decisions. " * 5
    clauses = ["Preserve every public interface and transaction boundary.", "Test both success and failure."]
    proposal = ("Approved phase (fixed)\n\nAcceptance criteria:\n- A: " + clauses[0] + "\n- B: " + clauses[1])
    data = dict(task={"requirement": "revise", "acceptance": clauses}, shared_context={"summary": summary},
                reports={"SD-REPORT.md": "Review\n" + summary}, approved_plan={"content": proposal})
    package = dict(content=data, role="RD", agent_settings={"provider": "claude", "approval": "manual"})
    sent = dispatch_payload(package, "Do it")["context_package"]
    assert sent["agent_settings"] == package["agent_settings"]
    assert "lines 2-2" in sent["content"]["shared_context"]["summary"]
    assert "Acceptance criteria" in sent["content"]["task"]["acceptance"][0]
    assert sent["content"]["approved_plan"]["content"] == proposal
    assert sent["content"]["reports"] == data["reports"]
    data["task"]["acceptance"] = list(reversed(clauses))
    data["shared_context"]["summary"] += "Revision"
    assert dispatch_payload(package, "Do it")["context_package"]["content"] == data


def test_pdf_geometry_ignores_underlines_and_unpainted_paths():
    from ccc_mcp.core.pdf_geometry import inspect_page

    class Page:
        @staticmethod
        def extract_text(visitor_text, visitor_operand_before):
            matrix = [2, 0, 0, 2, 6, 4]
            for line in ("An example", "text in two runs"):
                visitor_text(line, matrix, [1, 0, 0, 1, 10, 20], {}, 10)
            for start, end, y, op in [(0, 60, 19, b"S"), (5, 70, 25, b"S"), (5, 70, 24, b"n"),
                                       (5, 70, 26, b"f"), (15, 70, 22, b"S"), (3, 16, 23, b"S")]:
                visitor_operand_before(b"m", (start, y), matrix, [])
                visitor_operand_before(b"l", (end, y), matrix, [])
                visitor_operand_before(op, (), matrix, [])

    assert inspect_page(Page()) == {"crossings_x_baseline_rule_y": [(26, 44, 54)]}


def test_pdf_geometry_distinguishes_font_runs_from_stray_punctuation():
    from ccc_mcp.core.pdf_geometry import inspect_page

    class Page:
        @staticmethod
        def extract_text(visitor_text, visitor_operand_before):
            for value, y in [("顯示文字", 75), ("。", 75), ("！", 60)]:
                visitor_text(value, [1, 0, 0, 1, 0, 0], [1, 0, 0, 1, 20, y], {}, 12)

    assert inspect_page(Page()) == {"punctuation_only_y": [60]}


def test_input_encoding_uses_existing_file_scan_and_never_sends_rows(tmp_path, monkeypatch):
    from ccc_mcp.core import chat
    from ccc_mcp.core.delivery_runtime import local_files_hint

    paths = {"a.csv": b"\xef\xbb\xbfprivate records", "b.tsv": b"private names", "c.json": b"\xff", "d.csv": b"x\x00"}
    for name, raw in paths.items():
        (tmp_path / name).write_bytes(raw)
    monkeypatch.setattr(chat, "revision", lambda *_: "local")
    monkeypatch.setattr(chat, "working_files", lambda *_: ((name, tmp_path / name) for name in paths))
    inputs = dict.fromkeys(paths)
    result = chat.ChatHub._chat_snapshot(tmp_path, lambda: None, encodings=inputs)
    assert result == {name: digest(raw) for name, raw in paths.items()}
    assert inputs == {"a.csv": "UTF-8 BOM", "b.tsv": "UTF-8", "c.json": None, "d.csv": None}
    hint = local_files_hint(tmp_path, "Transform a.csv and b.tsv to result.json", inputs)
    assert "UTF-8 BOM" in hint and "private" not in hint and "c.json" not in hint


def test_suspended_pair_keeps_cost_without_stealing_a_speed_win():
    common = dict(task="format", revision="a", trial="1", checks="local", model="same", passed="1",
                  input="5", cached="0", output="3", launches="1", interventions="0")
    rows = [dict(common, route="direct", seconds="8000", timing_valid="0"),
            dict(common, route="ccc", seconds="4", input="4", timing_valid="1")]
    result = compare(rows)
    assert result["both_passed"] == 1 and result["timed_successes"] == result["strict_wins"] == 0
    assert result["direct"]["all_trials"]["tokens"] == 8
    assert result["ccc"]["matched_successes"]["seconds"] == 4
    assert result["ccc"]["seconds"] is None
    other = [r | dict(trial="2", timing_valid="1", seconds=str(i)) for r, i in zip(rows, (6, 5))]
    result = compare(rows + other)
    assert result["strict_wins"] == 1 and not result["groups"][0]["repeated_strict_win"]
    assert result["direct"]["seconds"] == 6 and result["ccc"]["timed_successes"]["seconds"] == 5
    with pytest.raises(ValueError):
        compare([rows[0] | dict(timing_valid=""), rows[1]])


def test_paired_misses_keep_the_actual_failing_trial_without_ranking_incomplete_runs():
    row = dict(task="order", revision="a", model="same", checks="integration", environment="same",
               passed="1", input="10", cached="2", output="2", launches="1", interventions="0", seconds="3")
    direct = dict(row, route="direct")
    chat = dict(row, route="ccc", seconds="2", input="5")
    trials = [(direct, chat), (direct, chat | {"seconds": "3"}), (direct, chat | {"input": "10"}),
              (direct | {"timing_valid": "0"}, chat | {"passed": "0", "seconds": "30"}),
              (direct | {"interventions": "1"}, chat | {"launches": "0"})]
    rows = [dict(run, trial=str(i)) for i, pair in enumerate(trials) for run in pair]
    report = compare(reversed(rows))
    assert report["strict_wins"] == 1
    assert [(miss["trial"], miss["reasons"]) for miss in report["misses"]] == [
        ("1", ["seconds"]), ("2", ["tokens"]), ("3", ["ccc_failed", "direct_invalid_time"]),
        ("4", ["ccc_missing_usage", "direct_assisted"])]
    assert report["misses"][2]["ccc"]["seconds"] == 30
    assert report["misses"][2]["direct"]["tokens"] == 12


@pytest.mark.parametrize("missing", [{"launches": "0"}, {"input": "0", "cached": "0", "output": "0"}])
def test_missing_meter_is_not_a_free_win(missing):
    row = dict(task="edit", revision="a", model="same", checks="local", passed="1", input="8",
               cached="2", output="1", launches="1", interventions="0", seconds="2")
    runs = [dict(row, trial=trial, route=route) for trial in ("1", "2") for route in ("direct", "ccc")]
    runs[-1].update(missing)
    report = compare(runs)
    assert report["both_passed"] == 2 and report["measured_successes"] == 1
    assert report["ccc_within_token_target"] == report["groups"][0]["within_target"] == 1
    assert not report["groups"][0]["repeated_success_within_target"]
    assert report["ccc"]["tokens"] == 9
    assert report["direct"]["all_trials"]["tokens"] == 18


def test_offline_handoff_retains_only_the_pinned_guide_in_both_modes(bridge, tmp_path):
    from benchmarks.goal_handoff import BODIES, measure
    from ccc_mcp.adapters.skills import install_skill

    for key, body in BODIES.items():
        folder = tmp_path / key
        folder.mkdir()
        (folder / "SKILL.md").write_text(f"---\nname: {key}\n---\n" + body, encoding="utf-8")
        install_skill(bridge.home, str(folder))
    full, quick = (measure(bridge, compact, None)[0] for compact in (False, True))
    for compact in (False, True):
        pinned, _ = measure(bridge, compact, "pinned")
        assert quick < pinned < full


@pytest.mark.parametrize("heading", ["驗收條件", "验收条件", "Acceptance"])
def test_goal_handoff_keeps_changed_notes_and_criteria_but_sends_exact_duplicates_once(heading):
    criteria = ["Keep decimals precise across every file.", "Reject invalid rows without writing any output."]
    findings = ["Check the first and last rows across multiple files." * 2, "Reject inconsistent duplicate keys."]
    plan = ("Approved phase (fixed)\n\nAcceptance criteria:\n- A: " + criteria[0] + "\n- B: " + criteria[1]
            + "\n\nAnalyst's notes (for reference):\nSummary\n- " + "\n- ".join(findings) + "\nSuggested next step: build")
    for changed in (False, True):
        record = findings[::-1] if changed else findings
        checks = criteria[::-1] if changed else criteria
        reports = {"SA-REPORT.md": "Report\n" + canonical(dict(findings=record, risks=["encoding"])),
                   "REQUIREMENT.md": "Approved source\n\n## " + heading + "\n" + canonical(checks) + "\n"}
        data = dict(task=dict(requirement="deliver", acceptance=criteria), reports=reports,
                    approved_plan=dict(content=plan))
        original = deepcopy(data)
        sent = dispatch_payload(dict(content=data, role="RD"), "Build")["context_package"]["content"]
        assert data == original and sent["approved_plan"]["content"] == plan
        assert "encoding" in sent["reports"]["SA-REPORT.md"]
        assert "Approved source" in sent["reports"]["REQUIREMENT.md"]
        assert (canonical(record) in sent["reports"]["SA-REPORT.md"]) == changed
        assert (canonical(checks) in sent["reports"]["REQUIREMENT.md"]) == changed


def test_code_references_are_local_bounded_and_never_contain_source(tmp_path):
    from ccc_mcp.core.code_brief import references

    text = "離線修正 fare.py 和 journey.py，按時段套用優惠。"
    for name in ("fare.py", "journey.py", "secret.py"):
        (tmp_path / name).write_text("rate = 1", encoding="utf-8")
    refs = references(tmp_path, text)
    assert "@fare.py @journey.py" in refs and "rate" not in refs
    for excluded in (text.replace("離線", ""), text + "不要讀取檔案", text + "另做網頁",
                     text + " secret.py", text.replace("fare.py", "../fare.py")):
        assert references(tmp_path, excluded) == ""
    (tmp_path / "fare.py").write_text("x" * 8200, encoding="utf-8")
    assert not references(tmp_path, text)
    (tmp_path / "fare.py").write_text("rate = 2", encoding="utf-8")
    (tmp_path / "AGENTS.md").touch()
    assert not references(tmp_path, text)


def test_selected_application_rows_do_not_request_history_or_hide_explicit_lookup():
    from ccc_mcp.core.chat import needs_work_history

    request = "修改資料流的輸出，略過未啟用的紀錄，把公開記錄寫入 JSON。"
    assert not needs_work_history(request)
    for extra in ("查一下先前的公開紀錄。", "參考專案記錄。", "另請讀取記錄。"):
        assert needs_work_history(request + extra)
    assert needs_work_history("列出所有公開記錄。")


def test_rule_collisions_follow_original_scope_and_preserve_the_read_only_boundary(tmp_path, monkeypatch):
    from ccc_mcp.adapters.agents import claude
    from ccc_mcp.core.models import AgentReport

    for name in ("invoices.py", "policy.py", "internal.py"):
        (tmp_path / name).write_text("x = 1", encoding="utf-8")
    request = ("離線修正 invoices.py 和 policy.py。折扣券以最後一張為準，只驗證生效的優惠。")
    phase = ("Goal G: billing\n\nOriginal goal (binding for this phase within its approved scope):\n"
             + request + "\n\nTHIS TASK IS PHASE P1 - check internal.py")
    package = dict(role="REVIEW", explicit_verdict=True, content=dict(task=dict(requirement=phase)))

    def run(argv, cwd, prompt, *args):
        assert "--safe-mode" in argv and argv[argv.index("--tools") + 1] == "Read,Glob,Grep"
        assert argv[argv.index("--permission-mode") + 1] == "dontAsk"
        assert "invoices.py" not in " ".join(argv)
        assert "@invoices.py @policy.py" in prompt and "@internal.py" not in prompt
        assert "Scope evidence" in prompt and "折扣券以最後一張為準" in prompt
        assert "counterexample" in prompt and "absence with an invalid value" in prompt
        assert "independent Edit/Write" not in prompt
        return json.dumps({"structured_output": AgentReport(summary="ok", next_action="review").model_dump()}), ""

    monkeypatch.setattr(claude, "probe", lambda *args: "stub")
    monkeypatch.setattr(claude, "run_process", run)
    assert claude.ClaudeCodeAdapter().run(package, "Review", tmp_path, 10, lambda: False)["summary"] == "ok"


def test_phase_contract_in_enumeration_does_not_demand_a_browser():
    from ccc_mcp.core.visual_delivery import phase_formats

    phase = dict(title="更新規則", scope="修正 fare.py；保留 tests.py、公開介面與既有資料表。", outputs=["fare.py"])
    assert not phase_formats(phase)
    assert not formats("修改程式介面和 Python 函式，更新路線計費。")
    assert "ui" in phase_formats({**phase, "scope": phase["scope"] + "另做使用者介面。"})
    assert "ui" in phase_formats({**phase, "outputs": ["fare.py", "index.html"]})
    for scope in ("修正費率，保留 quote(trip, date) 與 rates.lookup(zone) 介面。", "修正費率，核對 fare.py 的公開介面及幣別。"):
        assert not phase_formats({**phase, "scope": scope})
        assert "ui" in phase_formats({**phase, "scope": scope + "更新查詢介面。"})
    assert "ui" in phase_formats({**phase, "scope": "更新 quote() 的使用者介面。"})


def test_phase_output_alias_requires_exact_workspace_and_user_file(tmp_path):
    from ccc_mcp.core.code_brief import bounded_code, phase_scope
    from ccc_mcp.core.phase_runner import phase_requirement

    root = tmp_path / "travel"
    root.mkdir()
    for name in ("routes.py", "trips.py"):
        (root / name).write_text("x=1", encoding="utf-8")
    request = "離線修正 routes.py 和 trips.py。"
    goal = dict(id="G", title="修正計費", requirement=request)
    phase = dict(id="A", title="修正計費", scope="維持公開介面。", outputs=["travel/routes.py（修改）", "trips.py"])
    prompt = phase_requirement(goal, phase)
    original, scope = phase_scope(root, prompt)
    assert original == request and "travel/routes.py" in prompt and bounded_code(root, scope)
    for other in ("other/routes.py", "travel/private.py", "travel/routes.py.bak", "travel/sub/routes.py"):
        assert not bounded_code(root, phase_scope(root, prompt.replace("travel/routes.py", other))[1])
    (root / "travel").mkdir()
    assert phase_scope(root, prompt) == (request, prompt)
    assert not bounded_code(root, prompt)


def test_late_failure_contract_distinguishes_roles_and_does_not_expand_unrelated_work():
    from ccc_mcp.core.code_brief import failure_case

    for scope in ("更新多筆庫存，任何一筆中途失敗都要回復。", "Replace both indexes atomically."):
        assert "expected state" in failure_case(scope, "SA")
        for role in ("SD/RD", "RD"):
            assert "test a late failure" in failure_case(scope, role)
        assert "actual undo path" in failure_case(scope, "REVIEW")
    assert not failure_case("Calculate the mean of the input values.", "RD")


def test_only_exact_manual_criteria_point_to_their_approved_ids():
    items = ["Use a pristine installation. " + term * 12 for term in ("blue ", "green ", "amber ")]
    lines = "\n".join(f"- A-{i}: {item}" for i, item in enumerate(items))
    plan = "Approved phase (fixed)\n\nAcceptance criteria:\n" + lines + "\n\nNext"
    heading = "The person checks these acceptance criteria themselves, after this phase and on their own machines:\n"
    footer = "\nNot having that operating system, environment or evidence here is never a reason for needs_revision."
    instruction = heading + "- " + items[2] + "\n- " + items[0] + footer
    content = dict(task=dict(requirement="implement"), approved_plan=dict(content=plan))
    package = dict(content=content, role="RD")
    out = dispatch_payload(package, instruction)
    assert out["instruction"] == heading + "See content.approved_plan.content, Acceptance criteria: A-2, A-0" + footer
    assert out["context_package"]["content"]["approved_plan"]["content"] == plan
    for changed in (plan.replace("blue", "Blue", 1), plan.replace("A-1", "A-0"),
                    plan.replace(items[1], items[0]), plan[:65]):
        source = dict(package, content=dict(content, approved_plan=dict(content=changed)))
        assert dispatch_payload(source, instruction)["instruction"] == instruction
    assert dispatch_payload(dict(package, content=dict(content, visual_formats=["slides"])),
                            instruction)["instruction"] == instruction


def test_offline_brief_folds_only_stock_guidance_and_keeps_evidence():
    from ccc_mcp.core.code_brief import scoped_package
    from ccc_mcp.core.delivery_intent import compact_intent, intent

    data = {"task": {"requirement": "Fix a.py and b.py offline."},
            "delivery_intent": intent("RD"), "available_skills": [{"content": "pinned"}],
            "reports": {"SA-REPORT.md": "unresolved risk"}}
    packet = {"role": "RD", "content": data}
    assert scoped_package(packet)["content"] == {**data, "delivery_intent": compact_intent("RD")}
    assert data["delivery_intent"] == intent("RD")
    for override in ({"delivery_intent": "Custom rule"}, {"visual_formats": ["slides"]},
                     {"task": {"requirement": "Stream JSONL offline."}}):
        item = {**packet, "content": {**data, **override}}
        assert scoped_package(item) == item


def test_discovery_hint_requires_a_complete_current_file_list(tmp_path):
    from ccc_mcp.core.code_brief import references

    request = "Fix minute.py and clock.py offline."
    for path in ("minute.py", "clock.py"):
        (tmp_path / path).write_text("value = 42", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    assert "No discovery needed" in references(tmp_path, request)
    (tmp_path / "other.py").touch()
    refs = references(tmp_path, request)
    assert "No discovery needed" not in refs and "other.py" not in refs
    (tmp_path / "other.py").unlink()
    (tmp_path / ".config").mkdir()
    assert "No discovery needed" not in references(tmp_path, request)


def test_local_verification_uses_only_existing_unambiguous_test_commands(tmp_path):
    from ccc_mcp.core.code_brief import local_verification

    run = "Run python3 validate.py."
    assert not local_verification(tmp_path, run)
    (tmp_path / "validate.py").write_text("raise AssertionError", encoding="utf-8")
    advice = local_verification(tmp_path, run)
    assert "verbatim" in advice and "validate.py" not in advice
    assert not local_verification(tmp_path, "Do not run python3 validate.py.")
    assert not local_verification(tmp_path, "Run python3 validate.py --other.")


def test_unchanged_api_signature_keeps_goal_on_code_path():
    from ccc_mcp.core.visual_delivery import phase_formats

    phase = {"title": "更新查詢", "scope": "search(term) 簽名與公開介面不變，調整索引。",
             "outputs": ["indexer.py"]}
    assert phase_formats(phase) == []
    assert "ui" in phase_formats({**phase, "scope": phase["scope"] + "另外更新使用者介面。"})


def test_offline_storage_probe_distinguishes_analysis_build_and_independent_review():
    from ccc_mcp.core.code_brief import storage_probe

    for request in ("寫入資料庫前檢查庫存", "Convert numeric fields to int32"):
        assert "expected outcome" in storage_probe(request, "SA")
        assert "Exercise" in storage_probe(request, "SD/RD")
        assert "Independently" in storage_probe(request, "REVIEW")
    assert not storage_probe("Rename an existing interface.", "SD/RD")


def test_handoff_comparison_accounts_for_retries_and_requires_real_transfers():
    from benchmarks.compare_handoffs import compare_handoff

    def receipt(first):
        return dict(topic="invoices", trial=1, prompt_sha="p", initial_sha="r", checks_sha="v",
                    models=["test"], effort="low", guide="sample", guide_sha="abc", pinned=1, passed=True,
                    interventions=0, seconds=10, tokens=first + 60,
                    usage=[("sa", "done", first, 2, 0), ("builder", "failed", 10, 5, 10),
                           ("builder", "done", 10, 5, 10), ("review", "done", 10, 5, 10)],
                    proof=[(r, "sample", "全文") for r in ["sa", "builder", "review"]],
                    links=[dict(to=r, hash="a" * 64, chars=120, confirmed=True) for r in ("builder", "review")])

    ours, other = receipt(10), receipt(40)
    assert compare_handoff(ours, other)["target"]
    assert not compare_handoff(receipt(11), other)["target"]
    for bad in (dict(links=[]), dict(proof=[]), dict(passed=False), dict(interventions=1)):
        for a, b in ((ours | bad, other), (ours, other | bad)):
            assert compare_handoff(a, b)["saved"] is None
    for bad in (dict(trial=2), dict(tokens=80), dict(guide_sha="def"), dict(checks_sha="different")):
        with pytest.raises(ValueError):
            compare_handoff(ours, other | bad)


def test_evidenced_exception_contract_conflict_cannot_pass_as_a_minor_risk():
    from ccc_mcp.core.flows import judge_gate

    spec = "更新 parser.py，格式無效時須拋出 InputError。"
    claim = "缺少欄位會拋出 KeyError，而非 InputError。檔案不會被修改。"
    proof = f"[minor] {claim} | evidence: parser.py:42 直接取出欄位"
    report = dict(needs_revision=False, risks=[proof, "[minor] 建議加範例"])

    def verdict(text, req=spec, accepted=None):
        return judge_gate("REVIEW", dict(report, risks=[text]), "normal", accepted, requirement=req)["verdict"]

    result = judge_gate("REVIEW", report, "normal", requirement=spec)
    assert result["verdict"] == "NEEDS_REVISION" and not result["reported_revision"]
    assert len(result["blocking"]) == 1 and result["blocking"][0]["severity"] == "major"
    assert report["risks"][0] == proof
    assert verdict("[minor] raises KeyError instead of InputError | evidence: parser.py:20 missing field",
                   "In parser.py raise InputError for missing fields.") == "NEEDS_REVISION"
    for text in (proof.split("|")[0], proof.replace("parser.py", "other.py"),
                 proof.replace("會拋", "可能拋"), proof.replace("KeyError", "InputError"),
                 proof.replace("[minor]", "[assumption]"), proof.replace("[minor]", "[minor] [later]")):
        assert verdict(text) == "PASS"
    assert verdict(proof, accepted={"abcdef123456": claim}) == "PASS"
    assert verdict(proof, "更新 parser.py，不能拋出 InputError。") == "PASS"
    assert verdict(proof, "更新 parser.py，格式無效時須拋出 InputError 或 KeyError。") == "PASS"
    assert judge_gate("REVIEW", report, "normal")["verdict"] == "PASS"


def test_storage_boundaries_follow_the_engine_and_atomicity_contract():
    from ccc_mcp.core.code_brief import storage_probe

    for request in ("SQLite 庫存變更，失敗時回滾。", "Apply SQLite3 updates atomically."):
        plan = storage_probe(request, "SA")
        assert "computed results" in plan and "RELEASE" in plan and "caller transaction" in plan
        assert "second reader" not in plan
        for role in ("RD", "SD/RD", "REVIEW", "QA"):
            step = storage_probe(request, role)
            assert "in_transaction" in step and "second reader" in step and "retry" in step
    for request in ("Display SQLite integer totals.", "Update a SQL database atomically.", "Resize a chart."):
        assert "RELEASE" not in storage_probe(request, "RD")
