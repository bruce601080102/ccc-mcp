"""Evidence, safety and cost boundaries of the compact dispatch path."""
import io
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
from ccc_mcp.infra.security import digest


@pytest.mark.parametrize("role", ["SA", "SD", "RD", "SD/RD", "REVIEW", "QA"])
def test_handoff_preserves_changes_and_pending_decisions(role):
    body = "Required: handle partial rollback."
    ref = dict(path=".ccc-mcp/tasks/T1/Design.md", sha256=digest(body.encode()))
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
    for text in ("修正 writer.py，保留介面。", "修改後端服務.go並維持公開介面", "函式保持原有介面不變"):
        assert not formats(text)
        assert "ui" in formats(text + "，並更新網頁表單")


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
