import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from browser_driver import find_chrome
from clean_machine import real_environment

from ccc_mcp.core import design_checks as design
from ccc_mcp.core import experience, reader_layout, visual_delivery
from ccc_mcp.interfaces import walk


@pytest.mark.parametrize(
    "text",
    ["製作一份 Excel 試算表", "做一張海報", "製作影片", "寫一個 PDF 解析程式", "設計一張圖片"],
)
def test_no_direction_on_unrelated_work(text):
    assert not visual_delivery.direction(text)


@pytest.mark.parametrize(
    "request_text",
    ["做一個預約頁", "製作給主管的簡報", "製作一份 PDF 文件", "設計 Apple Pages 文件"],
)
def test_direction_follows_builder_and_goal(request_text):
    assert not visual_delivery.direction(request_text)
    summary = f"設計方向：讓「{request_text}」的重點容易找到。\n設計方向：給「虛構的觀眾」看。"
    lines = visual_delivery.direction(request_text, {"summary": summary})
    assert lines == [f"讓「{request_text}」的重點容易找到。"]
    brief = visual_delivery.brief(visual_delivery.formats(request_text), request_text, points=lines)
    assert brief.startswith("Preserve existing style")
    assert all(line in brief for line in lines)
    assert not visual_delivery.direction("整理本季資料", {"phases": [{"outputs": ["deck.pptx"]}]})


def test_old_colors_and_gradient_survive_title_edits(bridge, human):
    root = Path(bridge.project("demo")["root"])
    page = root / "index.html"
    html = """<style>main{background:linear-gradient(90deg,#8433ff,#0066ff)}
    h1{color:red}a{color:blue}p{color:green}b{color:purple}</style><main><h1>原標題</h1></main>"""
    page.write_text(html, encoding="utf8")
    ident = bridge.create_task("demo", "幫我改首頁的標題")["id"]
    session = SimpleNamespace(hub=bridge, project="demo", kind="task", work=ident, root=root)
    page.write_text(html.replace("原標題", "新標題"), encoding="utf8")
    assert not design.eligible(session)
    page.write_text(
        html.replace("原標題", "新標題").replace("<main>", '<main style="padding:13px">'),
        encoding="utf8",
    )
    rules = design.eligible(session)
    assert "spacing" in rules and not rules.intersection({"gradient", "colors", "fonts"})


def test_existing_document_typography_is_not_a_new_defect(tmp_path):
    file = tmp_path / "notes.docx"

    def write(title, face):
        with zipfile.ZipFile(file, "w") as z:
            z.writestr("word/document.xml", f'<w:rFonts w:ascii="{face}"/><w:t>{title}</w:t>')
        return {file.name: design.signature(file)}

    before = write("first", "A")
    assert not design.new_rules(before, write("second", "A"))
    assert design.new_rules(before, write("second", "B")) == {"fonts"}


def test_design_never_changes_acceptance_or_sends_patterns_for_repair():
    report = {"status": "done", "issues": []}
    for key in ("glass", "layouts", "fonts", "colors", "gradient", "alignment"):
        design.add(
            report,
            dict(name="01.png", flow="x", width=375),
            dict(type="design_" + key, text="x", value=9, limit=1, score=len(key)),
            design.ORDER,
        )
        assert all(h[0] in design.METRICS for h in design.repair_hints(report))
    assert [i["kind"] for i in report["design"]] == ["alignment", "gradient", "layouts"]
    assert experience.delivery_state("COMPLETED", report) == "COMPLETED"
    assert report["issues"] == []


def test_reader_detects_consecutive_not_separated_slides_and_skips_blank_pages():
    def page(left=0.1):
        return {
            "text": [
                dict(text="topic", x=left, end=0.9, y=y, family="ABCDEF+Arial-BoldMT", size=22)
                for y in [0.1, 0.4, 0.7]
            ]
        }

    pages = {1: page(), 2: page(), 3: page()}
    assert [m[1] for m in reader_layout.design_findings(pages, True)] == ["layouts"]
    pages[2] = {"text": [{"text": "本頁刻意留白"}]}
    assert not list(reader_layout.design_findings(pages, True))
    pages[2] = page(0.19)
    assert [m[1] for m in reader_layout.design_findings(pages)] == ["margins"]
    pages[2]["text"][0].update(text="• Useful", level=1)
    pages[2]["text"][1].update(level=3)
    pages[2]["icons"] = [(0.15, 0.1)]
    assert "icons" in {m[1] for m in reader_layout.design_findings(pages, True)}
    assert "headings" in {m[1] for m in reader_layout.design_findings(pages)}


