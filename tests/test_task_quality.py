"""Single-task review receives falsifiable cases and only the current delivery's views."""
import json

import pytest
from test_workflow_engine import drive, start

from ccc_mcp.adapters import web_proof
from ccc_mcp.adapters.agents import claude
from ccc_mcp.core import chat_review, task_quality, visual_delivery
from ccc_mcp.core.models import AgentReport
from ccc_mcp.infra.errors import AgentCancelled


def test_analysis_examples_survive_cli_and_handoff_without_becoming_findings(bridge, human, monkeypatch, tmp_path):
    task = start(bridge, workflow="standard")
    drive(bridge, task, "success")
    assert not task_quality.examples(bridge.store, "demo", task)
    responses = {"SA": ["切斷寫入 → 舊檔仍在", "空檔 → 零列", "連續匯出 → 最後一份", "多餘 → 忽略"],
                 "SD": ["修復後再試 → 正好一份", "多餘 → 忽略"]}

    def run(argv, *args):
        schema = json.loads(argv[argv.index("--json-schema") + 1])
        assert "examples" in schema["required"]
        assert ", ".join(schema["required"]) in args[1]
        assert "both required strings" not in args[1]
        return json.dumps({"structured_output": {"summary": "分析", "next_action": "下一步",
                                                 "examples": responses[role]}}), ""

    monkeypatch.setattr(claude, "probe", lambda *args: "stub")
    monkeypatch.setattr(claude, "run_process", run)
    for role in responses:
        report = claude.ClaudeCodeAdapter().run(
            {"role": role, "acceptance_examples": 3 if role == "SA" else 1}, "inspect", tmp_path, 5, lambda: False)
        assert not AgentReport.model_validate(report).findings
        bridge.store.execute("UPDATE agent_executions SET result=? WHERE task_id=? AND role=?",
                             (json.dumps({"report": report}), task, role))
    cases = json.loads(task_quality.examples(bridge.store, "demo", task))
    assert len(cases) == 4 and "切斷寫入" in cases[0] and "修復後再試" in cases[-1]
    assert not task_quality.examples(bridge.store, "elsewhere", task)
    assert not task_quality.examples(bridge.store, "demo", "TASK-9999")
    bridge.store.execute("UPDATE task_flows SET created='2999' WHERE task_id=?", (task,))
    assert not task_quality.examples(bridge.store, "demo", task)


def test_cases_exclude_unrelated_prose_and_bound_size():
    text = "diagram A → B\n驗收範例一（邊界）：a → b\n- 輸入：c\n- 預期：d\n例：x → " + "q" * 320
    assert list(task_quality._cases(text)) == ["驗收範例一（邊界）：a → b", "輸入：c → 預期：d"]


def test_chart_routing_preserves_requested_artwork_and_templates():
    assert visual_delivery.evidence_deck("以原創圖解說明兩個方案的走勢與數據")
    assert visual_delivery.evidence_deck("A board deck comparing growth forecasts using charts")
    for instruction in ("自繪插圖", "原創圖案", "沿用既有母片", "水彩", "只要圖表", "純文字"):
        assert not visual_delivery.evidence_deck("用圖表呈現財報，" + instruction)
    assert not visual_delivery.evidence_deck("親子導覽簡報，圖解植物的一生")


@pytest.mark.parametrize("subject", [
    "用剖面圖畫出溫泉的地層結構",
    "以雜誌插圖的方式呈現夜市攤販",
    "A cutaway of a water pump",
    "用爆炸图解释自行车变速器",
])
def test_new_illustrated_slides_receive_drawing_tools(bridge, human, subject):
    from conftest import approve

    request = subject + "，附數據，製作簡報 demo.pptx"
    assert not visual_delivery.evidence_deck(request)
    assert not visual_delivery.illustrated_deck("只改標題，沿用原版型，" + request)
    bridge.authorize_project_local("demo")
    bridge.configure_workflow("demo", "standard")
    task = bridge.create_task("demo", request)["id"]
    approve(bridge)
    content = bridge.build_handoff("demo", "RD", task)["content"]
    assert "--artwork" in content["runtime_hint"]


@pytest.mark.parametrize("suffix,illustrate", [("", False), ("，每頁要有自繪插圖", True), ("，工廠紀錄簿風格", True)])
def test_task_handoff_separates_chart_evidence_from_illustrations(bridge, human, suffix, illustrate):
    from conftest import approve

    bridge.authorize_project_local("demo")
    bridge.configure_workflow("demo", "standard")
    task = bridge.create_task("demo", "用原創圖解和圖表做一份財報簡報 quarter.pptx" + suffix)["id"]
    approve(bridge)
    package = bridge.build_handoff("demo", "RD", task)["content"]
    assert package["visual_formats"] == ["slides"]
    assert ("--artwork" in package["runtime_hint"]) is illustrate
    assert ("主題插畫" in package["visual_focus"]) == ("自繪插圖" in suffix)


def test_builder_rejected_single_finding_is_preserved_without_changing_verdict():
    report = {"summary": "修改資料匯入", "next_action": "重測", "needs_revision": True,
              "findings": "中斷後會遺失上一筆", "risks": ["資料遺失"]}
    error = json.dumps(dict(type="result", is_error=True, errors=[
        "Failed to provide valid structured output after 5 attempts — last StructuredOutput error: "
        "Output does not match required schema: /findings: must be array"]))

    def recover(role="RD", **overrides):
        part = dict(type="tool_use", name="StructuredOutput", input={**report, **overrides})
        raw = json.dumps(dict(type="assistant", message={"content": [part]})) + "\n" + error
        return claude._builder_handoff(raw, error, {"role": role}, AgentReport)

    result = recover()
    assert result["needs_revision"] and result["findings"] == [report["findings"]]
    assert result["risks"] == report["risks"]
    assert recover("REVIEW") is None
    assert recover(findings=None) is None
    assert recover(next_action="") is None
    assert recover(risks="missing") is None


