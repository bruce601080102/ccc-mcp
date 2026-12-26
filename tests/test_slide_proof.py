"""Private local draft -> the existing reviewer, without granting new agent tools."""
import base64
import json
from types import SimpleNamespace

import pytest

from ccc_mcp.adapters import slide_proof as proof
from ccc_mcp.adapters.agents import claude
from ccc_mcp.infra.errors import AgentCancelled, AgentTimeout

PNG = b"\x89PNG\r\n\x1a\n"


def test_draft_pages_are_complete_ordered_and_never_edit_the_project(tmp_path, monkeypatch):
    deck = tmp_path / "課程.pptx"
    deck.write_bytes(b"private draft")
    paths = []
    monkeypatch.setattr(proof, "_tool", lambda name, *_: name)
    monkeypatch.setattr(proof.reader_export, "validate", lambda path: paths.append(path))

    def convert(app, exe, source, pdf, cancelled):
        assert app == "LibreOffice" and source != deck and source.read_bytes() == deck.read_bytes()
        assert source == paths[-1]
        pdf.write_bytes(b"PDF")

    def render(argv, folder, *args):
        assert folder == paths[-1].parent
        for i in reversed(range(1, 11)):
            (folder / f"page-{i}.png").write_bytes(PNG + bytes([i]))

    monkeypatch.setattr(proof.reader_export, "convert", convert)
    monkeypatch.setattr(proof, "run_process", render)

    def read(count=10, name=deck.name):
        return proof.pages(tmp_path, tmp_path, name, count, lambda: False)

    assert read() == [PNG + bytes([i]) for i in range(1, 11)]
    assert not read(11) and not read(9) and not read(13)
    assert not read(name="../課程.pptx") and not read(name=".git/課程.pptx")
    assert len(paths) == 3 and not any(p.exists() for p in paths)
    assert list(tmp_path.iterdir()) == [deck] and deck.read_bytes() == b"private draft"
    monkeypatch.setattr(proof, "run_process", lambda *_: deck.write_bytes(b"new version"))
    assert not read()
    for exc in [AgentTimeout, AgentCancelled]:
        def fail(*args, error=exc):
            raise error("stopped")
        monkeypatch.setattr(proof.reader_export, "convert", fail)
        if exc is AgentCancelled:
            with pytest.raises(AgentCancelled):
                read()
        else:
            assert not read()
        assert not paths[-1].exists()


def test_review_images_require_local_grant_and_respect_external_inspection(tmp_path, monkeypatch):
    hub = SimpleNamespace(_phase_run_of_task=lambda *args: None)
    content = {"task": {"requirement": "做簡報"}, "slide_objects_by_page": {"課程.pptx": {"1": {}}}}
    args = (hub, "demo", "task", tmp_path, tmp_path, content, lambda: False)
    monkeypatch.setattr(proof, "pages", lambda *a, retry_timeout: [PNG])
    monkeypatch.setattr(proof.delivery, "task_enabled", lambda *a: False)
    assert not proof.review(*args)
    monkeypatch.setattr(proof.delivery, "task_enabled", lambda *a: True)
    assert proof.review(*args) == [PNG]
    hub._phase_run_of_task = lambda *a: {"goal_id": "goal"}
    monkeypatch.setattr(proof.delivery, "enabled", lambda *a: False)
    assert not proof.review(*args)
    monkeypatch.setattr(proof.delivery, "enabled", lambda *a: True)
    assert proof.review(*args) == [PNG]
    content["task"]["requirement"] += "，不要渲染"
    assert not proof.review(*args)