@pytest.mark.integration
def test_browser_measures_visible_styles_without_counting_a_hidden_palette():
    from playwright.sync_api import sync_playwright

    if not (chrome := find_chrome()):
        pytest.skip("A local Chrome or Edge is needed for computed styles")
    with sync_playwright() as pw:
        browser = walk.launch_browser(pw, chrome, real_environment())
        try:
            page = browser.new_page()
            block = "".join(
                f'<div style="color:rgb(0,0,{80 + i * 10});font-size:{18 + i}px;padding:{4 * i + 1}px">X</div>'
                for i in range(1, 11)
            )
            page.set_content(f"<div hidden>{block}</div>")
            assert not page.evaluate(walk.CHECKS)
            page.set_content(
                "<style>body{margin:0}main{background:linear-gradient(#8539fa,#2244ff)}</style>"
                '<div>One</div><div style="margin-left:2px">Two</div><main> </main>' + block
            )
            page.locator("main").evaluate("e=>e.style.height='40px'")
            cards = {m["type"]: m for m in page.evaluate(walk.CHECKS)}
            assert {
                "design_colors",
                "design_sizes",
                "design_spacing",
                "design_gradient",
                "design_alignment",
            } <= cards.keys()
            assert (
                cards["design_gradient"]["advisory"] and cards["design_alignment"]["value"] == "2px"
            )
            assert (
                cards["design_colors"]["scope"] == "page" and not cards["design_colors"]["targets"]
            )
            assert len(cards["design_spacing"]["values"]) >= 9
        finally:
            browser.close()


def test_recheck_only_visits_measured_width_without_an_extra_model_call(monkeypatch):
    from ccc_mcp.core.experience_session import Session

    session = Session.__new__(Session)
    session.hub, session.project, session.run, session.root = None, "demo", "check", None
    session.report = {"issues": [], "shots": [], "steps": []}
    session.choose = session.save = lambda: None
    calls = []
    monkeypatch.setattr(design, "eligible", lambda s: set(design.ORDER))
    monkeypatch.setattr(walk, "Walk", lambda *a, **kw: SimpleNamespace(shots=0))
    session.local = lambda widths: calls.append(widths)

    def inspect():
        design.add(
            session.report,
            dict(name="01.png", flow="open", width=375),
            dict(type="design_colors", text="x", value=8, limit=3),
            session.design_rules,
        )

    session.inspect = inspect
    repairs = []

    def repair(files):
        repairs.append(design.repair_hints(session.report))
        return True

    session.try_repair = repair
    session.run_browser(None, {})
    assert repairs == [[("colors", "x", 8, 3)]]
    assert calls == [[1280, 375], [375]]
    assert session.report["initial_design"] and not session.report["design"]
    assert not session.report["issues"]


@pytest.mark.parametrize(
    "request_text", ["做寵物美容店的預約網頁", "做音樂教室的網頁", "預約網頁", "報名網頁"]
)
def test_short_web_request_runs_visual_checks(request_text):
    assert visual_delivery.formats(request_text) == ["ui"]


def test_repair_only_receives_new_colors(bridge, human):
    root = Path(bridge.project("demo")["root"])
    f = root / "index.html"
    f.write_text("<style>body{color:#225599}</style>")
    task = bridge.create_task("demo", "修改網頁")["id"]
    f.write_text("<style>body{color:#225599}h1{color:#9900ff}</style>")
    session = SimpleNamespace(hub=bridge, project="demo", work=task, kind="task", root=root)
    allowed = design.eligible(session)
    report = {}
    measure = dict(
        type="design_colors",
        scope="page",
        text="",
        value="9",
        limit="8",
        values=["#225599", "#9900ff"],
    )
    design.add(
        report, dict(name="01.png", flow="open", width=375), measure, allowed, session.design_added
    )
    assert report["design"][0]["measure"]["added"] == ["#9900ff"]
    assert "#9900ff" in str(design.repair_hints(report))
    assert "#225599" not in str(design.repair_hints(report))