@pytest.mark.parametrize("brief", [
    "製作電影網頁 index.html，整體像一張懷舊海報",
    "設計音樂節首頁，海報風格，保留負空間",
    "Design a poster-style website for a museum",
])
def test_site_visual_reference_does_not_add_a_second_deliverable(brief):
    assert visual_delivery.formats(brief) == ["ui"]
    assert visual_delivery.visual_identity(brief)
    assert set(visual_delivery.formats(brief + "，另交一張海報")) == {"ui", "graphic"}
    assert set(visual_delivery.formats("製作網頁、影像和海報")) >= {"ui", "graphic"}


def test_task_preview_uses_only_changed_web_output_and_obeys_permissions(bridge, human, monkeypatch):
    task = start(bridge, workflow="standard")
    drive(bridge, task, "success")
    root = bridge.task_root("demo", task)
    name = "demo.html"
    page = root / name
    page.write_text("<h1>Welcome!</h1>")
    result = json.dumps({"untracked_files": [name]})
    bridge.store.execute("UPDATE agent_executions SET adapter='real', result=? WHERE task_id=? AND role='RD'",
                         (result, task))
    png = b"\x89PNG\r\n\x1a\n"
    content = {"visual_formats": ["ui"], "task": {"requirement": "製作網頁"}}
    def preview(cancelled=lambda: False):
        return web_proof.review(bridge, "demo", task, root, content, cancelled)
    def render(*args):
        return {375: png + b"2", 1280: png + b"1"}, 2
    monkeypatch.setattr(chat_review, "render", render)
    monkeypatch.setattr(web_proof.delivery, "task_enabled", lambda *args: False)
    assert not preview()
    monkeypatch.setattr(web_proof.delivery, "task_enabled", lambda *args: True)
    assert preview() == [png + b"1", png + b"2"]
    with pytest.raises(AgentCancelled):
        preview(lambda: True)
    monkeypatch.setattr(chat_review, "render", lambda *args: ({1280: png}, 1))
    assert not preview()
    def race(*args):
        page.write_text("<h1>Changed!</h1>")
        return render()
    monkeypatch.setattr(chat_review, "render", race)
    assert not preview()
    monkeypatch.setattr(chat_review, "render", render)
    import hashlib
    marks = json.dumps({"files_before": {"files": {name: hashlib.sha256(page.read_bytes()).hexdigest()}}})
    bridge.store.execute("UPDATE agent_executions SET options=? WHERE task_id=? AND role='RD'", (marks, task))
    assert not preview()
    page.write_text("<h1>New!</h1>")
    content["task"]["requirement"] += "，不要渲染"
    assert not preview()
    content["task"]["requirement"] = "網頁"
    monkeypatch.setattr(bridge, "_phase_run_of_task", lambda *a: {"goal_id": "GOAL-0001"})
    assert not preview()


def test_price_field_decision_is_not_a_request_for_missing_business_data():
    from ccc_mcp.core.task_inputs import question

    action = "需 PM 確認 CSV 要不要 BOM、價格是否接受科學記號"
    assert not question({"next_action": action}, "匯入 price，小數四捨五入")
    assert question({"next_action": action + "。售價尚未提供。"}, "菜單需附價格")
    assert question({"summary": "格式已定，請提供實際價格"}, "菜單需附價格")
    assert question({"summary": "格式確認了，售價與幣別尚待確認"}, "菜單需附價格")
    assert question({"next_action": "需要補充：哪些欄位是必填？"}, "匯入 price")


@pytest.mark.parametrize("premise", ["原有一百位參加者", "既有三台設備", "原有庫存八十件"])
def test_operational_baseline_does_not_suppress_new_composition(premise):
    from ccc_mcp.core.visual_delivery import original_deck

    brief = f"做一份介紹變化的簡報，{premise}，今年增加兩成"
    assert original_deck(brief)
    for instruction in ("沿用既有母片", "原有品牌配色", "既有產品簡報", "只要圖表", "純文字"):
        assert not original_deck(brief + "，" + instruction)


@pytest.mark.parametrize("request_text,wanted", [
    ("為主管設計一份交班簡報 meeting.pptx", ["meeting.pptx"]),
    ("設計一張活動海報 event.pdf，參考 sample.pdf", ["event.pdf"]),
    ("Design an editable deck meeting.pptx", ["meeting.pptx"]),
    ("讀取設計稿 archive.pdf，不要設計 other.pdf", []),
    ("設計規範 rules.pdf 僅供備查", []),
    ("Read the design file baseline.pdf", []),
])
def test_requested_design_uses_local_artifact_check(request_text, wanted):
    from ccc_mcp.core.output_checks import outputs

    assert outputs(request_text) == wanted


def test_web_views_measure_only_visible_media_using_actual_viewports(tmp_path):
    from browser_driver import find_chrome
    from clean_machine import real_environment
    from playwright.sync_api import sync_playwright

    chrome = find_chrome()
    if not chrome:
        pytest.skip("Chrome or Edge required")
    path = tmp_path / "index.html"
    path.write_text("""<body style="margin:0"><h1>This is a demo</h1>
        <svg style="display:block;width:50vw;height:60px"></svg>
        <svg style="visibility:hidden;width:200px;height:200px"></svg>
        <canvas style="position:absolute;top:1500px"></canvas>""")
    media = {}
    with sync_playwright() as engine:
        browser = chat_review.walk.launch_browser(engine, chrome, real_environment())
        try:
            def observe(page, width):
                media[width] = web_proof.visible_media(page, width)
                page.set_content("""<style>body{margin:0}button{height:40px;display:block}</style>
                    <canvas style="width:80vw;height:420px;display:block"></canvas>
                    <button>Near</button><div style="height:480px"></div>
                    <button onclick="document.body.remove()">Far</button>
                    <footer><button>Footer</button></footer>""")
                assert web_proof.separated_controls(page, width) == [[width, 900, 2, 980]]
                page.locator("canvas").evaluate("el => el.style.position='sticky'")
                assert web_proof.separated_controls(page, width) == []
                page.set_content("""<style>body{margin:0}button{height:40px;display:block}</style>
                    <div style="height:100px"></div><button>Change</button><div style="height:520px"></div>
                    <canvas style="width:70vw;height:280px;display:block"></canvas>""")
                partial = []
                assert not web_proof.separated_controls(page, width, partial)
                assert partial == [[width, 900, 1, 660, 940]]
            views, n = chat_review.web_views(browser, tmp_path, path, observe)
        finally:
            browser.close()
    assert n == 2 and set(views) == set(media)
    assert media == {1280: [[640, 60]], 375: [[188, 60]]}