@pytest.mark.parametrize("widths", [(), (1280, 375)])
def test_draft_images_use_one_read_only_claude_review_without_granting_shell(tmp_path, monkeypatch, widths):
    requests = []

    def run(argv, cwd, message, *args):
        assert argv[argv.index("--tools") + 1] == "Read,Glob,Grep"
        assert argv[argv.index("--input-format") + 1] == "stream-json"
        requests.append(json.loads(message)["message"]["content"])
        return json.dumps({"structured_output": {"summary": "reviewed", "next_action": "finish"}}), ""

    monkeypatch.setattr(claude, "probe", lambda *args: "stub")
    monkeypatch.setattr(claude, "run_process", run)
    adapter = claude.ClaudeCodeAdapter()
    adapter.review_images = [PNG, PNG + b"2"]
    adapter.web_widths = widths
    result = adapter.run({"role": "REVIEW"}, "review", tmp_path, 10, lambda: False)
    assert result["summary"] == "reviewed" and len(requests) == 1
    assert ("(1280, 375)" in requests[0][0]["text"]) == bool(widths)
    assert [base64.b64decode(i["source"]["data"]) for i in requests[0][1:]] == adapter.review_images


def test_document_review_preserves_custom_roles_and_feedback_scope():
    from ccc_mcp.core.flows import step_instruction_parts

    def parts(**options):
        return dict(step_instruction_parts("REVIEW", "brief", review_scope="only finding #2", **options))

    document = parts(document=True)
    assert "intended reader" in document["role_brief"]
    assert "code changes" in parts()["role_brief"]
    assert parts(document=True, brief="specific")["role_brief"] == "specific"
    assert document["review_scope"] == "only finding #2"
    assert document["gate_report_format"] == parts()["gate_report_format"]


def test_schedule_copy_is_not_a_request_to_calculate_a_date(bridge, human):
    from conftest import approve

    from ccc_mcp.core.visual_delivery import relative_date_hint

    text = "新展覽邀請簡報，寫明下週六 15:00 開幕"
    task = bridge.create_task("demo", text)["id"]
    approve(bridge)
    hint = relative_date_hint(text)
    assert hint and relative_date_hint("Opening next Wednesday")
    for role in ("SA", "SD/RD", "REVIEW"):
        handoff = bridge.build_handoff("demo", role, task)["content"]
        assert hint in handoff["visual_focus"]
    assert not relative_date_hint(text + "，請換算成確切日期")
    assert not relative_date_hint("明年成長趨勢簡報")


@pytest.mark.parametrize("medium,finding", [
    ("剪紙", "[major] 「像手工剪紙」的需求在畫面上未見。證據：第1頁燈圈為純色幾何圖形，無內部刻線。"),
    ("版畫", "[major] 第二頁畫面看不出版畫效果。 | evidence: 第二頁人物只有一個純黑圓形"),
    ("watercolor", "[major] Watercolor is missing | evidence: Slide 3 contains only a stock diagram"),
])
def test_rendered_major_omission_returns_only_the_requested_fix(medium, finding):
    from ccc_mcp.core.flows import judge_gate, only_what_is_rechecked

    report = {"needs_revision": False, "findings": [finding, "[minor] More decoration would be nice"]}
    gate = judge_gate("REVIEW", report, "normal", medium=medium, pages=3)
    assert gate["verdict"] == "NEEDS_REVISION"
    assert not gate["reported_revision"]
    assert [b["claim"] for b in gate["blocking"]] == [finding]
    for other in [
        report, {**report, "findings": [finding.replace("[major]", "[minor]")]},
        {**report, "findings": [finding.replace("[major]", "[major] [note]")]},
        {**report, "findings": ["[major] missing " + medium + " on slide 3"]},
        only_what_is_rechecked(report, ["different problem"]),
    ]:
        args = {"medium": medium, "pages": 3 if other is not report else 0}
        assert judge_gate("REVIEW", other, "normal", **args)["verdict"] == "PASS"
    assert judge_gate("REVIEW", report, "normal", pages=3)["verdict"] == "PASS"
    assert judge_gate("REVIEW", report, "normal", pages=3, medium="collage")["verdict"] == "PASS"
    assert judge_gate("CR", report, "normal", pages=3, medium=medium)["verdict"] == "PASS"