@pytest.mark.integration
def test_realistic_spacing_and_large_template_surfaces_have_independent_budgets():
    from playwright.sync_api import sync_playwright

    if not (chrome := find_chrome()):
        pytest.skip("A local Chrome or Edge is needed for computed styles")
    with sync_playwright() as pw:
        browser = walk.launch_browser(pw, chrome, real_environment())
        try:
            page = browser.new_page()
            formal = "".join(
                f'<div style="margin-left:{i % 2}px;padding-right:{i * 4}px;color:rgb(0,0,{100 + i % 8})">Title</div>'
                for i in range(22)
            )
            template = """<style>*{margin:0}main{height:52vh;text-align:center;background:linear-gradient(#9033ee,#1144ff)}strong{color:transparent;background:linear-gradient(red,blue);background-clip:text}button{box-shadow:0 0 12px red}</style><main><h1>✨ Hello</h1><p><strong>Template</strong></p></main><button>Try</button>"""
            for width in (1280, 375):
                page.set_viewport_size(dict(width=width, height=920))
                page.set_content(formal)
                assert not [
                    m for m in page.evaluate(walk.CHECKS) if m["type"].startswith("design_")
                ]
                independent = "".join(
                    f'<section><div style="padding:{v}px">Title</div></section>'
                    for v in (8, 12, 22, 56, 63, 6, 17, 11, 21, 4, 44)
                )
                page.set_content(independent)
                assert "design_spacing" not in {m["type"] for m in page.evaluate(walk.CHECKS)}
                page.set_content(
                    template
                    + "".join(
                        f'<p style="color:rgb({130 + 7*i},222,222)">Line {i}</p>' for i in range(16)
                    )
                )
                results = page.evaluate(walk.CHECKS)
                cards = [m for m in results if m["type"].startswith("design_")]
                assert len(results) - len(cards) == 10
                assert {"design_gradient", "design_hero"} <= {c["type"] for c in cards[:3]}
                assert "design_glow" in [m["type"] for m in cards]
        finally:
            browser.close()


def test_queued_export_is_cancellable_and_serializes_different_documents(tmp_path):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from ccc_mcp.adapters.reader_export import RenderError, queued_export

    lock = tmp_path / "office.lock"
    entered = threading.Event()

    def second():
        entered.set()
        with queued_export(lock, lambda: False):
            return True

    with ThreadPoolExecutor(1) as pool:
        with queued_export(lock, lambda: False):
            job = pool.submit(second)
            assert entered.wait(5)
            with pytest.raises(RenderError, match="stopped"):
                with queued_export(lock, lambda: True):
                    pytest.fail("cancelled")
            assert not job.done()
        assert job.result(5)


def test_analysis_quotes_are_verified_and_shared_without_inventing_audience():
    req = "給店長的排班簡報，語氣務實。"
    summary = "設計依據：「店長」「務實」「不存在」\n設計方向：比較晚班人數。\n設計方向：用表格對齊時段。"
    points = visual_delivery.direction(req, {"summary": summary})
    assert len(points) == 2 and all(p.startswith("「店長」 「務實」") for p in points)
    assert not visual_delivery.story(req, "設計依據：「客人」\n設計方向：安排一張照片。")


@pytest.mark.parametrize(("text", "expected"), [
    ("pdf 菜單", ["pdf"]),
    ("做給店長的簡報，語氣務實，交代晚場排班成本。", ["slides"]),
    ("製作給長輩的 Word 用藥紀錄表，感覺親切、安心。", ["word"]),
    ("替店面寫一個 Word 解析工具", []),
])
def test_direction_is_available_to_the_requested_document_type(text, expected):
    assert visual_delivery.formats(text) == expected


def test_explicit_web_edits_and_project_layout_edits(bridge):
    for text in ("在現有的 index.html 頁尾加上『營業時間與門市地址』區塊，沿用現有樣式",
                 "在 index.html 加一段客戶評價", "幫我把導覽列改成固定在上方", "做 dashboard 介面",
                 "調整 card.vue", "更新 nav.jsx", "Header.tsx"):
        assert visual_delivery.formats(text) == ["ui"]
    root = Path(bridge.project("demo")["root"])
    request = "加一段客戶評價"
    assert not visual_delivery.formats(request, root=root)
    (root / "index.html").write_text("<h1>Menu</h1>")
    assert visual_delivery.formats(request, root=root) == ["ui"]
    assert not visual_delivery.formats("修正 API 回傳代碼", root=root)
    task = bridge.create_task("demo", request)["id"]
    assert "ui" in bridge.build_handoff("demo", "SA", task)["content"]["visual_formats"]


@pytest.mark.integration
def test_footer_only_reports_new_values_in_already_busy_theme(bridge):
    chrome = find_chrome()
    if not chrome:
        pytest.skip("Chrome or Edge required")
    from playwright.sync_api import sync_playwright
    root = Path(bridge.project("demo")["root"])
    f = root / "index.html"
    old = "".join(f'<div style="padding:{4*(i+1)}px;color:#22{i%9:02x}99;font-family:face{i%5}">item</div>'
                  for i in range(16))
    f.write_text(old)
    task = bridge.create_task("demo", "在 index.html 加一段客戶評價")["id"]
    s = SimpleNamespace(hub=bridge, project="demo", work=task, kind="task", root=root)
    with sync_playwright() as pw:
        b = walk.launch_browser(pw, chrome, real_environment())
        try:
            page = b.new_page(viewport=dict(width=375,height=400))
            for css,expected in [("face0;color:#220099",{}),("Impact;color:#d0167a",{"fonts":["impact"],"colors":["#d0167a"]})]:
                f.write_text(old+f'<footer style="font-family:{css}">Footer</footer>')
                page.goto(f.as_uri())
                allowed = design.eligible(s)
                report = {}
                for m in page.evaluate(walk.CHECKS, True):
                    if m["type"].startswith("design_"):
                        design.add(report,dict(name="01.png",flow="open",width=375),m,allowed,s.design_added,s.design_before)
                assert {k:v for k,v,*_ in design.repair_hints(report)} == expected
                assert all(c["measure"]["inconsistent"] for c in report.get("design",[]))
        finally:
            b.close()


