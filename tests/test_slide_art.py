"""The vector helper used by local makers has no required Office dependency."""
from xml.etree import ElementTree as ET

import pytest

from ccc_mcp.core.slide_art import _geometry, _parse


def test_vector_layers_have_independent_editable_bounds_and_native_beziers():
    commands = _parse("M5,40 Q20 0 30 20 C35 20 42 16 55 32 L15 50 5 40z")
    geom, x, y, w, h = _geometry(ET.Element("shape"), commands, 20, 10)
    assert (x, y, w, h) == (100, 0, 1000, 500)
    path = geom.find("./{*}pathLst/{*}path")
    assert [el.tag.split("}")[-1] for el in path] == [
        "moveTo", "quadBezTo", "cubicBezTo", "lnTo", "lnTo", "close"]
    assert path.find("./{*}moveTo/{*}pt").attrib == {"x": "0", "y": "400"}
    assert path.find("./{*}quadBezTo/{*}pt").attrib == {"x": "300", "y": "0"}


@pytest.mark.parametrize("bad", ["", "L3 4", "M1 2 h5", "M3 4 C5 6", "M1 1Z2 3", "M2 9e999"])
def test_bad_layer_never_silently_changes_the_geometry(bad):
    with pytest.raises(ValueError):
        _parse(bad)


@pytest.mark.parametrize("brief,illustrate", [
    ("新茶上市的品牌簡報 launch.pptx", True),
    ("請避免 AI 模板感的品牌簡報 launch.pptx", True),
    ("自繪月球軌道圖，做成簡報 launch.pptx", True),
    ("沿用原有版型更新招生簡報 launch.pptx", False),
    ("只要圖表的品牌簡報 launch.pptx", False),
    ("純文字招生簡報 launch.pptx", False),
])
def test_vector_brush_is_only_offered_to_the_maker_of_illustrated_decks(bridge, human, brief, illustrate):
    from conftest import approve

    from ccc_mcp.core.visual_delivery import illustrated_deck

    assert illustrated_deck(brief) is illustrate
    task = bridge.create_task("demo", brief)["id"]
    approve(bridge)
    for role in ("SA", "RD", "REVIEW"):
        handoff = bridge.build_handoff("demo", role, task)["content"]
        assert ("slide_art.py" in handoff["visual_focus"]) == (role == "RD" and illustrate)


def test_review_keeps_amounts_paired_with_units_without_sending_slide_copy():
    from ccc_mcp.core.reader_checks import _additional_counts, _quantities

    def box(x, y, t):
        return ET.fromstring(f'<sp><spPr><xfrm><off x="{x * 12700}" y="{y * 12700}"/>'
                             f'<ext cx="381000" cy="381000"/></xfrm></spPr><t>{t}</t></sp>')

    request = set(_quantities("每班最多 10 人，兩位老師，每期十堂"))
    assert request == {(10, "人"), (2, "位"), (10, "堂")}
    shapes = [box(0, 0, "10人，2位老師"), box(0, 60, "2"), box(34, 64, "班"),
              box(80, 40, "備註勿外傳，２班"), box(0, 120, "5"), box(38, 180, "位")]
    assert list(_additional_counts(shapes, request)) == [(2, "班")]
    assert list(_additional_counts(shapes, request | {(2, "班")})) == []
    assert not list(_quantities("二十一班，1,234,567人，3.5堂"))


def test_authoring_uses_actual_solid_panel_and_defers_uncertain_background():
    from ccc_mcp.core.slide_geometry import contrast_risks

    def risks(*layers):
        doc = ET.fromstring(
            '<sld><cSld><spTree>' + ''.join(layers) +
            '<sp><nvSpPr><cNvPr id="7"/></nvSpPr><spPr><xfrm>'
            '<off x="10" y="10"/><ext cx="100" cy="30"/></xfrm><noFill/></spPr>'
            '<txBody><p><r><rPr sz="1400"><solidFill><srgbClr val="C94B3E"/>'
            '</solidFill></rPr><t>Caption</t></r></p></txBody></sp></spTree></cSld></sld>')
        return list(contrast_risks(doc))

    panel = ('<sp><spPr><xfrm><off x="0" y="0"/><ext cx="200" cy="200"/></xfrm>'
             '<prstGeom prst="rect"/><solidFill><srgbClr val="1C1B1F"/></solidFill></spPr></sp>')
    assert risks(panel)[0]["minimum"] == 4.5
    art = ('<grpSp><grpSpPr><xfrm><off x="120" y="5"/><ext cx="70" cy="60"/>'
           '<chOff x="0" y="0"/><chExt cx="100" cy="100"/></xfrm></grpSpPr><sp/></grpSp>')
    assert risks(panel, art) == risks(panel)
    assert not risks(panel, art.replace('x="120"', 'x="90"'))
    assert not risks(panel, art.replace('<xfrm>', '<xfrm rot="3000000">'))
    assert not risks(panel, '<pic/>')
    assert not risks(panel, panel.replace('cx="200"', 'cx="30"'))
    assert not risks(panel.replace('rect', 'ellipse'))
    assert not risks(panel, panel.replace('1C1B1F', '000000'))