def test_preview_measures_mobile_after_a_valid_change_without_submitting(tmp_path):
    from browser_driver import find_chrome
    from clean_machine import real_environment
    from playwright.sync_api import sync_playwright

    chrome = find_chrome()
    if not chrome:
        pytest.skip("Chrome or Edge required")
    path = tmp_path / "index.html"
    path.write_text("""<style>body{margin:0}p{color:#ddd;background:white}</style>
        <form onsubmit="throw Error('unexpected submission')">
        <input id=qty type=number min=0 value=1 oninput="result.style.width=this.value>1?'425px':'100%';
              nearValue.textContent=farValue.textContent=String(this.value*9428)">
        <input type=number value=2 readonly oninput="result.style.width='900px'">
        <input type=password value="private-value">
        <p id=result>Check the result</p><output id=nearValue></output>
        <output style="position:absolute;top:1800px;left:0" id=farValue></output></form>
        <svg width="100" height="40" style="overflow:hidden">
          <path d="M0 0 L800 20 L0 40Z"/></svg>""")
    measured, changed = {}, {}

    def observe(page, width):
        assert page.viewport_size == {"width": width, "height": web_proof.HEIGHTS[width]}
        measured[width] = web_proof.measure(page, width)
        feedback = []
        changed[width] = web_proof.responsive_changes(page, width, feedback)
        assert feedback == ([[1, 1, 1]] if width == 375 else [])
        assert page.locator("#qty").input_value() == "1"
        assert page.evaluate("document.documentElement.scrollWidth") == width
        if width == 375:
            assert not any(row[1] == "overflow" for row in measured[width])
            page.locator("svg").evaluate("el => el.setAttribute('width','450')")
            assert any(row[1] == "overflow" for row in web_proof.measure(page, width))
            page.set_content("""<svg width="300" height="100" viewBox="0 0 300 300"
                preserveAspectRatio="xMidYMid slice" style="overflow:hidden">
                <g id="art"><rect width="40" height="20" y="120"/></g>
                <g id="private-value"><rect width="35" height="20" y="250"/></g></svg>""")
            assert web_proof.clipped_groups(page, width) == [[375, 1, 2]]
            page.locator("svg").evaluate("el => el.setAttribute('preserveAspectRatio','xMidYMid meet')")
            assert web_proof.clipped_groups(page, width) == []

    with sync_playwright() as engine:
        browser = chat_review.walk.launch_browser(engine, chrome, real_environment())
        try:
            chat_review.web_views(browser, tmp_path, path, observe, heights=web_proof.HEIGHTS)
        finally:
            browser.close()
    assert changed == {1280: [], 375: [[1, "number", 375, 425]]}
    assert all(any(item[1] == "contrast" for item in items) for items in measured.values())
    assert "private-value" not in str(measured)


def test_reader_skips_private_previews_on_first_review_and_recheck(bridge, human, monkeypatch):
    from test_experience import accepted

    from ccc_mcp.core import experience, visual_delivery

    request_text = "製作演講簡報 talks.pptx"
    draft = ".scratch/render/talks.pdf"
    assert not visual_delivery.reader_target(draft, request_text)
    assert not visual_delivery.reader_target(draft.replace("/", "\\"), request_text)
    assert visual_delivery.reader_target(draft, request_text + "，也交付 " + draft)
    assert visual_delivery.reader_target("print/talks.pdf", request_text)
    monkeypatch.setattr(visual_delivery, "delivery_outputs", lambda *a: ["talks.pptx"])
    jobs = accepted(bridge, monkeypatch, request_text)
    experience.finish_run(bridge, jobs[0], "incomplete", {"documents": [draft, "talks.pptx"]})
    bridge.start_experience("demo", "task", "TASK-0001", force=True)
    row = bridge.store.one("SELECT report FROM experience_runs WHERE id=?", (jobs[-1],))
    assert json.loads(row["report"])["documents"] == ["talks.pptx"]


def test_only_web_rechecks_when_local_browser_rules_change(monkeypatch):
    from types import SimpleNamespace

    from ccc_mcp.core.experience_session import Session, walk

    def key(web):
        session = SimpleNamespace(report={"web": web}, request="overview", entry="index.html")
        return Session.fingerprint(session, {"index.html": "same"})

    page, document = key(True), key(False)
    assert page == key(True)
    monkeypatch.setattr(walk, "CHECKS", walk.CHECKS + "\n// changed")
    assert page != key(True)
    assert document == key(False)


def test_web_verdict_keeps_all_flows_when_related_shots_follow_an_early_brace():
    from ccc_mcp.core.experience_session import Unfinished, parse_answer

    issue = dict(type="看不懂", shot="04.png", steps="確認", observed="錯誤", expected="說明", related=["05.png"])
    response = dict(flows=[dict(shot="04.png", status="完成")], issues=[issue], visual={})
    broken = json.dumps(response).replace(', "related"', '}, "related"')
    assert parse_answer(broken, rated=True) == response
    with pytest.raises(Unfinished):
        parse_answer(broken)
    for malformed in (broken.replace("05.png", "../05.png"), broken.replace("related", "edits"),
                      broken.replace('"visual"', '"actions"'), broken[:-2]):
        with pytest.raises(Unfinished):
            parse_answer(malformed, rated=True)


