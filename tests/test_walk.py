import io
import json
from pathlib import Path

import pytest
from browser_driver import find_chrome
from clean_machine import real_environment

from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.interfaces import walk


@pytest.mark.parametrize("value", ["https://example.org", "http://127.0.0.2", "http://a@localhost",
                                    "http://example.org\\@localhost", "file://host/index.html",
                                    "//host/share/index.html", "../index.html", ".git/index.html"])
def test_only_loopback_or_project_pages(tmp_path, value):
    with pytest.raises((BridgeError, ValueError)):
        walk.address(tmp_path, value)


def test_stops_at_the_budget_even_when_actions_fail(bridge):
    tour = walk.Walk(None, bridge, "demo")
    for _ in range(20):
        assert tour.step('["shot"]', RuntimeError)["error"] == "target"
    assert tour.step('["shot"]', RuntimeError)["error"] == "budget"


@pytest.mark.integration
def test_nested_field_caption_with_help_text_still_requires_an_exact_unique_name(bridge, human):
    if not find_chrome():
        pytest.skip("Chrome or Edge required for a real walkthrough")
    page = Path(bridge.project("demo")["root"]) / "form.html"
    page.write_text("""<meta charset=utf-8>
        <label for=arrive><span>報到日</span><input type=date id=arrive
          onchange="document.querySelector('p').textContent=this.value"><small>含當日</small></label>
        <label><span>地點</span><input><small>填城市</small></label>
        <label><span>地點</span><input><small>填地址</small></label><p></p>""", encoding="utf-8")
    stream = io.StringIO()
    actions = [["open", page.name], ["fill", "報到日", "2027-06-02"], ["read"],
               ["fill", "報到", "other"], ["fill", "含當日", "other"], ["fill", "地點", "other"]]
    walk.run(bridge, "demo", map(json.dumps, actions), stream, env=real_environment())
    rows = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert not rows[1].get("error") and "2027-06-02" in rows[2]["screen"]
    assert [row["error"] for row in rows[3:]] == ["missing", "missing", "ambiguous"]


@pytest.mark.integration
def test_try_a_page_with_an_empty_profile_and_save_its_evidence(bridge, human):
    if not find_chrome():
        pytest.skip("Chrome is required for a real walkthrough")
    bridge.authorize_project_web("demo", "demo")
    root = Path(bridge.project("demo")["root"])
    page = root / "我的 page.html"
    page.write_text("""<!doctype html><meta charset=utf-8>
    <style>@media (prefers-color-scheme: light) { strong {display:none} }</style><strong>夜間</strong>
    <label>類型<select onchange="document.querySelector('em').textContent=this.value">
    <option>其他</option><option>個人</option></select></label><em></em>
    <label>專案名稱 <input id=namebox></label>
    <button onclick="localStorage.test=namebox.value;document.querySelector('p').textContent=localStorage.test">建立</button>
    <p></p><script>document.querySelector('p').textContent=localStorage.test||'沒資料'</script>
    <div style="height:1800px"></div>""", encoding="utf-8")
    actions = [["open", page.name], ["fill", "專案名稱", "我的網站"], ["click", "建立"],
               ["width", 375], ["shot"], ["scroll", 500], ["read"], ["open", page.as_uri()],
               ["open", "http://example.com"], ["select", "類型", "個人"], ["theme", "dark"], ["theme", "light"]] + [["unknown"]] * 45
    stream = io.StringIO()
    walk.run(bridge, "demo", map(json.dumps, actions), stream, env=real_environment())
    rows = list(map(json.loads, stream.getvalue().splitlines()))
    assert len(rows) == 50 and rows[-1]["left"] == 0
    assert "沒資料" in rows[0]["screen"] and "我的網站" in rows[2]["screen"]
    assert "沒資料" in rows[7]["screen"] and "我的網站" not in rows[7]["screen"]
    assert rows[8]["error"] == "load"
    assert rows[9]["screen"].count("個人") == 2
    assert "夜間" in rows[10]["screen"] and "夜間" not in rows[11]["screen"]
    assert "screen" in rows[5] and "screen" in rows[6]
    assert Path(rows[4]["path"]).is_relative_to(bridge.home / "experience")
    assert int.from_bytes((root / rows[4]["path"]).read_bytes()[16:20], "big") == 375