@pytest.mark.parametrize("requirement,creative", [
    ("設計一個品牌形象網頁 index.html，讓人選茶葉", True),
    ("品牌網頁沿用既有版型，只改價格", False),
    ("品牌形象網頁，不要加入插圖", False),
    ("Design a branded page index.html with no illustrations", False),
    ("修復 index.html 的品牌連結", False),
])
def test_branded_web_art_respects_scope(requirement, creative):
    from ccc_mcp.core.visual_delivery import brief, visual_identity

    assert visual_identity(requirement) is creative
    assert ("recognizable scene" in brief(["ui"], requirement, planning=True)) is creative


def test_new_branded_site_passes_the_idea_and_implementation_to_different_roles(bridge, human):
    from conftest import approve

    task = bridge.create_task("demo", "做一個品牌網站 index.html，讓讀者試讀新書")["id"]
    approve(bridge)
    for role, expected in [("SA", "physical objects"), ("RD", "responsive illustration"),
                           ("REVIEW", "Compare with the plan")]:
        assert expected in bridge.build_handoff("demo", role, task)["content"]["visual_focus"]


def test_requested_artwork_distinguishes_placeholder_shapes_from_curves():
    from ccc_mcp.core.slide_geometry import artwork_hint

    block = '<sp><spPr><prstGeom prst="rect"/></spPr></sp>'
    panel = '<sp><spPr><custGeom><pathLst><path><lnTo><pt/></lnTo></path></pathLst></custGeom></spPr></sp>'
    art = panel.replace('lnTo', 'cubicBezTo')
    hint = artwork_hint(ET.fromstring('<sld>' + block * 3 + panel + '</sld>'))
    assert hint["basic_shapes_only"]
    assert hint["primitive_counts"] == {"rect": 3, "polygon": 1}
    dot = block.replace("rect", "ellipse")
    assert artwork_hint(ET.fromstring('<sld>' + dot * 2 + '</sld>'))["primitive_counts"] == {"ellipse": 2}
    assert not artwork_hint(ET.fromstring('<sld>' + block * 3 + art + '</sld>'))
    assert not artwork_hint(ET.fromstring('<sld>' + block * 3 + '<pic/></sld>'))


@pytest.mark.parametrize("request_text,output,changes", [
    ("建立一份招生簡報", "classes.pptx", True),
    ("品牌官網", "site/index.html", True),
    ("沿用既有品牌官網，只改價格", "site/index.html", False),
    ("既有招生簡報只改標題", "classes.pptx", False),
    ("拍攝品牌影片", "clip.mp4", False),
    ("建立一份招生簡報", "extract.py", False),
])
def test_visual_proposal_stays_with_new_creative_deliverables(request_text, output, changes):
    from ccc_mcp.core.visual_delivery import propose_visual_scope

    phase = dict(scope="交付", outputs=[output])
    plan = dict(phases=[phase])
    propose_visual_scope(plan, request_text, "zh-TW")
    assert (phase["scope"] != "交付") == changes
    result = phase.copy()
    propose_visual_scope(plan, request_text, "zh-TW")
    assert phase == result


def test_numbered_design_points_check_the_original_brief():
    from ccc_mcp.core.visual_delivery import story

    assert story("為旅人設計", "設計依據：「旅人」\n設計方向一：用地圖畫出路線\n設計方向二：給「學生」畫校舍") == [
        "「旅人」 · 用地圖畫出路線"]


