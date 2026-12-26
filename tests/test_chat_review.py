"""Explicit reviews of real chat outputs, with an isolated, deterministic model substitute."""

import base64
import json
from contextlib import contextmanager

import pytest
from browser_driver import find_chrome
from clean_machine import real_environment
from test_chat import BASE, client, new_chat  # noqa: F401

from ccc_mcp.core import chat_review as review
from ccc_mcp.core import visual_review
from ccc_mcp.service import CCCMCP


def response(mark=7, index=1):
    return (json.dumps({"visual": {key: [index, "畫面焦點很清楚", mark] for key in visual_review.AXES}}),
            {"reported_models": [visual_review.MODEL]})


@pytest.fixture
def completed(client, tmp_path, monkeypatch):  # noqa: F811
    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    chat = new_chat(client)
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda tool: True))
    monkeypatch.setattr(review.walk, "find_chrome", lambda: "browser")
    root = tmp_path / "repo"
    turn = hub.send_chat_message("demo", chat, "做一份互動網頁與簡報", spawn=False)["turns"][-1]["id"]
    files = ["index.html", "assets/site.css", "source.js", "tests/a.htm", "references/guide.pdf", "empty.html",
             "report.pdf", "secret.key", "broken.docx", "book.xlsx", "photo.png", "video.mp4", "gone.html", "app.vue"]
    for name in files:
        path = root / name
        path.parent.mkdir(exist_ok=True)
        if name != "gone.html":
            path.write_bytes(b"%PDF-1.7\n%%EOF\n" if name.endswith(".pdf") else b"<p>Look</p>")
    (root / "empty.html").write_text("<html><head><title>none</title></head><body></body></html>")
    (root / "other.html").write_text("<p>Unrelated</p>")
    hub._add_chat_event("demo", chat, turn, "text", "See `./index.html` and `other.html`.")
    hub._finish_chat_turn("demo", chat, turn, "DONE", files=files)
    calls = []

    def ask(tool, model, prompt, images, timeout, cancelled):
        assert tool == "claude" and model == "claude-haiku-5-5"
        assert "互動網頁" in prompt and "Unrelated" not in prompt and not cancelled()
        calls.append(images)
        return response()

    monkeypatch.setattr(review.experience_ai, "ask", ask)
    url = f"{BASE}/{chat}/reviews"

    def post(action, **fields):
        result = client.post(url, json={"action": action, "turn": turn, **fields})
        assert result.status_code == 200, result.text
        return result.json()

    return hub, root, post, calls, chat, turn, files


def test_only_supported_completed_visual_work_offered_without_opening_files_or_calling_ai(completed, monkeypatch):
    hub, root, post, calls, chat, turn, files = completed
    monkeypatch.setattr(review.reader_export, "candidates", lambda suffix: iter([("fake", None)]))
    monkeypatch.setattr(review, "render", lambda *_: pytest.fail("No render at discovery"))
    links = [{"path": f, "turn": turn} for f in files + ["other.html", "./index.html", "../index.html"]]
    results = post("discover", links=links)
    assert [m["path"] for m in results["matches"]] == ["index.html", "report.pdf", "index.html"]
    assert not results["history"] and not calls
    for path in ("other.html", "source.js", "tests/a.htm", "missing.htm", "empty.html", "book.xlsx", "../index.html"):
        assert post("review", path=path)["reason"] == "unavailable"
    hub.store.execute("UPDATE chat_turns SET status='FAILED' WHERE id=?", (turn,))
    assert not post("discover", links=links)["matches"]
    assert not calls


def test_compare_immutable_versions_reuse_after_restart_and_remove_with_chat(completed, monkeypatch):
    hub, root, post, calls, chat, turn, _ = completed
    page = root / "index.html"
    monkeypatch.setattr(review, "render", lambda *a: ({1280: page.read_bytes(), 375: b"mobile"}, 2))
    first = post("review", path="./index.html")
    assert not first["reused"] and first["versions"][0]["score"]["total"] == 70
    assert post("review", path="index.html")["reused"] and len(calls) == 1
    page.write_bytes(b"<p>New</p>")
    second = post("review", path="index.html")
    assert len(second["versions"]) == len(calls) == 2 and second["current"] != first["current"]
    assert review.history(CCCMCP(hub.home), chat) == second["versions"]
    for data, raw in [(first, b"<p>Look</p>"), (second, b"<p>New</p>")]:
        assert base64.b64decode(post("image", id=data["current"], frame=1280)["image"]) == raw
    assert page.read_bytes() == b"<p>New</p>"
    assert len(hub.get_chat("demo", chat)["turns"]) == 1
    hub.delete_chat("demo", chat)
    assert not hub.store.one("SELECT * FROM chat_reviews")
    assert not hub.store.one("SELECT * FROM chat_review_images")