@pytest.mark.parametrize("actions", [[], [["read"], ["shot"]], [["shot"], ["read"], ["shot"]]])
def test_planner_final_observations_use_one_settled_receipt(actions):
    from types import SimpleNamespace

    from ccc_mcp.core.experience_session import Session

    calls = []
    session = SimpleNamespace(request="比較內容", screen="ready", images=[("01.png", b"image")],
                              act=lambda step, flow: calls.append(step), settled_screen=lambda: calls.append("settle"))
    receipt = Session.play_case(session, "閱讀", 375, actions)
    assert calls == ["settle", ["shot"]]
    assert receipt[:3] == ("01.png", b"image", [])


def test_design_directions_survive_inline_summary_and_visual_cli(bridge, human, monkeypatch, tmp_path):
    from conftest import approve

    brief = "做一份給維修員的簡報，以液壓圖呈現兩種迴路的壓力數據"
    first = "沿著「液壓圖」的管線看壓力差。"
    second = "讓「維修員」看見閥門動作。"
    summary = f"完成分析。設計方向：{first}設計方向：{second}設計方向：給「學生」看。"
    assert visual_delivery.story(brief, summary) == [first, second]
    bridge.authorize_project_local("demo")
    bridge.configure_workflow("demo", "standard")
    task = bridge.create_task("demo", brief)["id"]
    approve(bridge)
    package = bridge.build_handoff("demo", "SA", task)

    def run(argv, *args):
        schema = json.loads(argv[argv.index("--json-schema") + 1])
        assert "directions" in schema["required"]
        return json.dumps({"structured_output": {"summary": "分析", "next_action": "下一步", "examples": [],
                                                 "directions": [first, second, "給「學生」看。"]}}), ""

    monkeypatch.setattr(claude, "probe", lambda *args: "stub")
    monkeypatch.setattr(claude, "run_process", run)
    report = claude.ClaudeCodeAdapter().run(
        {**package, "role": "SA", "acceptance_examples": 3}, "inspect", tmp_path, 5, lambda: False)
    assert "directions" not in report
    assert visual_delivery.story(brief, report["summary"]) == [first, second]


def test_slide_probes_guide_verification_without_copying_document_text():
    from xml.etree import ElementTree as ET

    shapes = ET.fromstring(
        "<slide><sp><p><t>俯視圖</t></p></sp><sp><p><t>內部備註：若低於</t><t> 80%，一定會虧損</t></p>"
        "<p><t>If traffic drops, revenue will fall</t></p></sp></slide>")
    assert task_quality.slide_probes(shapes, "畫出分層剖面圖", False) == {"check_viewpoint": True}
    assert task_quality.slide_probes(shapes, "製作平面圖", False) == {}
    locations = [[2, 1, "80"], [2, 2, None]]
    assert task_quality.slide_probes(shapes, "核對預算", True) == {"check_conditions": locations}
    assert task_quality.slide_probes(shapes, "a cutaway", True) == {
        "check_viewpoint": True, "check_conditions": locations}


def test_comparison_requires_a_reference_state_and_ignores_external_chart_links():
    import io
    import zipfile
    from xml.etree import ElementTree as ET

    from ccc_mcp.core.reader_checks import _chart_label_warnings

    assert task_quality.before_after("畫出更新前後的能源用量")
    assert task_quality.before_after("Compare the wait before and after installation")
    assert not task_quality.before_after("市集前後約三天，做一份活動簡報")
    data = "<chart><ser><cat><pt><v>方案甲</v></pt><pt><v>方案乙</v></pt></cat></ser></chart>"
    assert task_quality.baseline_labels(ET.fromstring(data)) == 0
    for label in ("安裝前", "原有設備", "Baseline"):
        chart = ET.fromstring(data.replace("方案甲", label))
        assert task_quality.baseline_labels(chart) == 1
    with zipfile.ZipFile(io.BytesIO(), "w") as archive:
        archive.writestr("ppt/charts/chart3.xml", data)
        archive.writestr("ppt/slides/_rels/slide7.xml.rels",
                         '<rels><r Id="rId2" Target="../charts/chart3.xml"/>'
                         '<r Id="rId3" Target="../charts/chart3.xml" TargetMode="External"/></rels>')
        baselines = {}
        assert list(_chart_label_warnings(archive, ["ppt/slides/slide7.xml"], baselines=baselines)) == []
        assert baselines == {1: {"rId2": 0}}


def test_review_separates_threshold_crossings_from_peaks_in_local_chart():
    import io
    import zipfile
    from xml.etree import ElementTree as ET

    from ccc_mcp.core.reader_checks import _chart_label_warnings

    limit = task_quality.chart_limit("為工廠的產能圖表做簡報，每小時上限為 40.5 箱。")
    assert limit == "40.5"
    assert task_quality.chart_limit("capacity of 42") == "42"
    assert not task_quality.chart_limit("上限 4%，上限 52，上限 65")
    assert not task_quality.chart_limit("上限 1,000 元")
    assert not task_quality.chart_limit("上限 30%")
    data = '<chart><ser><val><numLit><ptCount val="4"/>' + ''.join(
        f'<pt idx="{i}"><v>{v}</v></pt>' for i, v in enumerate([40.5, 41, 43, 43])
    ) + '</numLit></val></ser></chart>'
    expected = [{"above": [2, 3, 4], "peak": [3, 4]}]
    assert task_quality.chart_positions(ET.fromstring(data), limit) == expected
    for bad in [data.replace("41", "private"), data.replace('idx="1"', 'idx="7"'),
                data.replace('val="4"', 'val="5"')]:
        assert task_quality.chart_positions(ET.fromstring(bad), limit) == []
    with zipfile.ZipFile(io.BytesIO(), "w") as archive:
        archive.writestr("ppt/charts/chart1.xml", data)
        for slide, mode in [(4, 'Internal'), (1, 'External')]:
            archive.writestr(f"ppt/slides/_rels/slide{slide}.xml.rels",
                             f'<rels><r Id="rId2" Target="../charts/chart1.xml" TargetMode="{mode}"/></rels>')
        positions = {}
        slides = ["ppt/slides/slide4.xml", "ppt/slides/slide1.xml"]
        assert list(_chart_label_warnings(archive, slides, limit=limit, positions=positions)) == []
        assert positions == {1: {"rId2": expected}}