def test_slide_planning_keeps_maker_preferences_out_of_acceptance():
    from ccc_mcp.core.visual_delivery import brief

    request = "以原創圖形說明上季的銷售趨勢，簡報兩頁"
    planning = brief(["slides"], request, planning=True, external=True)
    assert "設計方向" in planning and "requested facts" in planning
    assert "4-unit" not in planning and "4.5:1" not in planning and "primary color" not in planning
    assert "4.5:1" in brief(["slides"], request)
    assert "4px spacing" in brief(["ui"], "做一頁網站")


def test_foreground_check_distinguishes_ink_from_box_padding_and_background():
    from ccc_mcp.core.slide_geometry import foreground_risks

    def shape(number, left, top, width, height, body, fill):
        return (f'<sp><nvSpPr><cNvPr id="{number}"/></nvSpPr><spPr><xfrm>'
                f'<off x="{left*12700}" y="{top*12700}"/><ext cx="{width*12700}" cy="{height*12700}"/>'
                f'</xfrm><prstGeom prst="ellipse"/>{fill}</spPr>{body}</sp>')

    text = shape(13, 670, 331, 244, 72, '<txBody><bodyPr lIns="45720"/><p><r>'
                 '<rPr sz="2800"/><t>兩位老師</t></r></p></txBody>', '')
    ink = '<solidFill><srgbClr val="186451"/></solidFill>'
    head = shape(23, 691, 353, 40, 39, '', ink)
    blank = shape(25, 806, 353, 40, 39, '', ink)
    transparent = head.replace(ink, '<noFill/>')

    def risks(layers):
        return list(foreground_risks(ET.fromstring(f'<sld><cSld><spTree>{layers}</spTree></cSld></sld>')))

    assert risks(text + head + blank) == [{"text_id": 13, "foreground_id": 23}]
    assert not risks(head + text + transparent + blank)


def test_illustrated_work_matches_the_decision_in_the_original_request():
    from ccc_mcp.core.visual_delivery import editorial_focus

    classes = editorial_focus("家長用的招生簡報")
    meeting = editorial_focus("經營會議簡報，十月到十二月的人次變化")
    other = editorial_focus("新茶上市品牌簡報")
    timetable = editorial_focus("旅遊講座三個場次 09:00、13:30、18:00")
    choices = "攝影展工作坊，週三 15:30–17:00、週五 14：30 至 16：30"
    assert "illustrated comparison" in editorial_focus(choices)
    assert "time a visual scale" not in editorial_focus(choices)
    assert "illustrated comparison" not in editorial_focus(choices + "，請畫時間軸")
    assert "time a visual scale" in editorial_focus(choices + "，請畫時間軸")
    assert "time a visual scale" in timetable
    assert "time a visual scale" not in editorial_focus("開幕，10:00 到 12:00")
    assert "schedule" in classes and "schedule" not in meeting + other
    assert "plot undistorted" in meeting and "plot undistorted" not in classes + other
    assert all("clear text area" in s for s in [classes, meeting, other])


def test_maker_receives_the_analysts_grounded_idea_without_an_extra_call(bridge, human, monkeypatch):
    from conftest import approve

    from ccc_mcp.core import visual_delivery

    brief = "請幫海邊夏令營做招生簡報 camp.pptx，讓孩子認識潮間帶。"
    task = bridge.create_task("demo", brief)["id"]
    approve(bridge)
    summary = "設計方向：「潮間帶」從退潮後石縫裡的小螃蟹帶出觀察路線。\n設計方向：「水族館」放海豚。"
    points = visual_delivery.story(brief, summary)
    monkeypatch.setattr(visual_delivery, "task_direction", lambda *args: points)
    handoff = bridge.build_handoff("demo", "RD", task)["content"]
    assert "小螃蟹" in handoff["visual_focus"] and "水族館" not in handoff["visual_focus"]
    assert "小螃蟹" not in handoff["visual_brief"]
    review = bridge.build_handoff("demo", "REVIEW", task)["content"]["visual_focus"]
    assert "小螃蟹" not in review
    assert "verifiable promises" in review and "tone alone" in review
    assert "tone alone" not in handoff["visual_focus"]


@pytest.mark.parametrize("request_text,explain", [
    ("品牌展覽簡報，介紹陶土、釉料與窯火", True),
    ("Illustrated deck to explain pollination", True),
    ("只列出名稱和時間，不需要介紹內容", False),
    ("給旅人的一頁地圖，不用解說", False),
    ("List the names only, don't explain them", False),
    ("品牌展覽，加入三張照片", False),
])
def test_introduction_follows_requested_detail(request_text, explain):
    from ccc_mcp.core.visual_delivery import introduction_focus

    assert bool(introduction_focus(request_text)) is explain