def test_no_other_chat_can_read_evidence_or_select_model(completed, client, monkeypatch):  # noqa: F811
    hub, root, post, calls, chat, turn, _ = completed
    monkeypatch.setattr(review, "render", lambda *a: ({1: b"report"}, 1))
    version = post("review", path="report.pdf")
    url = f"{BASE}/{new_chat(client)}/reviews"
    assert not client.post(url, json={"action": "history"}).json()["versions"]
    assert client.post(url, json={"action": "image", "id": version["current"], "frame": 1}).status_code == 400
    assert client.post(url, json={"turn": turn, "action": "review", "path": "report.pdf"}).json()["reason"] == "unavailable"
    assert client.post(f"{BASE}/{chat}/reviews", json={"action": "review", "path": "report.pdf", "turn": turn,
                                                     "model": "other"}).status_code == 400
    assert len(calls) == 1


@pytest.mark.parametrize("reason", ["answer", "model", "blank", "changed"])
def test_no_score_without_matching_evidence_and_haiku_receipt(completed, monkeypatch, reason):
    _, root, post, calls, *_ = completed
    monkeypatch.setattr(review, "render", lambda *a: ({} if reason == "blank" else {1: b"report"}, 1))

    def judge(*args):
        assert reason != "blank"
        if reason == "changed":
            (root / "report.pdf").write_bytes(b"%PDF-1.7\n%%EOF\nchanged")
        answer, usage = response(index=2 if reason == "answer" else 1)
        return answer, ({"reported_models": ["other"]} if reason == "model" else usage)

    monkeypatch.setattr(review.experience_ai, "ask", judge)
    assert post("review", path="report.pdf")["reason"] == reason
    assert not post("history")["versions"]


@pytest.mark.integration
def test_browser_measures_two_sizes_and_stylesheet_changes_without_uploading_source(completed, monkeypatch):
    chrome = find_chrome()
    if not chrome:
        pytest.skip("Chrome or Edge required")
    hub, root, post, calls, *_ = completed
    original = review.walk.launch_browser
    monkeypatch.setattr(review.walk, "find_chrome", lambda: chrome)
    monkeypatch.setattr(review.walk, "launch_browser", lambda pw, exe: original(pw, exe, real_environment()))
    (root / "index.html").write_text('<link rel="stylesheet" href="assets/site.css"><p>Hello</p>')
    style = root / "assets/site.css"
    style.write_text("body{background: white}")
    a = post("review", path="index.html")
    assert a["versions"][0]["frames"] == [1280, 375]
    assert post("review", path="index.html")["reused"]
    style.write_text("body{background: lightblue}")
    b = post("review", path="index.html")
    assert a["current"] != b["current"] and len(calls) == 2
    assert all(png.startswith(b"\x89PNG") for pair in calls for png in pair)

    @contextmanager
    def fake_pages(browser, pdf):
        yield 3, lambda n: dict(blank=n == 2, text=[], png=str(n).encode())

    monkeypatch.setattr(review.reader_pdf, "pages", fake_pages)
    assert post("review", path="report.pdf")["versions"][0]["frames"] == [1, 3]
    assert calls[-1] == [b"1", b"3"]


def test_history_limits_evidence_without_renumbering_saved_versions(completed, monkeypatch):
    hub, root, post, calls, chat, turn, _ = completed
    monkeypatch.setattr(review, "render", lambda root, path, cancelled: ({1280: path.read_bytes(), 375: b"phone"}, 2))
    for i in range(11):
        (root / "index.html").write_bytes(f"<p>{i}</p>".encode())
        result = post("review", path="index.html")
    assert [v["version"] for v in result["versions"]] == list(range(11, 1, -1))
    assert len(hub.store.all("SELECT frame FROM chat_review_images")) == 20
