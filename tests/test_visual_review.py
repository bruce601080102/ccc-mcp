"""The score describes existing visual evidence and has no authority to change the work."""

import json
from pathlib import Path

import pytest
from browser_driver import find_chrome
from clean_machine import real_environment
from test_experience import TASK, accepted, browser, work

from ccc_mcp.adapters import experience_ai
from ccc_mcp.core import experience
from ccc_mcp.core import visual_review as review
from ccc_mcp.interfaces import walk


def marks(mark=8, picture=1):
    return [[picture, f"detail {n}", mark] for n in range(6)]


@pytest.mark.parametrize(("brief", "purpose"), [
    ("用年報向董事會提案，讓他們決定是否展店", "decision"),
    ("讓學員理解細胞分裂", "learning"),
    ("Create a brand identity for an observatory", "identity"),
    ("旅客用篩選找無障礙房間", "interaction"),
    ("Design a public health campaign", "identity"),
    ("Explain distributed storage", "learning"),
    ("A dashboard for airport ground staff", "interaction"),
    ("Evaluate a pension fund", "decision"),
    ("為市立圖書館做一份出版品", "general"),
    ("為市立圖書館做一份操作指南", "learning"),
])
def test_weights_follow_purpose_across_subjects(brief, purpose):
    profiles, points = review.weights(brief)
    assert profiles == [purpose]
    assert points == list(review.PROFILES[purpose]) and sum(points) == 100


def test_blended_weights_dont_depend_on_repetition_or_order():
    purposes = ["品牌形象", "決策", "教學", "表單"]
    for count in range(1, 5):
        brief = " ".join(purposes[:count])
        result = review.weights(brief)
        assert result == review.weights(" ".join(reversed(purposes[:count])) + " 品牌形象" * 3)
        assert sum(result[1]) == 100 and len(result[0]) == count
        for mark in (0, 5, 10):
            rating = review.score(brief, review.observations(marks(mark), [1]))
            assert rating["total"] == mark * 10


@pytest.mark.parametrize("bad", [None, [], marks()[:-1], marks(11), marks(-1), marks(True),
                                  marks(7.7), marks(8, 0), marks(8, 3), [[1, " ", 7]] * 6])
def test_no_guessing_missing_evidence_or_invalid_ratings(bad):
    good = review.observations(marks(), [3])
    assert review.score("", good + review.observations(bad, [1, 2])) is None
    assert review.score("", review.observations(marks(), [])) is None


def test_document_batches_weight_each_page_once_and_preserve_real_references():
    batches = review.observations(marks(6, 2), [1, 3, 4]) + review.observations(marks(10), [7])
    result = review.score("guide", batches)
    assert result["total"] == 70 and result["count"] == 4
    assert all(item["picture"] == 3 for item in result["items"])
    rows = marks(6) + marks(8, 2)
    assert review.score("", review.observations(rows, [2, 9]))["total"] == 70
    assert review.score("", review.observations(rows[::-1], [2, 9])) is None


@pytest.mark.integration
def test_web_rating_is_observational_only_and_is_reused(bridge, human, monkeypatch):
    browser(bridge, monkeypatch)
    root = Path(bridge.project("demo")["root"])
    page = root / "index.html"
    page.write_text("<h1>Guide</h1>", encoding="utf8")
    before = page.read_bytes()
    calls = []

    def answer(provider, model, text, pictures, *_):
        assert provider == "claude" and model == "claude-haiku-5-5"
        calls.append(text)
        assert len(pictures) == 2
        if len(calls) == 1:
            assert review.RUBRIC not in text
            response = {"cases": [{"flow": "讀標題", "actions": []}]}
        else:
            assert review.RUBRIC in text
            response = {"visual": marks(0, 2), "issues": [],
                        "flows": [dict(shot=name, status="完成", evidence="Guide") for name in ("03.png", "04.png")]}
        return json.dumps(response), {"reported_models": [model]}

    monkeypatch.setattr(experience_ai, "ask", answer)
    report = work(bridge, accepted(bridge, monkeypatch, "做一頁網頁，教學標題 Guide")[0])
    assert report["status"] == "done" and "visual_review" in report, (report.get("reason"), report.get("steps"))
    rating = report["visual_review"]
    assert rating["total"] == 0 and rating["items"][0]["picture"] == "04.png"
    assert not report.get("repair") and not report["issues"] and before == page.read_bytes()
    assert experience.delivery_state("PASSED", report) == "PASSED"
    again = work(bridge, bridge.start_experience("demo", "task", TASK))
    assert again["status"] == "reused" and again["visual_review"] == rating and len(calls) == 2
    assert experience.delivery_state("PASSED", dict(report, issues=[{"type": "死路"}],
                                                   visual_review={"total": 100})) == experience.DELIVERED