@pytest.mark.parametrize("topic,expected,check", [
    ("製作一份水力發電原理解說簡報", "transformation", "Trace the change"),
    ("做一份供應鏈週報簡報，列出庫存走勢", "shared scale", "recompute"),
    ("製作布料樣本選購簡報", "deciding differences", "distinguishing detail"),
])
def test_new_decks_share_drawing_aids_and_distinct_review_criteria(bridge, human, topic, expected, check):
    from conftest import approve

    from ccc_mcp.core.visual_delivery import brief, composition_brief

    task = bridge.create_task("demo", topic)["id"]
    approve(bridge)
    planner = composition_brief(topic, "PM")
    assert planner in brief(["slides"], topic, planning=True)
    maker = bridge.build_handoff("demo", "SD/RD", task)["content"]["visual_focus"]
    review = bridge.build_handoff("demo", "REVIEW", task)["content"]["visual_focus"]
    assert "slide_art.py" in maker and expected in maker
    assert "slide_art.py" not in review and check in review
    assert planner not in review and check not in maker


@pytest.mark.parametrize("topic", [
    "沿用原來的風格，修改科普簡報", "新品牌的純文字簡報", "只要圖表的財報簡報",
    "Update the sales presentation using the existing template",
])
def test_deck_composition_preserves_existing_or_plain_work(topic):
    from ccc_mcp.core.visual_delivery import brief, composition_brief, original_deck

    assert not original_deck(topic)
    assert composition_brief(topic, "PM") not in brief(["slides"], topic, planning=True)


def test_pricing_interaction_checks_only_go_to_builder_and_reviewer(bridge, human):
    from conftest import approve

    from ccc_mcp.core.visual_delivery import interaction_focus

    task = bridge.create_task("demo", "建立布料試算網站 index.html，能調整數量與單價")["id"]
    approve(bridge)
    assert "one selection" in bridge.build_handoff("demo", "RD", task)["content"]["visual_focus"]
    assert "independent arithmetic" in bridge.build_handoff("demo", "REVIEW", task)["content"]["visual_focus"]
    assert not interaction_focus("新增網站導覽列", "RD")
    assert not interaction_focus("試算網站", "SA")


@pytest.mark.parametrize("topic", ["做一份分析庫存的簡報", "Make an inventory forecast deck"])
def test_phased_and_single_decks_preserve_opening_balance_in_all_roles(topic):
    from ccc_mcp.core.visual_delivery import brief, composition_brief

    for role in ["PM", "SA", "SD/RD", "REVIEW"]:
        handoff = composition_brief(topic, role)
        assert "previous ending balance" in handoff
        if role in ("SA", "PM"):
            assert "calculation rule" in handoff and "Never freeze" in handoff
            assert handoff in brief(["slides"], topic, planning=True)
    assert "ending balance" not in composition_brief("展覽簡報", "RD")


def test_chart_label_risk_is_linked_to_the_right_slide_and_never_follows_external_links():
    import io
    import zipfile

    from ccc_mcp.core.reader_checks import _chart_label_warnings
    from ccc_mcp.core.slide_geometry import line_label_risk

    xml = '<chart><lineChart><dLbls><showVal val="1"/></dLbls></lineChart></chart>'
    assert line_label_risk(ET.fromstring(xml))
    assert not line_label_risk(ET.fromstring(xml.replace('val="1"', 'val="0"')))
    assert not line_label_risk(ET.fromstring(xml.replace("lineChart", "barChart")))
    assert not line_label_risk(ET.fromstring(xml.replace('<showVal', '<dLblPos val="t"/><showVal')))
    slides = ["ppt/slides/slide4.xml", "ppt/slides/slide2.xml", "ppt/slides/slide1.xml"]
    with zipfile.ZipFile(io.BytesIO(), 'w') as z:
        z.writestr("ppt/charts/chart7.xml", xml)
        for n, mode in [(2, "Internal"), (1, "External")]:
            z.writestr(f"ppt/slides/_rels/slide{n}.xml.rels",
                       f'<rels><r Target="../charts/chart7.xml" TargetMode="{mode}"/></rels>')
        assert list(_chart_label_warnings(z, slides)) == [2]