@pytest.mark.parametrize("brief", [
    "替貓咪中途之家做品牌網頁 index.html，保留原本的認養時間。",
    "以剖面圖說明三種橋樑結構，製作簡報 bridge.pptx。",
])
def test_single_visual_dispatch_keeps_user_text_once_and_preserves_evidence(bridge, human, brief):
    from unittest.mock import patch

    from conftest import approve

    from ccc_mcp.adapters.agents.base import dispatch_payload
    from ccc_mcp.core.chat_work import pin_local_steps
    from ccc_mcp.infra.security import canonical

    bridge.authorize_project_local("demo")
    bridge.configure_workflow("demo", "standard")
    task = bridge.create_task("demo", brief)["id"]
    approve(bridge)
    with bridge.store.transaction() as conn, patch.object(bridge, "_tool_installed", return_value=True):
        pin_local_steps(bridge, conn, "demo", task, {"tool": "claude", "model": None, "effort": None}, False)
    package = bridge.build_handoff("demo", "RD", task)
    package["content"]["task"]["acceptance"] = "保留鍵盤功能"
    original = canonical(package)
    payload = dispatch_payload(package, "Do not change the logo.\nRequirement:\n" + brief)
    assert payload["user_request"] == brief and canonical(payload).endswith(canonical(brief) + "}")
    assert canonical(payload).count(brief) == 1
    assert "Do not change the logo" in payload["instruction"]
    content = payload["context_package"]["content"]
    assert content["task"]["acceptance"] == "保留鍵盤功能" and content["approved_plan"]["id"]
    assert canonical(package) == original
    reviewer = bridge.build_handoff("demo", "REVIEW", task)
    assert "user_request" not in dispatch_payload(reviewer, "Review the site")


def test_single_reviewer_requires_separate_verdict_and_evidence(tmp_path, monkeypatch):
    from ccc_mcp.infra.errors import BridgeError

    report = {"summary": "未確認", "next_action": "確認資料"}

    def run(argv, *args):
        schema = json.loads(argv[argv.index("--json-schema") + 1])
        assert {"needs_revision", "findings"} <= set(schema["required"])
        return json.dumps({"structured_output": report}), ""

    monkeypatch.setattr(claude, "probe", lambda *args: "stub")
    monkeypatch.setattr(claude, "run_process", run)
    package = {"role": "REVIEW", "explicit_verdict": True}
    adapter = claude.ClaudeCodeAdapter()
    with pytest.raises(BridgeError):
        adapter.run(package, "review", tmp_path, 5, lambda: False)
    report.update(needs_revision=True, findings=["圖表標題與資料不符"])
    assert adapter.run(package, "review", tmp_path, 5, lambda: False)["needs_revision"]


def test_new_art_directed_deck_keeps_numeric_verification_on_revision():
    request = "用水彩插圖設計新簡報 campus.pptx，分析兩種校園接駁的成本與損益平衡。"
    assert visual_delivery.decision_graphics(request)
    assert not visual_delivery.evidence_deck(request)
    assert visual_delivery.decision_graphics("Compare break-even quantities in a woodcut style")
    assert not visual_delivery.decision_graphics("製作植物生長過程的科普簡報")
    for role in ("RD", "REVIEW"):
        for retry in (True, False):
            text = task_quality.guidance(role, requirement=request, retry=retry)
            assert "affected input AND its owner" in text
    section = "為博物館設計一份簡報，請畫出地層剖面圖"
    for role in ("SD", "RD", "REVIEW"):
        assert "cross-section" in task_quality.guidance(role, requirement=section)
    assert "choose one" in visual_delivery.brief(["slides"], request, single_maker=True)
    assert "choose one" not in visual_delivery.brief(["slides"], request, single_maker=True, planning=True)


def test_paired_categories_keep_sign_and_ties_without_exposing_labels():
    import io
    import zipfile
    from decimal import localcontext
    from xml.etree import ElementTree as ET

    from ccc_mcp.core.reader_checks import _chart_label_warnings

    def points(seq):
        return ''.join(f'<pt idx="{i}"><v>{v}</v></pt>' for i, v in enumerate(seq))

    def series(seq):
        cat = points(["first", "internal label", "last"])
        return (f'<ser><cat><strLit>{cat}</strLit></cat><val><numLit><ptCount val="3"/>'
                f'{points(seq)}</numLit></val></ser>')

    chart = ('<barChart><grouping val="clustered"/>' + series([99, 120, 150.51])
             + series([101.23, 120, 140]) + '</barChart>')
    with localcontext() as ctx:
        ctx.prec = 2
        delta = task_quality.paired_differences(ET.fromstring(chart))
        assert delta == ["-2.23", "0", "10.51"]
    for bad in [chart.replace("internal label", "other", 1), chart.replace("clustered", "stacked"),
                chart.replace("150.51", "text"), chart.replace('idx="0"', 'idx="4"', 1),
                chart.replace("barChart", "scatterChart"), chart.replace("first", "last")]:
        assert task_quality.paired_differences(ET.fromstring(bad)) == []
    with zipfile.ZipFile(io.BytesIO(), "w") as archive:
        archive.writestr("ppt/charts/chart9.xml", chart)
        archive.writestr("ppt/slides/_rels/slide2.xml.rels",
                         '<rels><r Id="rId5" Target="../charts/chart9.xml"/>'
                         '<r Id="rId6" Target="../charts/chart9.xml" TargetMode="External"/></rels>')
        gaps = {}
        assert list(_chart_label_warnings(archive, ["ppt/slides/slide2.xml"], gaps=gaps)) == []
        assert gaps == {1: {"rId5": delta}}