@pytest.mark.integration
def test_visual_rating_preference_is_optional_local_and_resettable():
    from playwright.sync_api import sync_playwright

    chrome = find_chrome()
    if not chrome:
        pytest.skip("Chrome or Edge required")
    assets = Path(walk.__file__).parent / "webui_static"
    rating = review.score("guide", review.observations([[1, "<b>review</b>", 10], *marks(5)[1:]], [3]))
    with sync_playwright() as pw:
        instance = walk.launch_browser(pw, chrome, real_environment())
        page = instance.new_page(viewport={"width": 375, "height": 900})
        page.route("http://127.0.0.1/**", lambda route: route.fulfill(content_type="text/html", body="<body></body>"))
        page.goto("http://127.0.0.1/")
        for file in ("i18n.js", "experience.js"):
            page.add_script_tag(path=str(assets / file))
        page.evaluate("""rating => {
            window.cccI18n.setLocale("zh-TW");
            cccExperience.bind();
            const escape = text => String(text).replaceAll('<', '&lt;');
            const file = {name:'a.pdf',visual_review:rating};
            window.draw = () => document.body.innerHTML = cccExperience.html("demo", {
              issues:[], shots:[{document:'a.pdf',page:3,name:'09.png',flow:'第 3 頁'}],
              steps:[],status:'done',documents:['a.pdf'],reading:[file]
            }, escape);
            draw();
        }""", rating)
        toggle = page.locator(".xp-rating summary")
        toggle.click()
        assert "60 / 100" in toggle.inner_text()
        assert page.locator(".xp-rating b").count() == 0
        assert page.locator(".xp-rating button[data-name='09.png']").count() == 6
        choice = page.locator("[data-review-focus]")
        assert choice.input_value() == ""
        choice.select_option("0")
        page.evaluate("draw()")
        toggle.click()
        assert choice.input_value() == "0" and "64 / 100" in choice.locator("option:checked").inner_text()
        assert "60 / 100" in toggle.inner_text()
        choice.select_option("")
        assert page.evaluate("localStorage.getItem('ccc_visual_review_focus')") is None
        instance.close()


def test_named_axes_cannot_be_swapped_by_output_order_or_coerce_bad_scores():
    data = {key: ["1", "具體視覺效果", str(n)] for n, key in reversed(list(enumerate(review.AXES)))}
    result = review.score("identity", review.observations(data, ["04.png"]))
    assert result["items"][0]["points"] == 0
    assert result["items"][5]["points"] == result["items"][5]["limit"] / 2
    for invalid in ["7.2", "70%", True, "11"]:
        data[review.AXES[1]][2] = invalid
        assert review.score("", review.observations(data, [1])) is None
    assert review.score("", review.observations(json.loads("{" + review.FIELD[1:] + "}")["visual"], [1])) is None


def test_broken_optional_rating_never_discards_completed_findings_or_recovers_edits():
    from ccc_mcp.core.experience_session import Unfinished, parse_answer

    for reading, field in [(True, "tasks"), (False, "flows")]:
        original = {field: [{"evidence": "ok"}], "issues": [{"type": "死路"}]}
        broken = json.dumps(original)[:-1] + ', "visual": [{"1","detail",4}]}'
        assert parse_answer(broken, reading=reading, rated=True) == original
        with pytest.raises(Unfinished):
            parse_answer(broken, reading=reading)
        with pytest.raises(Unfinished):
            parse_answer(broken + ', "issues":[]}', reading=reading, rated=True)
    with pytest.raises(Unfinished):
        parse_answer('{"edits": [], "visual": [[', rated=True)