def test_editable_strokes_preserve_subpaths_and_do_not_require_an_office_installation():
    from ccc_mcp.core.slide_art import _layer

    color, commands, stroke = _layer(("#ea7744", "M0 0 Q4 6 1 0 M5 1 L8 3", 1.5))
    assert (color, stroke) == ("EA7744", 1.5)
    geom, *_ = _geometry(ET.Element("sp"), commands, 50, 50)
    assert len(geom.findall(".//{*}moveTo")) == 2
    assert _layer(("000000", "M0 0 L1 1 Z"))[-1] is None
    for bad in [float("nan"), 0, -1, float("inf")]:
        with pytest.raises(ValueError):
            _layer(("FFFFFF", "M0 0 L1 1", bad))


def test_distinction_check_keeps_user_terms_separate_from_longer_labels(tmp_path):
    import zipfile

    from ccc_mcp.core.reader_checks import slide_inventory
    from ccc_mcp.core.visual_delivery import comparison_pairs

    request_text = "教學生分清蛾和蝴蝶。"
    assert comparison_pairs(request_text) == [("蛾", "蝴蝶")]
    assert comparison_pairs("Distinguish ice from glass.") == [("ice", "glass")]
    assert comparison_pairs("提供一份課表和地圖") == []
    with zipfile.ZipFile(tmp_path / "guide.pptx", "w") as z:
        z.writestr("ppt/presentation.xml", '<doc><sldIdLst><sldId xmlns:r="urn:relationships" r:id="a"/></sldIdLst></doc>')
        z.writestr("ppt/_rels/presentation.xml.rels",
                   '<rels><r Id="a" Target="slides/slide1.xml"/></rels>')
        z.writestr("ppt/slides/slide1.xml",
                   '<doc><sp><p><t>飛蛾</t></p><p><t>蝴</t><t>蝶</t></p></sp></doc>')
    data = slide_inventory(tmp_path, {"changed_files": ["guide.pptx"]}, request=request_text)
    assert data["guide.pptx"][1]["comparison_labels"] == [[False, True]]
    assert "飛蛾" not in str(data)


@pytest.mark.parametrize("topic,medium", [
    ("製作展演簡報，希望像手工剪紙", "剪紙"),
    ("做一份銷售簡報，要有手寫日誌的溫度", "手寫"),
    ("Design a science presentation in woodcut style", "woodcut"),
    ("製作天文簡報，避免水彩風，改用版畫", "版畫"),
    ("製作純文字簡報，介紹剪紙風格", ""),
    ("製作簡報，沿用原有水彩風格", ""),
    ("做一份關於手寫辨識的技術簡報", ""),
    ("Design a presentation without cut-paper effects", ""),
])
def test_art_direction_reaches_production_and_independent_review(bridge, human, topic, medium):
    from conftest import approve

    from ccc_mcp.core.visual_delivery import art_medium, brief

    assert art_medium(topic) == medium
    task = bridge.create_task("demo", topic)["id"]
    approve(bridge)
    planner = brief(["slides"], topic, planning=True)
    maker, reviewer = (bridge.build_handoff("demo", role, task)["content"]["visual_focus"]
                       for role in ("SD/RD", "REVIEW"))
    for instructions in (planner, maker, reviewer):
        assert ("«" in instructions) == bool(medium)
        if medium:
            assert f"«{medium}»" in instructions
    if medium:
        assert "slide_art.py" in maker and "slide_art.py" not in reviewer
        assert "on the actual pages" in reviewer
        assert "on the actual pages" not in maker


def test_decision_deck_leads_with_the_answer_before_implementation_details(bridge, human):
    from conftest import approve

    from ccc_mcp.core.visual_delivery import brief

    topic = "做一份營運簡報，用近期銷量決定明天要準備多少。要有手寫筆記的感覺。"
    task = bridge.create_task("demo", topic)["id"]
    approve(bridge)
    assert "answer in one sentence" in brief(["slides"], topic, planning=True)
    for role in ("RD", "SD/RD"):
        focus = bridge.build_handoff("demo", role, task)["content"]["visual_focus"]
        assert focus.index("open with the answer") < focus.index("slide_art.py")
        assert "Unless the brief specifies another sequence" in focus
        assert "«手寫»" in focus
    review = bridge.build_handoff("demo", "REVIEW", task)["content"]["visual_focus"]
    assert "before decoding a chart" in review