def test_revision_render_evidence_scoped_to_real_review_and_current_file(bridge, human):
    from ccc_mcp.adapters.slide_proof import revision_evidence

    task = start(bridge, workflow="standard")
    drive(bridge, task, "success")
    store = bridge.store
    args = (store, "demo", task)
    resources = {}
    assert not revision_evidence(*args, "old.pptx", [b"first", b"unpublished"], resources)
    assert "unpublished" not in str(resources)
    data = json.dumps({"invocation": {"resources": resources}, "report": {"simulated": True}})
    params = ("demo", task)
    query = " WHERE role='REVIEW' AND project_id=? AND task_id=?"
    store.execute("UPDATE agent_executions SET adapter='real',result=?" + query, (data, *params))
    assert not revision_evidence(*args, "old.pptx", [b"first", b"new"], {})
    store.execute("UPDATE agent_executions SET result=json_remove(result,'$.report.simulated')" + query, params)
    assert not revision_evidence(*args, "other.pptx", [b"first", b"new"], {})
    assert "positions [2]" in revision_evidence(*args, "old.pptx", [b"first", b"new"], {})
    assert "identical" in revision_evidence(*args, "old.pptx", [b"first", b"unpublished"], {})
    assert "from 2 to 1" in revision_evidence(*args, "old.pptx", [b"first"], {})


def test_explicit_medium_checks_dense_primitives_without_blocking_concept_diagrams():
    from xml.etree import ElementTree as ET

    from ccc_mcp.core.delivery_runtime import runtime_hint
    from ccc_mcp.core.slide_geometry import artwork_hint

    block = '<sp><spPr><prstGeom prst="rect"/></spPr></sp>'
    doc = ET.fromstring("<sld>" + block * 24 + "</sld>")
    assert not artwork_hint(doc)
    assert artwork_hint(doc, material=True)["primitive_counts"] == {"rect": 24}
    doc.append(ET.Element("pic"))
    assert not artwork_hint(doc, material=True)
    assert "--artwork --material" in runtime_hint(["slides"], artwork=True, material=True)
    assert "--material" not in runtime_hint(["slides"], artwork=True)


def test_divider_through_first_line_visible_in_either_drawing_order():
    from xml.etree import ElementTree as ET

    from ccc_mcp.core.slide_geometry import divider_risks

    def shape(number, y, height, style, content=""):
        return (f'<sp><nvSpPr><cNvPr id="{number}"/></nvSpPr><spPr><xfrm><off x="0" y="{y*12700}"/>'
                f'<ext cx="3000000" cy="{height*12700}"/></xfrm><prstGeom prst="rect"/>{style}</spPr>{content}</sp>')

    def risks(*items):
        doc = ET.fromstring('<sld><cSld><spTree>' + ''.join(items) + '</spTree></cSld></sld>')
        return list(divider_risks(doc))

    body = '<txBody><bodyPr anchor="t"/><p><r><rPr sz="1600"/><t>Caption</t></r></p></txBody>'
    ink = '<solidFill><srgbClr val="453831"/></solidFill>'
    label = shape(7, 30, 36, "<noFill/>", body)
    rule = shape(13, 37, 1, ink)
    assert risks(label, rule) == risks(rule, label) == [{"text_id": 7, "rule_id": 13}]
    assert not risks(label, shape(14, 30, 1, ink), shape(15, 62, 2, ink))
    assert not risks(rule, shape(7, 30, 36, ink, body))


def test_review_uses_the_actual_brief_without_promoting_analyst_ideas():
    from ccc_mcp.adapters.agents.base import dispatch_payload
    from ccc_mcp.infra.security import canonical

    original = "設計方向：這句是使用者指定"
    report = "# SA\n\n" + canonical({
        "summary": "售價 30\n設計方向：畫一輛車\nDesign direction: Draw a mountain.\n例：三個 → 90",
        "document": "營業時間不能更動", "findings": ["核對單價"]})
    content = {"task": {"requirement": original}, "reports": {"SA-REPORT.md": report},
               "approved_plan": {"content": "保留原案"}, "visual_formats": ["slides"]}
    package = {"role": "REVIEW", "explicit_verdict": True, "content": content}

    def sent():
        return dispatch_payload(package, "review")["context_package"]["content"]

    copy = sent()
    assert content["reports"]["SA-REPORT.md"] == report
    assert all(s in str(copy) for s in (original, "售價 30", "例：三個 → 90", "營業時間不能更動", "核對單價", "保留原案"))
    assert "畫一輛車" not in str(copy) and "Draw a mountain" not in str(copy)
    package["role"] = "RD"
    assert sent()["reports"]["SA-REPORT.md"] == report
    assert task_quality.review_report("unknown") == "unknown"


def test_material_execution_is_limited_to_requested_new_work():
    request = "做一份古典音樂簡報，以水彩風格呈現，文字可編輯"
    assert "editable TEXT" in visual_delivery.material_execution(request, "RD")
    assert "vector output" in visual_delivery.material_execution(request + "，插畫使用向量", "SD/RD")
    assert "independently" in visual_delivery.material_execution(request, "REVIEW")
    for scope in ("沿用原有版型，" + request, "畫出趨勢，避免水彩", "用圖解釋磁力"):
        assert not visual_delivery.material_execution(scope, "RD")


def test_symbol_scale_verification_is_bounded_and_does_not_echo_document_text():
    from xml.etree import ElementTree as ET

    shapes = ET.fromstring(
        "<slide><sp><p><t>Each icon represents 10 students</t></p><p><t>每個星號</t><t>代表一人</t></p>"
        "<p><t>總計 100 元</t></p><p><t>每一格表示 5 噸</t></p><p><t>每條代表 20 元</t></p></sp></slide>")
    assert task_quality.slide_probes(shapes, "數據簡報", True) == {"check_symbol_scale": [[1, 1], [1, 2], [1, 4]]}
    assert not task_quality.slide_probes(shapes, "活動剪影", False)