@pytest.mark.integration
def test_keyboard_canvas_boundaries_and_click_diagnostics(bridge, human):
    if not find_chrome():
        pytest.skip("Chrome is required to test actual key and pointer events")
    bridge.authorize_project_web("demo", "demo")
    root = Path(bridge.project("demo")["root"])
    (root / "game.html").write_text("""<!doctype html><meta charset=utf-8>
    <canvas width=200 height=120 onclick="msg.textContent='canvas-hit'"></canvas>
    <button>儲存</button><button>儲存</button><button disabled>下載</button>
    <button aria-label="第一項">項目</button>
    <p id=msg></p>
    <script>document.addEventListener('keydown',e=>{
      msg.textContent='key-'+e.code+(e.shiftKey?'-shift':'')
    })</script>""", encoding="utf-8")
    keys = sorted(walk.KEYS)
    actions = [["width", 375], ["open", "game.html"], ["shot"], ["click_at", 50, 50],
               ["click", "不存在"], ["click", "儲存"], ["click", "下載"], ["press", "Control+L"],
               ["click_at", -1, 4], ["click_at", 375, 0], ["click_at", 2, 900], ["click_at", True, 1],
               ["click_at", 374, 899], ["click", "第一項"], *[["press", key] for key in keys]]
    stream = io.StringIO()
    walk.run(bridge, "demo", map(json.dumps, actions), stream, env=real_environment())
    rows = list(map(json.loads, stream.getvalue().splitlines()))
    assert "canvas-hit" in rows[3]["screen"]
    assert [row.get("error") for row in rows[4:12]] == [
        "missing", "ambiguous", "blocked", "key", "point", "point", "point", "point"]
    assert len(rows[5]["candidates"]) == rows[5]["matches"] == 2
    assert "screen" in rows[12] and "screen" in rows[13]
    assert set(keys) == {"Space", "Enter", "Escape", "Tab", "Shift+Tab", "Backspace",
                         "ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight"}
    for key, row in zip(keys, rows[14:], strict=True):
        assert "key-" + ("Tab-shift" if key == "Shift+Tab" else key) in row["screen"]


@pytest.mark.integration
def test_local_utf8_fallback_preserves_declared_encodings(bridge, human):
    if not find_chrome():
        pytest.skip("Chrome is required to verify browser encoding detection")
    root = Path(bridge.project("demo")["root"])
    (root / "demo.html").write_text(
        '<button onclick="this.textContent=123">重複</button>', encoding="utf-8")
    # An ASCII-only document is also valid UTF-8. Its explicit charset must still win.
    (root / "declared.html").write_text(
        '<meta charset=big5><link rel="stylesheet" href="style.css"><button></button>'
        '<script src="action.js"></script>', encoding="ascii")
    (root / "style.css").write_text('button { --name: 樣式; }', encoding="utf-8")
    (root / "action.js").write_text(
        "const b=document.querySelector('button'); b.textContent=document.characterSet+'中文'+"
        "getComputedStyle(b).getPropertyValue('--name').trim()", encoding="utf-8")
    (root / "legacy.html").write_bytes('<meta charset="big5"><button>繁體中文</button>'.encode("big5"))
    stream = io.StringIO()
    actions = [["open", "demo.html"], ["read"], ["click", "重複"],
               ["open", "declared.html"], ["open", "legacy.html"], ["click", "繁體中文"]]
    walk.run(bridge, "demo", map(json.dumps, actions), stream, env=real_environment())
    rows = list(map(json.loads, stream.getvalue().splitlines()))
    assert "重複" in rows[1]["screen"] and "123" in rows[2]["screen"]
    assert "Big5中文樣式" in rows[3]["screen"]
    assert "繁體中文" in rows[4]["screen"] and "screen" in rows[5]


def _walk_pages(bridge, actions):
    if not find_chrome():
        pytest.skip("Chrome or Edge is required to measure the actual rendered page")
    bridge.authorize_project_web("demo", "demo")
    stream = io.StringIO()
    walk.run(bridge, "demo", map(json.dumps, actions), stream, env=real_environment())
    return list(map(json.loads, stream.getvalue().splitlines()))