def test_rendered_omission_requires_an_actual_page_and_respects_accepted_findings():
    from ccc_mcp.core.flows import judge_gate

    claim = "Missing charcoal detail on page 4"
    finding = "[major] " + claim + " | evidence: page 4 has only a caption and a border"
    report = {"needs_revision": False, "findings": [finding]}
    for pages, accepted in [(3, {}), (4, {"123456789abc": claim})]:
        gate = judge_gate("REVIEW", report, "normal", accepted, medium="charcoal", pages=pages)
        assert gate["verdict"] == "PASS"


def test_private_slide_retry_discards_partial_preview_and_honors_cancel(tmp_path, monkeypatch):
    deck = tmp_path / "draft.pptx"
    deck.write_bytes(b"input")
    attempts = []

    def convert(app, exe, source, pdf, cancelled):
        attempts.append(pdf)
        assert not pdf.exists()
        pdf.write_bytes(b"draft")
        if len(attempts) != 2:
            raise AgentTimeout("busy")

    monkeypatch.setattr(proof, "_tool", lambda name, *_: name)
    monkeypatch.setattr(proof.reader_export, "convert", convert)
    monkeypatch.setattr(proof.reader_export, "validate", lambda source: None)
    monkeypatch.setattr(proof, "run_process", lambda argv, folder, *a: (folder / 'page-1.png').write_bytes(PNG))

    def run(cancelled=lambda: False):
        return proof.pages(tmp_path, tmp_path, deck.name, 1, cancelled, retry_timeout=True)

    assert run() == [PNG] and len(attempts) == 2
    assert not run() and len(attempts) == 4
    with pytest.raises(AgentCancelled):
        run(lambda: True)
    assert len(attempts) == 5 and all(not p.exists() for p in attempts)
    assert deck.read_bytes() == b"input"


def test_word_preview_only_for_one_delivered_authorized_single_task_document(tmp_path, monkeypatch):
    hub = SimpleNamespace(_phase_run_of_task=lambda *a: None)
    content = {"task": {"requirement": "做一份交接表 guide.docx"}, "visual_formats": ["word"]}
    outputs = ["guide.docx"]
    seen = []
    monkeypatch.setattr(proof, "delivery_outputs", lambda *args: outputs)
    monkeypatch.setattr(proof, "pages", lambda *args: seen.append(args[2:4]) or [PNG])
    args = hub, "demo", "task", tmp_path, tmp_path, content, lambda: False
    monkeypatch.setattr(proof.delivery, "task_enabled", lambda *args: False)
    assert not proof.review(*args)
    monkeypatch.setattr(proof.delivery, "task_enabled", lambda *args: True)
    assert proof.review(*args) == [PNG]
    outputs.append("other.docx")
    assert not proof.review(*args)
    outputs.pop()
    hub._phase_run_of_task = lambda *args: {"goal_id": "goal"}
    assert not proof.review(*args)
    hub._phase_run_of_task = lambda *args: None
    content["task"]["requirement"] += "，不要渲染"
    assert not proof.review(*args)
    assert seen == [("guide.docx", None)]


def test_word_review_rejects_partial_pages_and_never_opens_office(tmp_path, monkeypatch):
    (tmp_path / "note.docx").write_bytes(b"draft")
    monkeypatch.setattr(proof, "_tool", lambda name, *_: name)
    monkeypatch.setattr(proof.reader_export, "validate", lambda *a: None)

    def convert(app, exe, source, pdf, cancelled):
        assert app == "LibreOffice" and source.suffix == ".docx" and source.parent != tmp_path
        pdf.write_bytes(b"pdf")

    def raster(argv, folder, *args):
        assert argv[argv.index("-l") + 1] == "13"
        for n in numbers:
            (folder / f"page-{n:02}.png").write_bytes(PNG + bytes([n]))

    monkeypatch.setattr(proof.reader_export, "convert", convert)
    monkeypatch.setattr(proof, "run_process", raster)
    for numbers in ([1, 2], [1, 3], list(range(1, 14)), []):
        result = proof.pages(tmp_path, tmp_path, "note.docx", None, lambda: False)
        assert result == ([PNG + bytes([1]), PNG + bytes([2])] if numbers == [1, 2] else [])