def test_changed_render_losing_projected_detail_prompts_recheck_only(bridge, human, monkeypatch):
    from ccc_mcp.adapters import slide_proof

    assert slide_proof._detail_changes([150, 30, 120, None, 225], [110, 5, 40, 0, None]) == [(3, 120, 40)]
    assert not slide_proof._detail_changes([190], [50, 50])
    assert not slide_proof._detail_changes(None, [50])
    old = {"file": "", "pages": []}
    store = bridge.store
    monkeypatch.setattr(store, "one", lambda *args: {"proof": json.dumps(old)})
    monkeypatch.setattr(slide_proof, "_visible_detail", lambda image: 180 if image == b"old" else 45)
    info = {}
    assert not slide_proof.revision_evidence(store, "demo", "A", "draft.pptx", [b"old"], info)
    old = info["slide_proof"]
    hint = slide_proof.revision_evidence(store, "demo", "A", "draft.pptx", [b"new"], {})
    assert "(1, 180, 45)" in hint and "not defects" in hint


@pytest.mark.parametrize("script", ["success", "REVIEW:revision"])
def test_only_a_matching_failed_review_can_supply_correction_images(bridge, human, monkeypatch, tmp_path, script):
    from ccc_mcp.adapters import slide_proof

    bridge.configure_review_gate("demo", max_rounds=1)
    task = start(bridge, script, workflow="standard")
    drive(bridge, task, script)
    store = bridge.store
    info = {}
    data = [b"one", b"two"]
    slide_proof.revision_evidence(store, "demo", task, "one.pptx", data, info)
    package = {"content": {"slide_objects_by_page": {"one.pptx": {"1": {}, "2": {}}}}}
    store.execute("UPDATE agent_executions SET adapter='real',result=?,package=? WHERE role='REVIEW'",
                  (json.dumps({"invocation": {"resources": info}}), json.dumps(package)))
    payload = {"author_request_last": True, "visual_formats": ["slides"],
               "task": {"requirement": "做一份簡報 one.pptx"}}
    args = (bridge, "demo", task, tmp_path, tmp_path, payload, lambda: False)
    rendered = []
    monkeypatch.setattr(slide_proof, "review", lambda *a: rendered.append(a[-2]) or data)
    if script == "success":
        assert not slide_proof.correction_pages(*args) and not rendered
        return
    assert slide_proof.correction_pages(*args) == data
    assert rendered[-1]["slide_objects_by_page"] == package["content"]["slide_objects_by_page"]
    data[0] = b"different"
    assert not slide_proof.correction_pages(*args)
    payload["author_request_last"] = False
    assert not slide_proof.correction_pages(*args) and len(rendered) == 2


def test_mechanism_and_legend_verification_follow_the_deliverable():
    for role in ("SD", "RD", "REVIEW"):
        assert "mechanism" in task_quality.guidance(role, requirement="做一份科普簡報，圖解為什麼會有潮汐")
        assert "mechanism:" not in task_quality.guidance(role, requirement="說明程式為什麼跑不動")
    request = "用線圖製作簡報，比較不同方案的價格與總成本"
    assert "automatic placement" in task_quality.guidance("RD", requirement=request, retry=True)
    assert "automatic placement" not in task_quality.guidance("RD", requirement=request)


def test_exact_xy_ties_require_aligned_series_on_the_same_plot():
    from xml.etree import ElementTree as ET

    def axis(key, values):
        points = ''.join(f'<pt idx="{i}"><v>{v}</v></pt>' for i, v in enumerate(values))
        return f'<{key}><numLit><ptCount val="3"/>{points}</numLit></{key}>'

    series = ['<ser>' + axis("xVal", [-3, 1, 2.7]) + axis("yVal", row) + '</ser>'
              for row in [[1, 6, 9.5], [3, 6, 8], [4, 7, 9.5]]]
    xml = '<chart><scatterChart>' + ''.join(series) + '</scatterChart></chart>'
    assert task_quality.shared_points(ET.fromstring(xml)) == [[1, 2, "1", "6"], [1, 3, "2.7", "9.5"]]
    for invalid in (xml.replace("2.7", "2.6", 1), xml.replace("-3", "2"), xml.replace("9.5", "NaN"),
                    xml.replace("</ser>", "</ser></scatterChart><scatterChart>", 1),
                    xml.replace('idx="2"', 'idx="0"', 1)):
        assert not task_quality.shared_points(ET.fromstring(invalid))


@pytest.mark.parametrize("brief, group", [
    ("欄位含 sku、倉名與 `src`、`dst`（非空字串，去除兩端空白）、件數（正整數）", "src, dst"),
    ("Check origin and destination (trimmed strings) for each pair", "origin, destination"),
    ("驗證 min、mid、max（整數）", "min, mid, max"),
])
def test_grouped_constraints_travel_to_every_local_role(brief, group):
    for role in ("SA", "SD", "RD", "REVIEW"):
        instruction = task_quality.guidance(role, requirement=brief)
        assert group in instruction and "EVERY member" in instruction
        assert "grouped fields" not in task_quality.guidance(role, requirement=brief, retry=True)
    assert not task_quality.field_checks("labels a、b（要好看）和 c（必填）", "SA")


def test_required_per_page_diagram_applies_across_subjects_without_mandating_a_layout():
    for request in ("繁中簡報，每頁都要有能解釋內容的原創圖解", "Draw a diagram on each slide"):
        assert "one fact" in task_quality.diagram_check("RD", request)
        assert "per-page" in task_quality.diagram_check("REVIEW", request)
    for request in ("不必每頁都有圖解", "每頁要有頁碼。結尾請加一個圖解", "Draw a diagram on slide 3"):
        assert not task_quality.diagram_check("REVIEW", request)