@pytest.mark.integration
def test_shot_measures_contrast_inherited_background_clipping_and_target_size(bridge, human):
    root = Path(bridge.project("demo")["root"])
    html = """<!doctype html><style>
    body { margin:0; background:black; overflow-x:hidden }
    form { width:420px; background:white; color:#d0d7de }
    button { padding:0; width:18px; height:18px; background:white; color:black }
    </style><form><p>預約完成</p><p>已儲存</p>
    <span style="color:#888;font-size:24px">大字</span>
    <button aria-label="關閉">×</button><button>+</button></form>"""
    (root / "bad.html").write_text(html, encoding="utf8")
    good = html.replace("420px", "100%").replace("#d0d7de", "#222").replace("18px", "32px")
    (root / "good.html").write_text(good, encoding="utf8")
    many = "".join(f'<div style="color:rgb({i},220,210)">label</div>' for i in range(100, 240, 5))
    (root / "many.html").write_text(many, encoding="utf8")
    rows = _walk_pages(bridge, [["width", 375], ["open", "bad.html"], ["shot"], ["open", "good.html"],
                                ["shot"], ["open", "many.html"], ["shot"]])
    checks = {item["type"]: item for item in rows[2]["checks"]}
    assert rows[2]["left"] == 47 and rows[2]["shots_left"] == 19
    assert checks["overflow"]["targets"] == [{"tag":"form", "label":"", "side":"right", "rank":5}]
    assert [t["label"] for t in checks["target_size"]["targets"]] == ["關閉", "+"]
    assert checks["contrast"]["text"] == "預約完成"
    assert checks["contrast"]["value"] == "1.45:1" and checks["contrast"]["count"] == 2
    assert checks["overflow"]["value"] == "45px" and checks["overflow"]["x"] == 0
    assert checks["target_size"]["value"] == "18×18px" and checks["target_size"]["text"] == "關閉"
    assert rows[4]["checks"] == []
    checks = rows[6]["checks"]
    assert len([c for c in checks if not c["type"].startswith("design_")]) == 10
    assert [c["type"] for c in checks if c["type"].startswith("design_")] == ["design_colors"]


@pytest.mark.integration
def test_clicks_real_labels_for_small_radios_and_checkboxes_without_forcing(bridge, human, monkeypatch):
    # Keep Playwright's hit-test diagnostics in captured stderr on failures.
    monkeypatch.setenv("DEBUG", "pw:api")
    root = Path(bridge.project("demo")["root"])
    # Give the labels a defined hit area across platform fonts. The actual inputs
    # must stay tiny, transparent and unable to receive pointer events.
    (root / "book.html").write_text("""<!doctype html><meta charset=utf-8><style>
    label {display:inline-block;line-height:24px;padding:4px 8px}
    input {position:absolute;opacity:0;width:1px;height:1px;pointer-events:none}
    .cover {position:absolute;inset:0;background:white}</style>
    <div role="radiogroup" aria-label="時段">
      <input type="radio" name="t" id="a"><label for="a">10:00</label>
      <input type="radio" name="t" id="b"><label for="b">13:30</label>
      <input type="radio" name="t" id="c" disabled><label for="c">15:00</label>
    </div>
    <div role="radiogroup" aria-label="備用"><input type="radio" name="p" id="alt"><label for="alt">10:00</label></div>
    <label><input type="checkbox">通知我</label>
    <div style="position:relative"><label><input type="checkbox">被遮住</label><div class=cover></div></div>""",
    encoding="utf8")
    rows = _walk_pages(bridge, [["open", "book.html"], ["click", "13:30"], ["select", "時段", "10:00"],
                                ["click", "15:00"], ["select", "時段", "15:00"], ["click", "通知我"],
                                ["click", "被遮住"], ["select", "時段", "16:00"]])
    assert all("screen" in rows[i] for i in (0, 1, 2, 5)), [r.get("error") for r in rows]
    assert 'radio "13:30" [checked]' in rows[1]["screen"]
    assert 'radio "10:00" [checked]' in rows[2]["screen"].split("備用")[0]
    assert 'checkbox "通知我" [checked]' in rows[5]["screen"]
    assert [rows[i]["error"] for i in (3, 4, 6, 7)] == ["blocked", "blocked", "blocked", "missing"]


@pytest.mark.integration
def test_open_retries_only_a_transient_local_response_once(bridge, human):
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/favicon.ico":
                self.send_error(404)
                return
            calls.append(self.path)
            self.send_response(404 if self.path == "/missing" else 200 if len(calls) == 2 else 503)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<button>ready</button>")

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        url = f"http://127.0.0.1:{server.server_port}"
        try:
            rows = _walk_pages(bridge, [["open", url], ["open", url + "/missing"], ["open", url + "/busy"]])
        finally:
            server.shutdown()
            worker.join(5)
    assert calls == ["/", "/", "/missing", "/busy", "/busy"]
    assert "ready" in rows[0]["screen"] and rows[0]["left"] == 49
    assert rows[1]["error"] == rows[2]["error"] == "load"


