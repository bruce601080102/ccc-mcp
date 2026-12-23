"""Document acceptance uses private evidence, no installed office suite or live AI."""

import json
import zipfile
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from browser_driver import find_chrome
from clean_machine import real_environment
from test_experience import TASK, accepted, work

from ccc_mcp.adapters import experience_ai, reader_export, reader_office, reader_pdf, reader_windows
from ccc_mcp.core import experience_actions, reader, visual_delivery
from ccc_mcp.core import reader_checks as checks
from ccc_mcp.interfaces import walk

PNG = b"\x89PNG\r\n\x1a\nfixture"


@pytest.fixture
def reader_job(bridge, human, monkeypatch):
    calls = []
    root = Path(bridge.project("demo")["root"])
    accept = bridge.accept_local

    def deliver(*args, **kwargs):
        for name in ["a.pdf", "b.pdf"]:
            (root / name).write_bytes(b"PRIVATE SOURCE")
        return accept(*args, **kwargs)

    monkeypatch.setattr(bridge, "accept_local", deliver)
    monkeypatch.setattr(bridge, "_tool_installed", lambda name: name == "claude")
    monkeypatch.setattr(walk, "find_chrome", lambda: "fake")
    monkeypatch.setattr(walk, "launch_browser", lambda *a: SimpleNamespace(close=lambda: None))

    @contextmanager
    def pages(browser, pdf):
        def draw(page):
            text = "年增率 18%" if page == 1 else "年增率 12%"
            line = dict(text=text, x=0, y=0.5, end=1, upright=True, size=16, ratio=8)
            return dict(png=PNG + bytes([page]), text=[line], blank=False, images=[])

        yield 2, draw

    monkeypatch.setattr(reader_pdf, "pages", pages)

    def ask(provider, model, prompt, images, *args):
        assert provider == "claude" and model == "haiku"
        assert "PRIVATE SOURCE" not in prompt and "店長" in prompt
        assert images == [PNG + b"\x01", PNG + b"\x02"]
        calls.append(prompt)
        return json.dumps(
            {
                "tasks": [
                    dict(task="核對預算", answer="總額", page=1),
                    dict(task="查成長率", answer="不同", page=2),
                ],
                "issues": [
                    dict(
                        page=1,
                        other=2,
                        quote="年增率 18%",
                        other_quote="年增率 12%",
                        type="看不懂",
                        position="右下",
                        observed="年增率不一致",
                        expected="統一",
                    )
                ],
            }
        ), {}

    monkeypatch.setattr(experience_ai, "ask", ask)
    jobs = accepted(bridge, monkeypatch, "製作店長閱讀的 PDF 操作手冊，說明按鈕功能")
    return jobs[0], root, calls


def test_document_evidence_per_issue_and_correction(bridge, reader_job):
    run, root, calls = reader_job
    r = work(bridge, run)
    assert r["status"] == "done" and not r.get("repair") and len(calls) == 2
    assert not list(root.glob("*.png"))
    assert bridge.experience_picture("demo", run, "02.png") == PNG + b"\x02"
    assert len(bridge.deferred_issues("demo")) == 2
    i = r["issues"][0]
    assert i["also"][0]["flow"] == "第 2 頁"
    goal = bridge.experience_action("demo", run, "solve", {"issue": i["issue_id"]})["goal_id"]
    cards = experience_actions.correction_items(bridge, "demo", goal)
    assert len(cards) == 1 and len(cards[0]["shots"]) == 2


def test_document_reuse_and_partial_invalidation(bridge, reader_job):
    run, root, calls = reader_job
    assert work(bridge, run)["status"] == "done"

    def repeat(force=False):
        return work(bridge, bridge.start_experience("demo", "task", TASK, force=force))

    assert repeat()["status"] == "reused" and len(calls) == 2
    (root / "a.pdf").write_bytes(b"changed")
    r = repeat()
    assert len(calls) == 3 and len(r["shots"]) == 4
    assert [f["name"] for f in r["reading"] if f.get("reused")] == ["b.pdf"]
    assert len(r["issues"]) == 2 and r["issues"][1]["also"][0]["shot"] == "04.png"
    assert repeat(True)["status"] == "done" and len(calls) == 5


@pytest.mark.parametrize("failure", ["office_missing", "document_render", "document_fonts"])
def test_render_failure_never_passes(bridge, reader_job, monkeypatch, failure):
    def fail(*args, **kwargs):
        raise reader_export.RenderError(failure)

    monkeypatch.setattr(reader_export, "export", fail)
    run, _, calls = reader_job
    r = work(bridge, run)
    assert (r["status"], r["reason"]) == ("incomplete", failure)
    assert not calls and not r["issues"]


def test_reader_missing_output(bridge, reader_job):
    run, root, calls = reader_job
    (root / "a.pdf").unlink()
    assert work(bridge, run)["reason"] == "document_missing" and not calls


@pytest.mark.parametrize(
    "name,text,expected",
    [
        ("read.pdf", "製作解析 PDF 的程式", False),
        ("a.xlsx", "build an excel parser", False),
        ("a.docx", "整理新人手冊", True),
        ("tests/demo.pdf", "製作教學文件", False),
        ("a.key", "製作 Keynote 簡報", True),
        ("private.key", "設定網站", False),
        ("a.xlsx", "整理成 Excel 表單", True),
        ("~$a.pptx", "整理簡報", False),
    ],
)
def test_reader_scope(name, text, expected):
    assert visual_delivery.reader_target(name, text) is expected


def test_reader_sampling_and_number_candidates():
    for n in range(31, 300):
        pages = checks.sample(n)
        assert len(set(pages)) == 30 and pages == sorted(pages)
        assert pages[:10] == list(range(1, 11)) and pages[-5:] == list(range(n - 4, n + 1))
    assert checks.sample(30) == list(range(1, 31))
    assert checks.sample(55, 2) == [1, 55]
    assert checks.metrics(
        {
            2: {
                "text": [
                    {"text": "會員回購帶動本季成長"},
                    {"text": "第三季營收年成長率"},
                    {"text": "18%"},
                ]
            },
            8: {"text": [{"text": "本季表現與下季目標"}, {"text": "第三季營收年成長率 12%"}]},
        }
    ) == [(2, 8)]


def test_sheet_checks_skip_hidden_cells(tmp_path):
    path = tmp_path / "w.xlsx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "xl/workbook.xml",
            '<w xmlns:r="r"><sheets><sheet name="營收" r:id="1"/><sheet name="helper" state="hidden" r:id="2"/></sheets><definedName name="_xlnm.Print_Area" localSheetId="0">A1:F4</definedName></w>',
        )
        z.writestr("xl/_rels/workbook.xml.rels", '<r><t Id="1" Target="sheet.xml"/></r>')
        z.writestr(
            "xl/sheet.xml",
            """<sheet><pane state="frozen"/><col min="5" max="5" hidden="1"/>
            <row><c r="B1"><v>2</v></c><c r="C1" t="e"><v>#DIV/0!</v></c><c r="D1"><f>B1/Z2</f></c>
            <c r="E1" t="e"><v>#N/A</v></c></row><row><c r="B2"><v>3</v></c></row>
            <row><c r="A3"><v>合計</v></c><c r="B3"><f>SUM(B1:B1)</f><v>2</v></c></row></sheet>""",
        )
    (sheet,) = checks.sheet_data(path)
    assert [p for p, _ in checks.worksheet(path, sheet)] == ["C1", "D1", "B3"]
    assert sheet["area"] == "A1:F4" and sheet["frozen"]
    checks.single_sheet(path, tmp_path / "copy.xlsx", 0)
    assert len(checks.sheet_data(tmp_path / "copy.xlsx")) == 1