def test_grouped_normalization_examples_preserve_exceptions():
    probe = task_quality.field_checks
    for role in ("SA", "SD", "RD", "REVIEW"):
        prompt = probe("用 left、right（字串，去除頭尾空白）比對", role)
        assert 'left=" V " → left="V"' in prompt and 'right=" V " → right="V"' in prompt
        assert "shared trim" not in probe("x、y（字串，只對 y 去掉空白）", role)
        assert "shared trim" not in probe("x、y（字串，不去除空白）", role)
        assert "shared trim" not in probe("source, target (integers)", role)
        assert "shared trim" in probe("source AND target (trimmed strings)", role)
        assert "shared trim" in probe("sku 與 batch（去除首尾的空白）", role)
        assert "shared trim" not in probe("source, target (don't trim strings)", role)
        assert "shared trim" not in probe("source, target (trim trailing spaces)", role)
        assert "shared trim" not in probe("sku、batch（字串，去掉中間空白）", role)


def test_preview_fonts_are_local_to_mac_conversion_only(monkeypatch):
    from ccc_mcp.core import delivery_runtime

    monkeypatch.setattr(delivery_runtime, "_locate", lambda *a: "soffice")
    monkeypatch.setattr(delivery_runtime.shutil, "which", lambda *a, **k: "pdftoppm")
    monkeypatch.delenv("FONTCONFIG_FILE", raising=False)
    monkeypatch.setattr(delivery_runtime.sys, "platform", "darwin")
    assert "/System/Library/Fonts" in delivery_runtime.draft_hint()
    assert "FONTCONFIG_FILE" not in delivery_runtime.os.environ
    monkeypatch.setenv("FONTCONFIG_FILE", "existing")
    assert "fonts.conf" not in delivery_runtime.draft_hint()
    monkeypatch.delenv("FONTCONFIG_FILE")
    monkeypatch.setattr(delivery_runtime.sys, "platform", "win32")
    assert "fonts.conf" not in delivery_runtime.draft_hint()


def test_slide_wrap_review_requires_a_visible_defect_on_first_pass_and_recheck():
    for retry in (False, True):
        guide = task_quality.guidance("REVIEW", requirement="做一份交通政策說明簡報", retry=retry)
        assert "Ordinary CJK wrapping" in guide and "visible harm" in guide
        assert "stranded punctuation" in guide and "explicit requirement" in guide
        assert "Ordinary CJK wrapping" not in task_quality.guidance(
            "REVIEW", requirement="修復資料匯入", retry=retry)


def test_review_probes_offline_toggle_clipping_without_submitting_or_copying_text(tmp_path):
    from browser_driver import find_chrome
    from clean_machine import real_environment
    from playwright.sync_api import sync_playwright

    chrome = find_chrome()
    if not chrome:
        pytest.skip("Chrome or Edge required")
    path = tmp_path / "index.html"
    path.write_text("""<style>div{width:12px;overflow:hidden;white-space:nowrap}</style>
        <form><button type=button aria-pressed=false onclick="window.mutated=true">Ignore</button></form>
        <button type=submit aria-pressed=false onclick="window.mutated=true">Send</button>
        <button type=button aria-pressed=false onclick="window.marked=true">First</button>
        <button type=button aria-pressed=false onclick="if(window.marked) result.textContent='private'">Next</button>
        <div>Existing overflow</div><div id=result></div>""")
    seen = []

    def observe(page, width):
        row, = web_proof.toggle_clipping(page, width)
        assert row[:2] == [width, 2] and row[5] > row[4] == 12
        assert all(type(value) is int for value in row)
        assert not page.evaluate("window.mutated")
        assert not web_proof.toggle_clipping(page, width)
        seen.append(width)

    with sync_playwright() as engine:
        browser = chat_review.walk.launch_browser(engine, chrome, real_environment())
        try:
            chat_review.web_views(browser, tmp_path, path, observe, heights=web_proof.HEIGHTS)
        finally:
            browser.close()
    assert seen == [1280, 375]


@pytest.mark.parametrize(("request_text", "needed"), [
    ("共用工作站要記錄倉庫移轉，重新啟動後不能漏掉交易。", True),
    ("Persist updates by concurrent clients in a local store.", True),
    ("Build a single-writer import into a shared database.", False),
    ("共用主機的紀錄分析，只需單一寫入者。", False),
    ("做一份簡報說明如何管理共用資料庫。", False),
    ("Use a shared palette in this PowerPoint presentation about data storage.", False),
    ("Sort a list of strings.", False),
])
def test_shared_state_check_reaches_planning_and_implementation_only_when_relevant(bridge, human, request_text, needed):
    goal = bridge.create_goal("demo", request_text, "Work", None)
    content, _ = bridge._planning_input("demo", bridge.get_goal("demo", goal["id"]), {"base_version": 0, "request": ""})
    build = task_quality.guidance("RD", requirement=request_text)
    review = task_quality.guidance("REVIEW", requirement=request_text)
    assert ("independent updates from separate processes" in content.get("planning_preference", "")) == needed
    assert ("every acknowledged change" in build) == needed
    assert ("lost updates" in review) == needed
    assert "every acknowledged change" not in task_quality.guidance("RD", requirement=request_text, retry=True)



@pytest.mark.parametrize("report", [
    "缺少金額、自轉、帳戶存在與餘額檢查，且錯誤發生在扣款之後。",
    "程式沒有提供價格驗證，需新增。",
    "Missing currency checks and price validation.",
])
def test_validation_defect_does_not_block_handoff_for_business_data(report):
    from ccc_mcp.core.task_inputs import question

    request = "請修正訂單金額及價格的處理。"
    assert not question({"summary": report}, request)
    assert question({"summary": report + "另外請提供實際價格。"}, request)
    assert question({"summary": report, "next_action": "需要補充：金額上限是多少？"}, request)