def test_round_timeout_stops_a_worker_waiting_for_input_and_preserves_flushed_steps(tmp_path):
    import subprocess
    import sys

    log = tmp_path / "steps.jsonl"
    # Same idle state as a browser waiting for the next line, without a machine-specific shell.
    code = """import sys, json
from pathlib import Path
Path(sys.argv[1]).write_text(json.dumps(dict(step=1)), encoding='utf-8')
print('ready', flush=True)
sys.stdin.readline()
"""
    with subprocess.Popen([sys.executable, "-u", "-c", code, str(log)], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as process:
        try:
            assert process.stdout.readline().strip() == "ready"
            assert walk._wait_for_round(process, 0.2) is None
            assert process.wait(timeout=5) is not None
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
    assert json.loads(log.read_text(encoding="utf-8")) == {"step": 1}


@pytest.mark.integration
def test_walk_piped_one_request_at_a_time_reads_ten_consecutive_forms(bridge):
    import subprocess
    import sys
    from queue import Queue
    from threading import Thread

    from ccc_mcp.adapters.agents.base import terminate_tree

    if not find_chrome():
        pytest.skip("Chrome or Edge is required for the interactive walk CLI")
    root = Path(bridge.project("demo")["root"])
    (root / "表單.html").write_text(
        '<form><label>姓名<input></label><label><input type="radio">下午</label>'
        '<button>預約</button></form>', encoding="utf-8")
    (root / "文字.html").write_text("<p>說明</p>", encoding="utf-8")
    actions = [["width", 1280], ["open", "表單.html"], ["open", "文字.html"]] + [["open", "表單.html"]] * 10
    cmd = [sys.executable, "-m", "ccc_mcp", "--home", str(bridge.home), "--project", "demo", "walk"]
    replies = Queue()

    def collect(stream):
        for line in stream:
            replies.put(line)
        replies.put(None)

    with subprocess.Popen(cmd, cwd=bridge.home, env=real_environment(), stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1) as proc:
        reader = Thread(target=collect, args=(proc.stdout,), daemon=True)
        reader.start()
        try:
            for index, action in enumerate(actions, 1):
                proc.stdin.write(json.dumps(action, ensure_ascii=False) + "\n")
                proc.stdin.flush()
                line = replies.get(timeout=60)
                assert line, "walk exited without a reply"
                row = json.loads(line)
                assert row["step"] == index and row["left"] == walk.MAX_ACTIONS - index
                if action[0] == "open":
                    assert "screen" in row, row
                    assert ("預約" if action[1] == "表單.html" else "說明") in row["screen"]
            proc.stdin.close()
            assert proc.wait(timeout=30) == 0
        finally:
            if proc.poll() is None:
                terminate_tree(proc)
            reader.join(timeout=5)


def test_snapshot_timeout_retries_only_the_read_and_never_replays_actions(bridge):
    from unittest.mock import Mock

    from playwright.sync_api import Error, TimeoutError

    tour = walk.Walk(None, bridge, "demo")
    tour.page = Mock(url="http://localhost/")
    tour.open = Mock()
    tour.click = Mock(return_value=True)
    control = Mock()
    control.get_attribute.return_value = "combobox"
    tour.control = Mock(return_value=control)
    snapshot = tour.page.locator.return_value.aria_snapshot
    snapshot.side_effect = [TimeoutError("busy"), "ready"]
    assert tour.step('["click","送出"]', Error) == {"screen": "ready"}
    tour.click.assert_called_once()
    assert tour.actions == 1 and snapshot.call_count == 2

    snapshot.side_effect = TimeoutError("busy")
    actions = [["open", "index.html"], ["click", "送出"], ["select", "日期", "今天"],
               ["fill", "姓名", "測試"], ["width", 375], ["read"]]
    for action in actions:
        assert tour.step(json.dumps(action), Error) == {"error": "read"}
    assert snapshot.call_count == 2 * (1 + len(actions))
    tour.open.assert_called_once()
    assert tour.click.call_count == 2
    control.fill.assert_called_once()
    control.select_option.assert_called_once()
    tour.page.set_viewport_size.assert_called_once()
    assert "read" in walk.hint("read") and walk.hint("read") != walk.hint("load")
    tour.open.side_effect = TimeoutError("navigation failed")
    assert tour.step('["open","index.html"]', Error) == {"error": "load"}


@pytest.mark.integration
def test_mobile_target_check_exempts_prose_links_but_keeps_small_controls(bridge, human):
    root = Path(bridge.project("demo")["root"])
    (root / "links.html").write_text("""<!doctype html><style>
    body {font:16px/18px sans-serif}
    button, .icon, input {box-sizing:border-box; padding:0; display:inline-block}
    button, .icon {width:16px; height:16px}
    .big {width:80px; height:32px}
    input {width:120px; height:21px}
    </style>
    <p>文字中的<a href="#">行內連結</a>不算太小。</p>
    <p><strong>閱讀</strong><span><a href="#">注意事項</a></span></p>
    <p style="margin:40px 0"><a href="#">獨立連結</a></p>
    <button aria-label="取消">×</button><a class="icon" href="#" aria-label="關閉">×</a>
    <button class="big">報名</button><div style="margin-top:40px"><input style="display:block" aria-label="姓名"><button class="big" style="display:block">確認</button></div>""", encoding="utf8")
    rows = _walk_pages(bridge, [["width", 375], ["open", "links.html"], ["shot"]])
    sizes = {item["text"]: (item["value"], item["count"])
             for item in rows[2]["checks"] if item["type"] == "target_size"}
    assert set(sizes) == {"取消", "姓名"}
    assert sizes["取消"] == ("16×16px", 2)
    assert sizes["姓名"] == ("120×21px", 1)


@pytest.mark.integration
def test_overflow_identifies_clipped_controls_and_text_instead_of_the_wrapper(bridge, human):
    root = Path(bridge.project("demo")["root"])
    header = """<!doctype html><style>body{margin:0;overflow-x:hidden}form{width:420px}
       input,select,button{display:block;box-sizing:border-box;width:100%;height:32px}
       p,h2{white-space:nowrap}</style>"""
    long_text = "這是一段會被截掉的週末手作課程介紹" * 4
    form = f"""<form><h2>{long_text}</h2>
      <label>姓名<input value="PRIVATE_INPUT"></label>
      <label for="email">Email</label><input id="email" value="PRIVATE_EMAIL">
      <label>場次<select><option>週六上午</option></select></label>
      <button>送出報名</button></form>"""
    (root / "form.html").write_text(header + form, encoding="utf8")
    (root / "text.html").write_text(header + f"<p>{long_text}</p>", encoding="utf8")
    (root / "heading.html").write_text(header + f"<form><p>{long_text}</p><h2>重要提醒{long_text}</h2></form>",
                                       encoding="utf8")
    actions = [["width",375]]
    for name in ("form", "text", "heading"):
        actions.extend([["open", name + ".html"], ["shot"]])
    rows = _walk_pages(bridge, actions)
    form, paragraph, heading = [[i for i in rows[n]["checks"] if i["type"] == "overflow"] for n in (2, 4, 6)]
    assert len(form) == 1 and form[0]["value"] == "45px" and form[0]["text"] == "送出報名"
    assert [t["label"] for t in form[0]["targets"]] == ["送出報名", "姓名", "Email"]
    assert "PRIVATE" not in str(form) and "週六上午" not in str(form)
    assert paragraph[0]["text"].startswith("這是一段會被截掉")
    assert heading[0]["text"].startswith("重要提醒")


@pytest.mark.integration
def test_clipped_live_region_cannot_become_an_overflow_repair(bridge, human):
    root = Path(bridge.project("demo")["root"])
    common = """<!doctype html><style>body{margin:0}p{position:absolute;left:350px;white-space:nowrap}
    .visually-hidden{width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
    .sr-only{width:1px;height:1px;clip-path:inset(50%)}</style>"""
    actions = [["width", 375]]
    for i, attrs in enumerate(('class="visually-hidden" aria-live="polite"', 'class="sr-only"',
                               'aria-hidden="true"', 'style="width:0;height:0"', 'style="opacity:0"', '')):
        path = f"page{i}.html"
        (root/path).write_text(common + f'<p {attrs}><span>已加入台灣阿里山日曬咖啡豆</span></p>', encoding="utf8")
        actions.extend([["open", path], ["shot"]])
    rows = _walk_pages(bridge, actions)
    assert [any(c["type"] == "overflow" for c in row["checks"]) for row in rows[2::2]] == [False]*5 + [True]