def test_font_override_only_removes_isolated_new_font_rules():
    old = "<style>body{color:red}</style>"
    extra = "<style>" + "".join(
        f"{tag}{{font-family:{name},sans-serif!important}}"
        for tag, name in zip(("p", "li", "button"), ("Verdana", "Georgia", "Tahoma"))
    ) + "</style>"
    report = dict(design=[dict(kind="fonts", advisory=False, document=None,
                               measure=dict(value=4, limit=2, text="fonts"))])

    def plan(block=extra, request="做個咖啡店網站", added=None):
        return design.font_override({"i": old + block + "</head>"}, "i", request, report, added)

    assert plan()["edits"] == [dict(path="i", old=extra, new="")]
    assert not plan(request="Please use Georgia")
    assert not plan(added={"fonts": {"verdana", "georgia"}})
    assert not plan(extra.replace("</style>", "a{color:red}</style>"))


def test_mirrored_pages_and_minor_inconsistent_indents():
    def page(x):
        return dict(text=[dict(text="topic", x=x, end=x+.3, y=y, size=20) for y in [.1, .3, .5]])

    for delta in (.02, .05, .49, .55):
        findings = reader_layout.design_findings({1:page(.05), 2:page(.05+delta)}, True)
        assert any(item[1] == "margins" for item in findings) == (delta <= .05)
    for delta, expected in ((.015000001, set()), (.0153, {("1.53%", "1.5%")})):
        findings = reader_layout.design_findings({1:page(.05), 2:page(.05+delta)}, True)
        assert {(value, limit) for _, kind, _, value, limit in findings if kind == "margins"} == expected


def test_test_only_html_work_does_not_get_design_brief():
    assert not visual_delivery.formats("在 tests 加一個 index.html 結構測試")
    assert "ui" in visual_delivery.formats("修改 index.html 版面並加上結構測試")


def test_alternating_text_columns_ignore_centre_slide_and_footer():
    def page(start, right):
        return dict(text=[dict(text="文字", x=start, end=right, y=y, size=18) for y in [.2,.4,.6]] +
                         [dict(text="註記", x=.45, end=.55, y=.94, size=10)])
    data = {1:page(.06,.33), 2:page(.33,.67), 3:page(.52,.785)}
    assert not [item for item in reader_layout.design_findings(data, True) if item[1] == "margins"]
    data[4] = page(.09,.36)
    assert [item for item in reader_layout.design_findings(data, True) if item[1] == "margins"]
    phase = dict(title="製作簡報", outputs=["recruit.pptx", "報名頁，含電話"])
    assert visual_delivery.phase_formats(phase) == ["slides"]
    phase["outputs"][0] = "recruit.pptx（實際檔案）"
    assert visual_delivery.phase_formats(phase) == ["slides"]
    phase["outputs"].append("register.html")
    assert "ui" in visual_delivery.phase_formats(phase)


def test_css_changes_limited_to_measured_properties_and_targets():
    from ccc_mcp.core.repair_scope import allows

    text = '<style>.title{color:#ccc}.other{color:#ccc}</style><p class="sr-only" id="live">通知</p>'
    issue = {"measure": {"type": "contrast", "scope": [".title"]}}

    def accepted(new):
        return allows({"index.html":text}, {"index.html":new}, [issue], [])

    ok = text.replace("#ccc", "#111", 1)
    assert accepted(ok)
    assert not accepted(ok.replace("sr-only", "visible"))
    assert not accepted(ok.replace("通知", "其他通知"))
    assert not accepted(ok.replace("#ccc", "#333"))
    assert not accepted(ok.replace("#111", "#111;display:block"))
    assert not allows({"a.css": "h1{font-family:A}"}, {"a.css":"h1{display:none}"}, [], [("fonts",)])
    assert visual_delivery.phase_formats(dict(title="招生簡報",outputs=["recruit.pptx"],
                                               scope="選不看 logo 也能認出主題的版面")) == ["slides"]

    old = '<button>失敗</button><p>其他內容</p>'
    corrected = old.replace("失敗", "成功")
    issue = {"observed":"失敗", "expected":"成功"}
    assert allows({"i.html":old}, {"i.html":corrected}, [issue], [])
    assert not allows({"i.html":old}, {"i.html":corrected.replace("其他內容","額外註解")}, [issue], [])