def test_titles_and_visual_diagnostics(tmp_path):
    path = tmp_path / "sample.docx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "word/document.xml",
            '<d><p><pPr><pStyle val="Heading1"/></pPr></p><p><pPr><pStyle val="Heading3"/></pPr><t>小結</t></p></d>',
        )
    info = dict(
        blank=False,
        images=[[0.8, 0.5]],
        text=[dict(text="小結□□文字範例", x=0, y=0.2, size=9, ratio=1.4, upright=True, end=1.5)],
    )
    assert list(checks.headings(path)) == [("小結", 1, 3)]
    assert len(list(checks.page_checks(info, titles=checks.headings(path)))) == 5
    assert len(list(checks.page_checks(info, slide={"geometry": [{"outside": "小結"}]}))) == 5
    assert not list(checks.page_checks(dict(blank=True, images=[], text=[])))


def test_local_duplicate_retains_reader_evidence():
    r = {"issues": []}
    shot = dict(document="sheet.xlsx", name="01.png", flow="營收")
    reader.issue(r, shot, "右上", "欄寬不夠")
    reader.issue(r, shot, "日期欄", "日期只看到 ####", expected="增加欄寬")
    reader.consolidate(r)
    assert len(r["issues"]) == 1 and r["issues"][0]["position"] == "日期欄"


def test_export_private_copy_with_one_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(reader_export, "sys", SimpleNamespace(platform="linux"))
    path = tmp_path / "sample.docx"
    path.write_bytes(b"original")
    attempts = []

    def convert(app, exe, source, out, cancelled):
        assert source != path
        attempts.append(app)
        source.write_bytes(b"temporary")
        if app == "LibreOffice":
            out.write_bytes(b"%PDF-standin")

    monkeypatch.setattr(reader_export, "convert", convert)
    monkeypatch.setattr(
        reader_export, "candidates", lambda suffix: [("Word", None), ("LibreOffice", "fake")]
    )
    assert reader_export.export(path, lambda: False) == ("LibreOffice", b"%PDF-standin")
    assert attempts == ["Word", "LibreOffice"] and path.read_bytes() == b"original"


def test_external_document_data_blocked(tmp_path):
    path = tmp_path / "doc.docx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "word/_rels/document.xml.rels",
            '<rels><r TargetMode="External" Type="template"/></rels>',
        )
    with pytest.raises(reader_export.RenderError, match="document_links"):
        reader_export.validate(path)


@pytest.mark.integration
def test_pdf_offline_browser_render():
    from playwright.sync_api import sync_playwright

    chrome = find_chrome()
    if not chrome:
        pytest.skip("Chrome or Edge required")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chrome, env=real_environment())
        p = browser.new_page()
        p.set_content(
            "<style>h1 {-webkit-print-color-adjust:exact;color:#eee;break-after:page}</style><h1>Heading</h1><p>Second page</p>"
        )
        pdf = p.pdf()
        with reader_pdf.pages(browser, pdf) as (count, draw):
            assert count == 2
            first, second = draw(1), draw(2)
            assert first["png"].startswith(PNG[:8]) and first["png"] != second["png"]
            assert any(t["ratio"] and t["ratio"] < 2 for t in first["text"])
            assert "Second" in "".join(t["text"] for t in second["text"])
        browser.close()


@pytest.fixture
def mac_export(tmp_path, monkeypatch):
    # Simulate the macOS application boundary, including on Windows.
    cache = (tmp_path / "cache").resolve()
    monkeypatch.setattr(reader_export, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(reader_export, "mac_folder", lambda: cache)
    monkeypatch.setattr(reader_export, "mac_cache", lambda: tmp_path.resolve() / "locks")
    monkeypatch.setattr(
        reader_export, "candidates", lambda suffix: [(reader_export.OFFICE[suffix], None)]
    )
    if not hasattr(reader_export.os, "getuid"):
        monkeypatch.setattr(
            reader_export.os, "getuid", lambda: tmp_path.stat().st_uid, raising=False
        )
    return cache


def test_mac_office_reuses_paths_and_removes_private_copies(mac_export, tmp_path, monkeypatch):
    seen = []

    def convert(app, exe, source, out, cancelled):
        assert not out.exists()
        seen.append((source, out))
        out.write_bytes(b"%PDF-" + source.read_bytes())

    monkeypatch.setattr(reader_export, "convert", convert)
    for name in ("one.docx", "two.docx", "one.xlsx", "one.pptx"):
        path = tmp_path / name
        path.write_bytes(name.encode())
        assert reader_export.export(path, lambda: False)[1] == b"%PDF-" + name.encode()
        assert path.read_bytes() == name.encode()
        assert all(not f.exists() for f in seen[-1])
    assert seen[0] == seen[1]
    assert {p.parent for files in seen for p in files} == {mac_export}


def test_mac_denied_once_does_not_keep_prompting(mac_export, tmp_path, monkeypatch):
    attempts = []

    def denied(app, exe, source, out, cancelled):
        attempts.append(app)
        out.write_bytes(b"%PDF-partial")
        raise PermissionError()

    monkeypatch.setattr(reader_export, "convert", denied)
    unavailable = set()
    for name in ("first.xlsx", "second.xlsx"):
        path = tmp_path / name
        path.write_bytes(b"private")
        with pytest.raises(reader_export.RenderError):
            reader_export.export(path, lambda: False, unavailable=unavailable)
        assert not list(mac_export.glob("*.pdf")) and not list(mac_export.glob("*.xlsx"))
    assert attempts == ["Excel"]


def test_mac_exports_never_share_contents(mac_export, tmp_path, monkeypatch):
    import time
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    barrier = Barrier(2)

    def convert(app, exe, source, out, cancelled):
        time.sleep(0.08)
        out.write_bytes(b"%PDF-" + source.read_bytes())

    def export(name):
        path = tmp_path / name
        path.write_bytes(name.encode())
        barrier.wait(timeout=8)
        return reader_export.export(path, lambda: False)[1]

    monkeypatch.setattr(reader_export, "convert", convert)
    with ThreadPoolExecutor(2) as executor:
        assert list(executor.map(export, ["one.docx", "two.docx"])) == [
            b"%PDF-one.docx",
            b"%PDF-two.docx",
        ]


@pytest.mark.parametrize(
    ("exc", "reason"),
    [(PermissionError(), "office_permission"), (TimeoutError(), "office_timeout")],
)
def test_office_access_error_never_silently_switches(
    mac_export, tmp_path, monkeypatch, exc, reason
):
    path = tmp_path / "talk.pptx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("example", "test")
    used = []

    def convert(app, exe, source, out, cancelled):
        used.append(app)
        out.write_bytes(b"%PDF-wrong")
        raise exc

    monkeypatch.setattr(
        reader_export, "candidates", lambda suffix: [("PowerPoint", None), ("Keynote", None)]
    )
    monkeypatch.setattr(reader_export, "convert", convert)
    with pytest.raises(reader_export.RenderError, match=reason):
        reader_export.export(path, lambda: False)
    assert used == ["PowerPoint"] and not list(mac_export.iterdir())


def test_keynote_chart_missing_is_not_accepted(reader_job, bridge, monkeypatch):
    run, root, _ = reader_job
    monkeypatch.setattr(
        checks, "slides", lambda path: (2, {1: dict(source="年增率 18%", chart=True)})
    )
    monkeypatch.setattr(reader_export, "export", lambda *a, **k: ("Keynote", b"fake"))
    session = SimpleNamespace(
        report={"shots": []},
        cancelled=lambda: False,
        unavailable_apps=set(),
        hub=bridge,
        project="demo",
        run=run,
        save=lambda: None,
    )
    with pytest.raises(reader_export.RenderError, match="keynote_chart"):
        reader.inspect_pages(session, None, root / "deck.pptx", dict(name="deck.pptx"))


def printed(*texts):
    return {i: dict(text=[dict(text=t)], images=[]) for i, t in enumerate(texts, 1)}


def test_reader_corrects_wrong_page_and_answers():
    data = printed("步驟 4 發證", "本頁刻意留白", "閉店前填入 RZK 值", "核准四場活動")
    data[3]["images"] = [[0.9, 0.7]]
    align = reader.reader_locations.align
    for position in ("閉店前", "RZK", "確認入場按鈕被切掉"):
        assert align(dict(page=2, position=position), data) == (3, None)
    answer = dict(page=2, answer="第 2 頁核准四場活動", quote="核准四場活動")
    assert align(answer, data) == (4, None)
    assert answer["answer"] == "第 4 頁核准四場活動"
    assert align(dict(page=2, quote="不存在", answer="步驟 4"), data) == (None, None)
    assert align(dict(page=2, quote="共用"), printed("共用文字", "共用資料")) == (None, None)


def test_unverified_issue_has_no_picture(bridge, reader_job, monkeypatch):
    run, _, _ = reader_job

    def ask(*args):
        return json.dumps(
            dict(
                tasks=[dict(page=1, task="找日期", answer="沒有", quote="日期")] * 2,
                issues=[
                    dict(
                        type="看不懂",
                        page=1,
                        position="表頭",
                        quote="日期",
                        observed="日期不明",
                        expected="補日期",
                    )
                ],
            )
        ), {}

    monkeypatch.setattr(experience_ai, "ask", ask)
    r = work(bridge, run)
    assert r["status"] == "done" and len(r["issues"]) == 2
    assert all(i["shot"] is None and i["flow"] == "位置未確認" for i in r["issues"])
    assert r["reading"][0]["tasks"][0]["page"] == "位置未確認"
    assert all(not i["pictures"] for i in bridge.deferred_issues("demo"))


@pytest.mark.parametrize(
    "sequence",
    [
        "步驟 1、步驟 2、步驟 4",
        "1. 開啟\n2. 核對\n4. 送出",
        "第 1 步第 2 步第 4 步",
        "步驟 1、2、4",
    ],
)
def test_step_jump_from_printed_text(sequence):
    gaps = reader.reader_locations.step_gaps
    assert list(gaps(printed(sequence))) == [(1, 1, 2, 4)]
    assert not list(gaps(printed("1.25\n2.50\n4.25")))
    assert list(gaps(printed("步驟 1 步驟 2", "步驟 4"))) == [(2, 1, 2, 4)]
    assert not list(gaps({1: printed("步驟 2")[1], 3: printed("步驟 4")[1]}))


@pytest.mark.parametrize(
    ("source", "target"), [("E 欄「日期」", "日期欄"), ("E 欄「日期」", "E6"), ("E6", "E6")]
)
def test_reader_merges_same_column_preserving_both_explanations(source, target):
    r = {"issues": []}
    shot = dict(document="tickets.xlsx", name="01.png", flow="營收")
    reader.issue(r, shot, source, "欄寬不夠")
    reader.issue(r, shot, "F6", "欄寬不夠")
    reader.issue(r, shot, target, "日期只看到 ####", "看不懂", "拉寬")
    reader.consolidate(r)
    assert len(r["issues"]) == 2
    i = r["issues"][0]
    assert i["severity"] == "note" and i["type"] == "外觀瑕疵"
    reader.blocked_information(r, dict(name="tickets.xlsx"), "核對日期")
    assert i["severity"] == "must"
    assert i["observed"] == "欄寬不夠" and i["reader_note"] == "日期只看到 ####"


def test_sheet_unrelated_column_mentioned_in_explanation_is_not_merged():
    r = {"issues": []}
    shot = dict(document="tickets.xlsx", name="01.png", flow="營收")
    reader.issue(r, shot, "E 欄「日期」", "欄寬不夠")
    reader.issue(
        r,
        shot,
        "表頭「每張（元）」欄",
        "日期為結算日，但沒有解釋每張代表什麼",
        "看不懂",
        "說明算法",
    )
    reader.issue(r, shot, "每張欄", "每張顯示 ####，日期正常", "看不懂", "調整欄寬")
    reader.consolidate(r)
    assert len(r["issues"]) == 3 and r["issues"][0]["severity"] == "note"


def test_repeated_printed_step_gap_is_merged():
    r = {"issues": []}
    shot = dict(document="guide.pdf", name="01.png", flow="第 1 頁")
    reader.issue(r, shot, "步驟 4", "步驟從 2 跳到 4，請確認中間是否漏了操作。", "看不懂")
    reader.issue(r, shot, "步驟 2 後面", "缺少步驟 3", "看不懂", "補齊")
    reader.consolidate(r)
    assert len(r["issues"]) == 1 and r["issues"][0]["reader_note"] == "缺少步驟 3"


def test_inline_answer_uses_verified_quote_before_partial_word_match():
    data = printed("核對資料", "本頁刻意留白", "閉店前填入 RZK 值")
    answer = dict(
        page=2, quote="閉店前填入 RZK 值", answer="第 2 頁「報名資料核對」下方請填 RZK 值"
    )
    assert reader.reader_locations.align(answer, data) == (3, None)
    assert answer["answer"].startswith("第 3 頁")
    multiple = dict(page=1, quote="核對資料", answer="第 1 頁核對資料，第 2 頁填 RZK")
    reader.reader_locations.align(multiple, data)
    assert multiple["answer"] == "第 1 頁核對資料，第 3 頁填 RZK"


def test_draft_updates_evidence_then_freezes_planning_input(bridge, reader_job):
    from ccc_mcp.core import experience, reading_corrections

    run, _, _ = reader_job
    work(bridge, run)
    goal = bridge.experience_action("demo", run, "solve")["goal_id"]

    def replace(page):
        new = bridge.start_experience("demo", "task", TASK, force=True)
        r = json.loads(
            bridge.store.one("select report from experience_runs where id=?", (new,))["report"]
        )
        shot = dict(name="01.png", document="a.pdf", flow=f"第 {page} 頁")
        reader.issue(r, shot, "右下", f"要核對的數字 {page}", "看不懂")
        r.update(shots=[])
        experience.finish_run(bridge, new, "done", r)
        return new

    new = replace(3)
    draft = bridge.get_goal("demo", goal)
    assert draft["reading_run"] == new
    assert "第 3 頁" in draft["requirement"] and "第 2 頁" not in draft["requirement"]
    assert bridge.deferred_issues("demo")[0]["solver"] == goal
    assert [i["run"] for i in experience_actions.correction_items(bridge, "demo", goal)] == [new]
    bridge.request_goal_plan("demo", goal, adapter="fake", provider="codex", spawn=False)
    newer = replace(4)
    frozen = bridge.get_goal("demo", goal)
    assert frozen["requirement"] == draft["requirement"] and frozen["reading_update"] == newer
    fresh = reading_corrections.adopt(bridge, "demo", goal, newer)["goal_id"]
    assert fresh != goal and "第 4 頁" in bridge.get_goal("demo", fresh)["requirement"]
    assert bridge.deferred_issues("demo")[0]["solver"] == fresh


@pytest.mark.parametrize("severity", ["must", "note"])
def test_document_severity_drives_active_list(bridge, reader_job, severity):
    from ccc_mcp.core import experience

    run, _, _ = reader_job
    item = dict(
        type="外觀瑕疵", severity=severity, document="guide.docx", steps="p1", observed="日期"
    )
    experience.finish_run(bridge, run, "done", dict(issues=[item]))
    entry = bridge.work_overview("demo")["singles"][0]
    if severity == "must":
        assert not entry["finished"] and entry["needs_user"] == "experience"
        assert entry["state"] == experience.DELIVERED
    else:
        assert entry["finished"] and entry["small_issues"] == 1


@pytest.mark.parametrize("suffix", [".pages", ".key", ".numbers", ".pptx", ".docx", ".xlsx"])
def test_damaged_container_rejected_without_app(tmp_path, suffix, monkeypatch):
    path = tmp_path / ("bad" + suffix)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Index/Document.iwa", b"broken")
    monkeypatch.setattr(reader_export, "convert", lambda *a: pytest.fail("started an app"))
    with pytest.raises(reader_export.RenderError, match="document_corrupt"):
        reader_export.validate(path)


def test_corrupt_file_can_be_regenerated_without_browser(bridge, reader_job, monkeypatch):
    run, root, _ = reader_job
    (root / "bad.pages").write_bytes(b"invalid")
    bridge.store.execute(
        "update experience_runs set report=json_set(report,'$.documents',json_array('bad.pages')) where id=?",
        (run,),
    )
    monkeypatch.setattr(walk, "find_chrome", lambda: pytest.fail("should not launch browser"))
    report = work(bridge, run)
    assert report["reason"] == "document_corrupt"
    goal = bridge.experience_action("demo", run, "solve")["goal_id"]
    assert "bad.pages" in bridge.get_goal("demo", goal)["requirement"]


def test_reader_separates_undefined_term_from_step_jump():
    r = {"issues": []}
    shot = dict(name="01.png", document="document.docx", flow="第 1 頁")
    reader.issue(r, shot, "步驟 5", "步驟從 3 跳到 5，請確認中間是否漏了操作。", "看不懂")
    reader.issue(r, shot, "步驟 5", "步驟 5 缺少 QXP 系統的解釋", "看不懂", "解釋 QXP")
    reader.consolidate(r)
    assert len(r["issues"]) == 2
    assert (
        reader.trim("本機已指出：合計有誤。此問題已在本機發現中列出，不重複回報。") == "合計有誤。"
    )


def test_clipped_requested_date_is_required_but_unrelated_column_is_not():
    r = {"issues": []}
    shot = dict(name="01.png", document="table.xlsx", flow="營收")
    reader.issue(r, shot, "E 欄「日期」", "欄寬不夠")
    reader.issue(r, shot, "F 欄「備註」", "欄寬不夠")
    reader.blocked_information(r, dict(name="table.xlsx"), "核對每場結算日期")
    assert [i["severity"] for i in r["issues"]] == ["must", "note"]


@pytest.mark.parametrize(
    "label",
    [
        "",
        "本⾴刻意留白。",
        "此頁空白",
        "本頁留白",
        "This page intentionally left blank",
        "THIS PAGE IS INTENTIONALLY LEFT BLANK.",
    ],
)
def test_only_blank_page_labels_are_ignored(label):
    assert checks.intentional_blank(printed(label)[1])
    assert not checks.intentional_blank(printed(label + "\n步驟 4")[1])
    assert not checks.intentional_blank(dict(text=[], ocr="圖中的收據"))


def test_reader_omits_blank_evidence_even_when_model_reports_it(bridge, reader_job, monkeypatch):
    run, _, _ = reader_job

    @contextmanager
    def pages(browser, pdf):
        def draw(n):
            line = dict(
                text=("報到手冊", "本頁刻意留白", "閉店前")[n - 1],
                x=0,
                y=0.3,
                end=1,
                upright=True,
                size=16,
                ratio=8,
            )
            return dict(png=PNG + bytes([n]), text=[line], blank=False, images=[], hasBitmap=n == 3)

        yield 3, draw

    def ask(provider, model, prompt, images, *args):
        assert images == [PNG + b"\x01", PNG + b"\x03"]
        assert "王小姐" not in prompt
        return json.dumps(
            dict(
                tasks=[
                    dict(
                        page=2,
                        task="誰來報到？",
                        answer="「週六讀書會　王小姐 ２ 人」",
                        quote="週六讀書會 王小姐（2人）",
                    )
                ]
                * 2,
                issues=[
                    dict(
                        type="看不懂",
                        page=2,
                        quote="本頁刻意留白",
                        position="中央",
                        observed="用途不明",
                        expected="說明留白用途",
                    ),
                    dict(
                        type="死路", page=2, position="中央", observed="無內容", expected="補內容"
                    ),
                    dict(
                        type="卡住",
                        page=2,
                        quote="確認入場並傳送通知",
                        position="右方",
                        observed="按鈕不完整",
                        expected="調整大小",
                    ),
                ],
            )
        ), {}

    monkeypatch.setattr(reader_pdf, "pages", pages)
    monkeypatch.setattr(
        reader_pdf,
        "image_text",
        lambda *args: [{"text": "週六讀書會 王小姐2人 確認入場並傳送通知"}],
    )
    monkeypatch.setattr(experience_ai, "ask", ask)
    r = work(bridge, run)
    assert r["status"] == "done"
    assert len(r["issues"]) == 2 and all(i["flow"] == "第 3 頁" for i in r["issues"])
    assert all(
        f["blank_pages"] == ["第 2 頁"] and f["tasks"][0]["page"] == "第 3 頁" for f in r["reading"]
    )
    assert len(bridge.deferred_issues("demo")) == 2
    goal = bridge.experience_action("demo", run, "solve")["goal_id"]
    requirement = bridge.get_goal("demo", goal)["requirement"]
    assert "按鈕不完整" in requirement and "留白" not in requirement and "無內容" not in requirement


def test_reader_resolves_inline_excerpt_despite_generic_or_missing_quote():
    data = printed("報到手冊", "此頁空白", "報到畫面")
    data[3]["ocr"] = "週六讀書會 王小姐2人 確認入場並傳送通知"
    for field in ["answer", "observed", "position"]:
        item = dict(page=2, quote="報到", **{field: "請按「確認入場，並傳送通知」。"})
        assert reader.reader_locations.align(item, data) == (3, None)
        item["quote"] = "原文沒有這一句"
        assert reader.reader_locations.align(item, data) == (3, None)
    data[1]["ocr"] = data[3]["ocr"]
    assert reader.reader_locations.locate(data, dict(quote="確認入場並傳送通知")) is None


def test_all_blank_pages_skip_reader_call():
    f = {"name": "blank.pdf"}
    session = SimpleNamespace(
        report={"shots": [dict(document=f["name"], page=1, flow="第 1 頁")], "issues": []},
        save=lambda: None,
    )
    reader.evaluate(session, f, printed(""))
    assert f["complete"] and f["blank_pages"] == ["第 1 頁"] and not session.report["issues"]


def test_failed_export_runs_bounded_cleanup_for_the_same_copy(monkeypatch, tmp_path):
    calls = []

    def simulate(argv, cwd, prompt, timeout, cancelled, env):
        calls.append((argv, timeout))
        if len(calls) == 1:
            raise TimeoutError

    monkeypatch.setattr(reader_export, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(reader_export, "run_process", simulate)
    monkeypatch.setattr(reader_export, "mac_cache", lambda: tmp_path)
    monkeypatch.setattr(reader_office, "identity", lambda app: [1, 2])
    monkeypatch.setattr(reader_office, "inventory", lambda app: ["personal"])
    monkeypatch.setattr(reader_office, "mac_call", lambda app, op, path: calls.append((op, path)))
    path = tmp_path / "ccc-reader-pptx.pptx"
    with pytest.raises(TimeoutError):
        reader_export.convert("PowerPoint", None, path, path.with_suffix(".pdf"), lambda: False)
    assert calls[1:] == [("close", path)]
    assert calls[0][0][3] == str(path)
    assert "close copyRef" not in calls[0][0][2]
    script = reader_office.mac_script("PowerPoint", "close")
    assert "active presentation" not in script and "docName" not in script
    assert "full name of copyRef" in script.split("close copyRef")[0].splitlines()[-1]


def test_answer_confirms_second_reference_against_embedded_text():
    data = printed("依人數發放入場證", "本頁刻意留白", "報到與交班")
    data[3]["ocr"] = "週六讀書會 王小姐2人 確認入場並傳送通知"
    item = dict(
        page=1,
        quote="依人數發放入場證",
        answer="依人數發放。第 3 頁畫面顯示王小姐同行 2 人，因此應發 2 份入場證。",
    )
    assert reader.reader_locations.align(item, data) == (1, None)
    assert "第 3 頁" in item["answer"]
    assert (
        reader.reader_locations.locate(
            printed("營收", "每張（元）"), dict(quote="無法核對", answer="每張(元)欄顯示 600 元")
        )
        == 2
    )


@pytest.mark.parametrize(
    ("kind", "observed", "quote"),
    [
        ("死路", "按鈕延伸到頁面右邊界外，無法完成操作", "確認入場"),
        ("外觀瑕疵", "「知」字之後看不到", "確認入場並傳送通知"),
        ("卡住", "按鈕右側被遮住", ""),
        ("看不懂", "文字顯示不完整", "確認入場"),
        (None, None, None),
    ],
)
def test_clipped_control_card_is_stable_with_or_without_reader(kind, observed, quote):
    shot = dict(document="demo.pdf", name="03.png", flow="第 3 頁")
    r = {"issues": []}
    page = dict(
        text=[dict(text="RZK", x=0.08, y=0.65, end=0.18)],
        ocr_lines=[dict(text="確認入場並傳送通知", x=0.7, y=0.42, end=0.996, top=0.39)],
        images=[[0.07, 0.36, 1.17, 0.5]],
    )
    reader.issue(
        r,
        shot,
        "中間偏左",
        "圖片超出頁面邊界，部分內容看不到。",
        page=page,
        bounds=page["images"][0],
    )
    if kind:
        reader.issue(
            r, shot, "報名資料核對區塊右側按鈕", observed, kind, "移入頁內", page=page, quote=quote
        )
        assert r["issues"][-1]["bounds"] == [0.7, 0.39, 0.996, 0.42]
    reader.issue(r, shot, "交班", "RZK 沒解釋", "看不懂", "說明意思", page=page, quote="RZK")
    reader.consolidate(r)
    card, term = r["issues"]
    assert term["type"] == "看不懂"
    assert card["severity"] == "must" and card["type"] == "外觀瑕疵"
    assert "按鈕" in card["title"] and "按鈕" in card["position"]
    assert "圖片超出" in card["observed"] and experience_actions.needs_correction(card)
    if kind:
        assert card["position"] == "報名資料核對區塊右側按鈕"
        assert card["reader_note"] == observed


def test_reader_only_merges_adjacent_page_regions_and_matching_symptoms():
    shot = dict(document="demo.pdf", name="03.png", flow="第 3 頁")
    r = {"issues": []}
    page = dict(
        text=[
            dict(text="上方花紋", x=0.89, y=0.25, end=0.99),
            dict(text="下方圖樣", x=0.89, y=0.89, end=0.99),
        ]
    )
    for y in (0.26, 0.8):
        reader.issue(
            r,
            shot,
            "右側",
            "圖片超出頁面邊界，部分內容看不到。",
            page=page,
            bounds=[0.82, y, 1.05, y + 0.12],
        )
    reader.issue(r, shot, "上方裝飾", "右側看不到", "死路", "移入", page=page, quote="上方花紋")
    reader.issue(r, shot, "下方裝飾", "被裁掉", "死路", "移入", page=page, quote="下方圖樣")
    reader.issue(r, shot, "下方裝飾", "字太小", "死路", "加大", page=page, quote="下方圖樣")
    reader.consolidate(r)
    top, bottom, size = r["issues"]
    assert top["reader_note"] == "右側看不到" and bottom["reader_note"] == "被裁掉"
    assert size["layout"] == "size"
    assert experience_actions.list_status(dict(status="done", issues=r["issues"])) == {
        "small_issues": 3
    }


@pytest.mark.parametrize(
    "position,message,level",
    [
        ("標題", "對比太低", "must"),
        ("步驟 4", "字級太小", "must"),
        ("合計", "只看得到一部分", "must"),
        ("頁尾", "顏色太淡", "note"),
        ("角落小字", "字體太小", "note"),
        ("裝飾圖", "被遮住", "note"),
    ],
)
def test_layout_level_overrides_reader_classification(position, message, level):
    r = {"issues": []}
    for kind in ("死路", "外觀瑕疵"):
        reader.issue(
            r, dict(document="memo.pdf", name=kind, flow="第 1 頁"), position, message, kind, "改善"
        )
    assert [i["severity"] for i in r["issues"]] == [level, level]
    assert all(experience_actions.needs_correction(i) == (level == "must") for i in r["issues"])


def test_reader_failed_lookup_upgrades_only_the_affected_text():
    r = {"issues": []}
    for label in ["取件碼", "折扣碼"]:
        reader.issue(
            r, dict(document="memo.pdf", name="1", flow="第 1 頁"), "上方", f"「{label}」字太小"
        )
    file = dict(
        name="memo.pdf",
        tasks=[dict(page="第 1 頁", question="取件時的「取件碼」在哪？", answer="找不到")],
    )
    reader.blocked_information(r, file, "說明如何領取包裹")
    assert [i["severity"] for i in r["issues"]] == ["must", "note"]


def test_tesseract_groups_words_in_page_coordinates():
    ocr = "header\n1\t1\t0\t0\t0\t0\t0\t0\t100\t200\t-1\t\n"
    ocr += "5\t1\t1\t1\t1\t1\t71\t82\t10\t6\t99\t確認\n5\t1\t1\t1\t1\t2\t82\t81\t17\t8\t99\t入場\n"
    assert reader_pdf.tesseract_lines(ocr) == [
        dict(text="確認入場", x=0.71, y=0.445, top=0.405, end=0.99)
    ]


def test_reader_accepts_fullwidth_separator_without_rewriting_text_or_repair():
    from ccc_mcp.core.experience_session import Unfinished, parse_answer

    text = '{"tasks":["原文，保留"]，"issues":[]}'
    assert parse_answer(text, reading=True) == dict(tasks=["原文，保留"], issues=[])
    with pytest.raises(Unfinished):
        parse_answer(text)
    with pytest.raises(Unfinished):
        parse_answer('{"tasks":[]，"issues":}', reading=True)


def test_reader_groups_one_column_across_printed_pages_but_not_worksheets():
    r = {"issues": []}
    for name, tab, number in (("1", "週六", 1), ("2", "週六", 2), ("3", "週日", 1)):
        shot = dict(document="demo.xlsx", name=name, flow=f"工作表「{tab}」 · 第 {number} 頁")
        reader.issue(r, shot, "E 欄「日期」", "欄寬不夠", request="核對日期")
    reader.issue(r, shot, "F6", "右側被遮住", "死路", "加寬")
    reader.consolidate(r)
    saturday, sunday, other_column = r["issues"]
    assert saturday["also"][0]["shot"] == "2" and "also" not in sunday
    assert other_column["position"] == "F6" and other_column["severity"] == "note"


def test_reader_lookup_matches_region_without_shared_label():
    r = {"issues": []}
    shot = dict(document="demo.pdf", name="03.png", flow="第 3 頁")
    for y in [0.3, 0.7]:
        reader.issue(
            r, shot, "右側", "圖片超出頁面邊界，部分內容看不到。", bounds=[0.6, y, 1.2, y + 0.1]
        )
    reader.consolidate(r)
    task = dict(
        question="去哪領取？", answer="找不到", page="第 3 頁", bounds=[0.7, 0.32, 0.9, 0.35]
    )
    reader.blocked_information(r, dict(name="demo.pdf", tasks=[task]), "指南")
    assert [i["severity"] for i in r["issues"]] == ["must", "note"]
    assert len(experience_actions.groups(r["issues"])) == 2


def test_no_ocr_uses_actual_clipped_edge_instead_of_picture_origin():
    r = {"issues": []}
    shot = dict(document="book.pdf", name="3", flow="第 3 頁")
    page = dict(
        text=[dict(text="頁面文字", x=0.1, y=0.7, end=0.4, size=16, ratio=8, upright=True)],
        images=[[0.09, 0.34, 1.07, 0.51]],
        ocr_lines=[],
    )
    pos, description, bounds = next(checks.page_checks(page))
    assert pos == "右側"
    reader.issue(r, shot, pos, description, page=page, bounds=bounds)
    reader.issue(
        r,
        shot,
        "報名資料核對區塊右側的按鈕",
        "按鈕文字在頁面右邊界被切掉",
        "卡住",
        "完整顯示",
        page=page,
        quote="確認入場",
    )
    reader.consolidate(r)
    (card,) = r["issues"]
    assert card["severity"] == "must" and card["reader_note"] and "按鈕" in card["position"]


@pytest.mark.parametrize("suggestion", ["", "增加儲存格寬度以顯示日期。"])
def test_required_reader_cards_always_include_a_next_step(suggestion):
    r = {"issues": []}
    sheet = dict(document="a.xlsx", name="01.png", flow="工作表「營收」")
    doc = dict(document="b.pdf", name="02.png", flow="第 1 頁")
    reader.issue(
        r, sheet, "B 欄「日期」", "欄寬不夠，數字或日期只顯示成一排 #。", request="核對日期"
    )
    reader.issue(r, sheet, "D6", "D6 的公式顯示 #DIV/0!，這個結果無法使用。", "看不懂")
    reader.issue(r, sheet, "C9", "C9 的合計只加到 C7，漏掉了上一列的 C8。", "看不懂")
    reader.issue(r, doc, "步驟 4", "步驟從 2 跳到 4，請確認中間是否漏了操作。", "看不懂")
    reader.issue(r, doc, "右側按鈕", "圖片超出頁面邊界，部分內容看不到。")
    reader.issue(r, sheet, "B4", "日期只顯示 ####", "死路", suggestion)
    reader.issue(r, doc, "段落", "RZK 沒有解釋", "看不懂", "")
    reader.consolidate(r)
    assert len(r["issues"]) == 6
    assert all(
        experience_actions.needs_correction(i) and i["expected"].strip() for i in r["issues"]
    )
    width, error, total, gap, button, term = (i["expected"] for i in r["issues"])
    assert width == (suggestion or "加寬這一欄，讓內容完整顯示。")
    assert "公式" in error and "C8" in total and "步驟" in gap
    assert "按鈕" in button and "名詞" in term


def test_clipped_sentence_survives_merge_but_a_visible_sentence_is_not_flagged():
    r = {"issues": []}
    shot = dict(document="deck.pptx", name="04.png", flow="第 4 頁")
    text = "晚場由店長負責排班，活動結束前需確認名單。"
    line = dict(x=0.55, y=0.4, end=1.002, text=text[:16], size=20, ratio=9)
    page = dict(text=[line], images=[])
    slide = dict(geometry=[dict(outside=text)])
    for pos, desc, bounds in checks.page_checks(page, slide):
        reader.issue(r, shot, pos, desc, page=page, bounds=bounds)
    reader.issue(r, shot, "右側", "內容被切掉", "外觀瑕疵", "", page=page)
    reader.consolidate(r)
    (card,) = r["issues"]
    assert card["severity"] == "must" and "整句話" in card["expected"]
    assert card["title"] == "文字被切斷，讀者看不到完整內容"
    assert card["position"] == "右側的說明文字「晚場由店長負責排班…」"
    line.update(end=0.99, text=text)
    assert not list(checks.page_checks(page, slide))
    reader.issue(r, shot, "頁尾", "「本資料僅供內部人員參考」超出邊界")
    assert r["issues"][-1]["severity"] == "note"


@pytest.mark.parametrize(
    "app,shared,fail",
    [
        ("Word", False, False),
        ("Excel", False, True),
        ("PowerPoint", False, True),
        ("PowerPoint", True, False),
        ("PowerPoint", True, True),
    ],
)
def test_office_com_closes_just_the_export_copy(tmp_path, monkeypatch, app, shared, fail):
    import sys
    from unittest.mock import MagicMock, Mock

    monkeypatch.setattr(reader_windows.psutil, "process_iter", lambda attrs: [])
    office = MagicMock(AutomationSecurity=2)
    path = tmp_path / "copy"
    doc = Mock(FullName=str(path))
    for group in (office.Documents, office.Workbooks, office.Presentations):
        group.Open.return_value = doc
        group.Count = int(shared)
    if fail:
        doc.SaveCopyAs.side_effect = doc.ExportAsFixedFormat.side_effect = OSError("save")
    client = Mock()
    client.DispatchEx.return_value = office
    if not shared:
        client.GetActiveObject.side_effect = OSError()
    monkeypatch.setitem(sys.modules, "win32com", SimpleNamespace(client=client))
    monkeypatch.setitem(sys.modules, "win32com.client", client)
    monkeypatch.setitem(sys.modules, "pywintypes", SimpleNamespace(com_error=OSError))
    with reader_windows.application(app) as (instance, docs):

        def export():
            reader_windows.export_copy(app, instance, docs, path, tmp_path / "out.pdf", tmp_path)

        if fail:
            with pytest.raises(OSError, match="save"):
                export()
        else:
            export()
    doc.Close.assert_called_once()
    if shared:
        office.Quit.assert_not_called()
        assert office.AutomationSecurity == 2
    else:
        office.Quit.assert_called_once()


@pytest.mark.parametrize("already_open", [True, False])
def test_cancelled_mac_conversion_only_quits_an_owned_empty_app(
    tmp_path, monkeypatch, already_open
):
    calls = []

    def run(argv, *args, **kwargs):
        calls.append(argv[2])
        if len(calls) == 1:
            raise reader_export.BridgeError("stopped")

    monkeypatch.setattr(reader_export, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(reader_export, "mac_cache", lambda: tmp_path)
    monkeypatch.setattr(
        reader_office, "identity", lambda app: [1, 2] if already_open or calls else None
    )
    monkeypatch.setattr(reader_office, "inventory", lambda app: [])
    monkeypatch.setattr(
        reader_office,
        "mac_call",
        lambda app, op, *args: calls.append(reader_office.mac_script(app, op)),
    )
    monkeypatch.setattr(reader_export, "run_process", run)
    path = tmp_path / "copy.key"
    with pytest.raises(reader_export.BridgeError):
        reader_export.convert("Keynote", None, path, path.with_suffix(".pdf"), lambda: True)
    main, cleanup, *exit_scripts = calls
    assert "quit" not in main and "file of copyRef" in cleanup
    assert exit_scripts == ([] if already_open else [reader_office.mac_script("Keynote", "quit")])
    assert "if (count of documents) is 0 then quit" in reader_office.mac_script("Keynote", "quit")


def test_mac_inventory_missing_user_file_blocks_export(monkeypatch, tmp_path):
    paths = iter([["user.pptx", "second.pptx"], ["second.pptx"]])
    monkeypatch.setattr(reader_export, "mac_cache", lambda: tmp_path)
    monkeypatch.setattr(reader_office, "identity", lambda app: [1, 2])
    monkeypatch.setattr(reader_office, "inventory", lambda app: next(paths))
    monkeypatch.setattr(reader_office, "mac_call", lambda *args: None)
    monkeypatch.setattr(reader_export, "run_process", lambda *args, **kw: None)
    with pytest.raises(reader_export.RenderError, match="office_lost"):
        reader_export.mac_convert(
            "PowerPoint", tmp_path / "copy.pptx", tmp_path / "out.pdf", lambda: False
        )
    entry = json.loads((tmp_path / "documents.jsonl").read_text())
    assert entry["missing"] == ["user.pptx"] and entry["after"] == ["second.pptx"]


def test_office_lease_extends_but_never_quits_reopened_app(monkeypatch, tmp_path):
    now = 100
    calls = []
    proc = [9, 50]
    monkeypatch.setattr(reader_office, "identity", lambda app: proc)
    monkeypatch.setattr(reader_office, "time", SimpleNamespace(time=lambda: now))
    monkeypatch.setattr(reader_office, "mac_call", lambda *args: calls.append(args))
    monkeypatch.setattr(
        reader_office.subprocess, "Popen", lambda *args, **kwargs: calls.append("watch")
    )
    reader_office.keep("Word", tmp_path, None, False)
    now += 100
    reader_office.keep("Word", tmp_path, proc, False)
    assert reader_office.retire("Word", tmp_path, now=280) == 100
    assert reader_office.retire("Word", tmp_path, now=380) == 0
    assert calls == ["watch", ("Word", "quit")]
    reader_office.keep("Word", tmp_path, None, False)
    proc = [9, 300]
    reader_office.retire("Word", tmp_path, force=True)
    assert calls[-1] == "watch"


def test_background_word_inventory_requires_independent_confirmation(monkeypatch):
    monkeypatch.setattr(reader_office, "identity", lambda app: [1, 2])
    monkeypatch.setattr(reader_office, "mac_call", lambda *args: "1" + chr(30))
    monkeypatch.setattr(reader_office, "time", SimpleNamespace(sleep=lambda delay: None))
    files = [SimpleNamespace(path="personal.docx")]
    monkeypatch.setattr(
        reader_office.psutil, "Process", lambda pid: SimpleNamespace(open_files=lambda: files)
    )
    assert reader_office.inventory("Word") == ["personal.docx"]
    files.clear()
    with pytest.raises(OSError):
        reader_office.inventory("Word")


def test_reader_locates_visible_part_of_clipped_text():
    line = dict(text="晚場由店長負責排班，活動結束前需確", x=0.60, y=0.5, end=1.15, size=16)
    assert checks.text_location(line) == "右側的說明文字「晚場由店長負責排班…」"
    assert checks.location(0.1, 0.1) == "左側上方"
    assert checks.location(0.5, 0.5) == "中間"
    assert checks.location(0.9, 0.9) == "右側下方"


def test_com_reference_changed_after_export_is_never_closed(tmp_path):
    from unittest.mock import MagicMock

    docs = MagicMock()
    doc = docs.Open.return_value
    source = tmp_path / "copy.pptx"
    doc.FullName = str(source)

    def switch(*args):
        doc.FullName = str(tmp_path / "my-deck.pptx")

    doc.SaveCopyAs.side_effect = switch
    with pytest.raises(reader_export.RenderError, match="office_copy"):
        reader_windows.export_copy(
            "PowerPoint", MagicMock(), docs, source, tmp_path / "copy.pdf", tmp_path
        )
    doc.Close.assert_not_called()


def test_windows_office_reuses_private_session_until_stop(tmp_path, monkeypatch):
    import sys
    from unittest.mock import Mock

    tokens = iter(["a", "b", "stop"])
    job = tmp_path / "Excel.job"
    job.write_text(next(tokens))
    opened = []

    @contextmanager
    def application(app):
        opened.append(app)
        yield None, None
        opened.append("exit")

    def wait(event, delay):
        assert delay == 180000
        job.write_text(next(tokens))
        return 0

    export = Mock()
    monkeypatch.setitem(
        sys.modules,
        "win32event",
        SimpleNamespace(CreateEvent=Mock(), WaitForSingleObject=wait, WAIT_OBJECT_0=0),
    )
    monkeypatch.setattr(reader_office, "cache", lambda: tmp_path)
    monkeypatch.setattr(reader_windows, "validate", lambda source: None)
    monkeypatch.setattr(reader_windows, "application", application)
    monkeypatch.setattr(reader_windows, "export_copy", export)
    reader_windows.serve("Excel")
    assert opened == ["Excel", "exit"] and export.call_count == 2
    assert not (tmp_path / "Excel.json").exists()


def test_existing_open_copy_is_not_replaced(mac_export, tmp_path, monkeypatch):
    mac_export.mkdir()
    source = mac_export / "ccc-reader-pptx.pptx"
    source.write_bytes(b"still in use")
    monkeypatch.setattr(reader_office, "identity", lambda app: [1, 2])
    monkeypatch.setattr(reader_office, "inventory", lambda app: [str(source)])
    monkeypatch.setattr(reader_office, "mac_call", lambda *args: "modified")
    with pytest.raises(reader_export.RenderError, match="office_open"):
        reader_export.export(tmp_path / "other.pptx", lambda: False)
    assert source.read_bytes() == b"still in use"


@pytest.mark.parametrize("reopened", [True, False])
def test_slow_office_quit_rechecks_ownership_before_retry(monkeypatch, tmp_path, reopened):
    import subprocess

    path = tmp_path / "Excel.json"
    proc = [21, 33]
    path.write_text(json.dumps(dict(process=proc, until=10)))
    calls = []

    def slow(app, op):
        assert path.exists()
        calls.append(op)
        if len(calls) == 1:
            if reopened:
                proc[1] += 10
            raise subprocess.TimeoutExpired("osascript", 8)

    monkeypatch.setattr(reader_office, "identity", lambda app: proc)
    monkeypatch.setattr(reader_office, "mac_call", slow)
    monkeypatch.setattr(reader_office, "time", SimpleNamespace(sleep=lambda delay: None))
    assert reader_office.retire("Excel", tmp_path, now=20) == 0
    assert not path.exists() and calls == ["quit"] * (1 if reopened else 2)


@pytest.mark.parametrize("suffix", ["pptx", "xlsx", "docx"])
@pytest.mark.parametrize("on_disk", [False, True])
def test_recover_saved_office_copy_even_if_disk_file_gone(
    suffix, on_disk, mac_export, monkeypatch, tmp_path
):
    app = reader_export.OFFICE["." + suffix]
    source = mac_export / f"ccc-reader-{suffix}.{suffix}"
    original = tmp_path / source.name
    original.write_bytes(b"my own document")
    if on_disk:
        mac_export.mkdir()
        source.write_bytes(b"stale")
    opened = [str(original), str(source)]
    calls = []

    def close(tool, op, path):
        assert (tool, op, str(path)) == (app, "close", str(source))
        calls.append(op)
        opened.remove(str(path))

    def convert(argv, cwd, *args, **kwargs):
        assert opened == [str(original)] and source.read_bytes() == original.read_bytes()
        calls.append("export")
        opened.append(str(source))
        Path(argv[-1]).write_bytes(b"%PDF-result")

    monkeypatch.setattr(reader_office, "mac_call", close)
    monkeypatch.setattr(reader_office, "identity", lambda app: [1, 2])
    monkeypatch.setattr(reader_office, "inventory", lambda app: list(opened))
    monkeypatch.setattr(reader_export, "run_process", convert)
    assert reader_export.export(original, lambda: False) == (app, b"%PDF-result")
    assert calls == ["close", "export", "close"]
    assert opened == [str(original)] and original.read_bytes() == b"my own document"
    assert not list(mac_export.iterdir())
    script = reader_office.mac_script(app, "close")
    assert (
        script.index("saved of copyRef")
        < script.index("full name of copyRef")
        < script.index("close copyRef")
    )
    assert "active " not in script


@pytest.mark.parametrize("failure", ["initial", "close", "inventory", "busy"])
def test_office_tries_to_close_on_timeout_or_inventory_error(monkeypatch, tmp_path, failure):
    import subprocess

    source = tmp_path / "ccc-reader-xlsx.xlsx"
    calls = []

    def close(app, op, target):
        assert op == "close" and str(target) == str(source)
        calls.append(op)
        if failure == "busy" or (failure == "close" and calls.count(op) == 1):
            raise subprocess.TimeoutExpired("osascript", 3)

    def inventory(app):
        calls.append("list")
        if failure == "busy" or failure == "initial" and len(calls) == 1:
            raise subprocess.TimeoutExpired("osascript", 8)
        if failure == "inventory" and len(calls) == 3:
            raise OSError("unavailable")
        return [str(source)] if failure == "close" and len(calls) == 3 else []

    def export(*args, **kwargs):
        raise TimeoutError()

    monkeypatch.setattr(reader_export, "mac_cache", lambda: tmp_path)
    monkeypatch.setattr(reader_export, "run_process", export)
    monkeypatch.setattr(reader_office, "identity", lambda app: [1, 2])
    monkeypatch.setattr(reader_office, "mac_call", close)
    monkeypatch.setattr(reader_office, "inventory", inventory)
    if failure in ("busy", "initial"):
        with pytest.raises(reader_export.RenderError, match="office_busy"):
            reader_export.mac_convert("Excel", source, tmp_path / "out.pdf", lambda: False)
    else:
        with pytest.raises(TimeoutError):
            reader_export.mac_convert("Excel", source, tmp_path / "out.pdf", lambda: False)
    assert calls.count("close") == (1 if failure == "initial" else 2)


def test_office_matching_keeps_the_full_path_and_case():
    target = "/tmp/café/ccc-reader-xlsx.xlsx"
    actual = "/private/tmp/cafe\u0301/ccc-reader-xlsx.xlsx"
    assert reader_office.copy_paths(
        [actual, target.upper(), "/private" + target.replace("café", "personal")], target
    ) == [actual]
    assert reader_office.copy_paths(["/private/Users/user/a.xlsx"], "/Users/user/a.xlsx") == []


@pytest.mark.parametrize(
    "app,name,next_name",
    [
        ("Excel", "活頁簿1", "活頁簿2"),
        ("Excel", "Book1", "Book2"),
        ("Excel", "Classeur 1", "Classeur 2"),
        ("Word", "Document1", "Document2"),
    ],
)
def test_office_reopens_only_a_verified_replaced_startup_window(
    monkeypatch, tmp_path, app, name, next_name
):
    opened = [name]
    calls = []
    source = tmp_path / "copy"

    def export(argv, *args, **kwargs):
        script = argv[2]
        assert argv[-1] == name
        assert script.index("path of initialDoc") < script.index("open sourceFile")
        assert script.index("saved of initialDoc") < script.index("open sourceFile")
        assert script.index('proof & "replaced"') > script.index("open sourceFile")
        assert (
            "formula of rg" in script if app == "Excel" else "text object of initialDoc" in script
        )
        opened[:] = [str(source)]
        return "pathless saved empty replaced\n", ""

    def apple(tool, action, *args):
        assert tool == app
        calls.append(action)
        if action == "close":
            assert args == (source,)
            opened.remove(str(source))
        elif action == "reopen":
            assert not opened
            opened.append(next_name)

    monkeypatch.setattr(reader_export, "mac_cache", lambda: tmp_path)
    monkeypatch.setattr(reader_office, "identity", lambda app: [1, 2])
    monkeypatch.setattr(reader_office, "inventory", lambda app: opened.copy())
    monkeypatch.setattr(reader_office, "mac_call", apple)
    monkeypatch.setattr(reader_export, "run_process", export)
    reader_export.mac_convert(app, source, tmp_path / "out.pdf", lambda: False)
    assert calls == ["close", "reopen"]
    entry = json.loads((tmp_path / "documents.jsonl").read_text())
    assert entry["before"] == entry["replaced"] == [name] and entry["replaced_by"] == app
    assert entry["after"] == [next_name] and entry["missing"] == [] and not entry["error"]


@pytest.mark.parametrize(
    "name,proof",
    [
        ("Book1", "pathless saved replaced"),  # has content
        ("Book1", "pathless replaced"),  # unsaved edits
        ("Book1", "saved empty replaced"),  # path reported even though the name was bare
        ("Book1", "pathless saved empty"),  # was still open after opening the copy
        ("Book1", ""),  # failed to verify
        ("/personal/Book1", "pathless saved empty replaced"),
        ("Book1.xlsx", "pathless saved empty replaced"),
        ("Book2", "pathless saved empty replaced"),
        ("預算1", "pathless saved empty replaced"),
    ],
)
def test_office_missing_window_stays_protected_without_all_startup_evidence(
    monkeypatch, tmp_path, name, proof
):
    paths = iter([[name], []])
    actions = []
    monkeypatch.setattr(reader_export, "mac_cache", lambda: tmp_path)
    monkeypatch.setattr(reader_office, "identity", lambda app: [1, 2])
    monkeypatch.setattr(reader_office, "inventory", lambda app: next(paths))
    monkeypatch.setattr(reader_office, "mac_call", lambda app, op, *args: actions.append(op))
    monkeypatch.setattr(reader_export, "run_process", lambda *args, **kwargs: (proof, ""))
    with pytest.raises(reader_export.RenderError, match="office_lost"):
        reader_export.mac_convert("Excel", tmp_path / "copy", tmp_path / "out.pdf", lambda: False)
    assert actions == ["close"]
    entry = json.loads((tmp_path / "documents.jsonl").read_text())
    assert entry["missing"] == [Path(name).name] and "replaced" not in entry


@pytest.mark.parametrize("name", ["Book1", "/personal/other.xlsx"])
def test_office_never_adds_a_blank_to_an_occupied_window(monkeypatch, tmp_path, name):
    paths = iter([["Book1"], [name]])
    actions = []
    monkeypatch.setattr(reader_export, "mac_cache", lambda: tmp_path)
    monkeypatch.setattr(reader_office, "identity", lambda app: [1, 2])
    monkeypatch.setattr(reader_office, "inventory", lambda app: next(paths))
    monkeypatch.setattr(reader_office, "mac_call", lambda app, op, *args: actions.append(op))
    monkeypatch.setattr(
        reader_export, "run_process", lambda *args, **kw: ("pathless saved empty replaced", "")
    )
    reader_export.mac_convert("Excel", tmp_path / "copy", tmp_path / "out.pdf", lambda: False)
    assert actions == ["close"]
    entry = json.loads((tmp_path / "documents.jsonl").read_text())
    assert ("replaced" in entry) == (name != "Book1")
    assert not entry["missing"]
