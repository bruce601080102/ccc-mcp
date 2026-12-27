import json
import sys
from pathlib import Path

import pytest
from browser_driver import find_chrome
from clean_machine import real_environment
from phase_support import make_ready_goal, plan_dict
from starlette.testclient import TestClient

from ccc_mcp import experience_worker
from ccc_mcp.adapters import experience_ai
from ccc_mcp.core import experience, experience_session, experience_store
from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.interfaces import walk
from ccc_mcp.interfaces.web import create_app

REQ = "做一個活動報名頁，按下報名顯示成功訊息。"
TASK = "TASK-0001"


def accepted(bridge, monkeypatch, requirement=REQ):
    jobs = []
    monkeypatch.setattr(experience, "spawn", lambda home, run: jobs.append(run))
    bridge.authorize_project_web("demo", "demo")
    bridge.configure_role("demo", "RD", "claude", "haiku", "low")
    task = bridge.create_task("demo", requirement, new_stream=True)
    assert task["id"] == TASK
    bridge.store.execute("UPDATE tasks SET state='AWAITING_PM_REVIEW' WHERE project_id='demo' AND id=?", (TASK,))
    bridge.accept_local("demo", TASK)
    return jobs


def work(bridge, run):
    row = bridge.store.one("SELECT * FROM experience_runs WHERE id=?", (run,))
    experience_worker.work(bridge, row)
    return bridge.experience("demo", "task", TASK)


def test_document_skips_entire_check(bridge, human, monkeypatch):
    assert accepted(bridge, monkeypatch, "寫一份安裝說明文件") == []
    assert bridge.get_task_status("demo", TASK)["experience"]["status"] == "skipped"
    assert not bridge.experience_usage("demo", TASK)


def test_load_failure_never_becomes_a_delivery_failure(bridge, human, monkeypatch):
    jobs = accepted(bridge, monkeypatch)
    assert bridge.get_task_status("demo", TASK)["state"] == experience.ACTIVE
    assert bridge.start_experience("demo", "task", TASK, force=True) == jobs[0]
    assert len(jobs) == 1
    report = work(bridge, jobs[0])
    assert report["status"] == "incomplete" and report["reason"] == "load"
    assert not report["issues"] and not bridge.experience_usage("demo", TASK)
    assert bridge.get_task_status("demo", TASK)["state"] == "COMPLETED"


def test_dead_end_is_delivered_but_not_passed(bridge, human, monkeypatch):
    jobs = accepted(bridge, monkeypatch)
    experience.finish_run(bridge, jobs[0], "done", {"issues": [{"type": "死路"}]})
    assert bridge.get_task_status("demo", TASK)["state"] == experience.DELIVERED
    assert bridge.work_overview("demo")["singles"][0]["state"] == experience.DELIVERED
    assert experience.delivery_state("PASSED", {"status":"reused", "issues":[{"type":"死路"}]}) == experience.DELIVERED
    assert experience.delivery_state("PASSED", {"status":"done", "issues":[{"type":"卡住"}]}) == "PASSED"


def test_goal_only_schedules_on_final_acceptance(bridge, human, monkeypatch):
    jobs = []
    monkeypatch.setattr(experience, "spawn", lambda home, run: jobs.append(run))
    cmd = [sys.executable, "-m", "pytest"]
    plan = plan_dict(cmd)
    plan["phases"][0]["outputs"] = ["index.html"]
    g = make_ready_goal(bridge, cmd, plan=plan)
    run = bridge.start_goal_run("demo", g["id"], adapter="fake", spawn=False)
    assert not jobs
    assert bridge._set_goal_status(run["id"], "PASSED")
    assert len(jobs) == 1
    view = bridge.get_goal_run("demo", run["id"])
    assert view["delivery_state"] == experience.ACTIVE
    assert view["experience"]["id"] == jobs[0]
    assert bridge.goal_view("demo", g["id"])["state"] == experience.ACTIVE
    assert bridge._chat_writer("demo")["work_id"] == g["id"]
    row = bridge.store.one("SELECT * FROM experience_runs WHERE id=?", (jobs[0],))
    session = experience_session.Session(bridge, row)
    assert session.goal_command == cmd
    experience.finish_run(bridge, jobs[0], "done", {"issues": [{"type": "死路"}]})
    assert not bridge._chat_writer("demo")
    assert bridge.goal_view("demo", g["id"])["state"] == experience.DELIVERED
    assert not bridge._set_goal_status(run["id"], "PASSED")
    assert len(jobs) == 1


def test_readonly_evidence_and_retention(bridge, monkeypatch):
    root = Path(bridge.project("demo")["root"])
    assert bridge.get_project_access("demo")["mode"] != "read-write"
    monkeypatch.setattr(experience_store, "KEEP", 2)
    png = b"\x89PNG\r\n\x1a\nimage"
    paths = []
    for i in range(4):
        run = f"{i:032x}"
        paths.append(Path(experience_store.save(bridge.home, "demo", run, 1, png)["path"]))
        if i:
            experience_store.finish(bridge.home, "demo", run)
    assert paths[0].exists() and sum(path.exists() for path in paths) == 3
    assert not list(root.rglob("*.png"))
    assert all(not path.is_relative_to(root) for path in paths)


def browser(bridge, monkeypatch):
    chrome = find_chrome()
    if not chrome:
        pytest.skip("Chrome or Edge required")
    original = walk.launch_browser
    monkeypatch.setattr(walk, "find_chrome", lambda: chrome)
    monkeypatch.setattr(walk, "launch_browser", lambda engine, exe: original(engine, exe, real_environment()))
    monkeypatch.setattr(bridge, "_tool_installed", lambda name: name == "claude")


@pytest.mark.integration
def test_blind_run_repairs_once_then_reuses_without_ai(bridge, human, monkeypatch):
    browser(bridge, monkeypatch)
    root = Path(bridge.project("demo")["root"])
    page = root / "index.html"
    page.write_text('<button style="padding:18px" onclick="this.textContent=\'失敗\'">報名</button><!--SOURCE-->', encoding="utf8")
    calls = []

    def reply(provider, model, prompt, images, timeout, cancelled):
        calls.append(provider)
        assert provider == "claude" and not cancelled()
        assert model == ("haiku" if len(calls) == 3 else "claude-haiku-5-5")
        if len(calls) == 3:
            assert "SOURCE" in prompt
            result = {"edits": [{"path":"index.html", "old":"失敗", "new":"成功"}]}
        else:
            assert "SOURCE" not in prompt and str(root) not in prompt and images and REQ in prompt
            if len(calls) == 1:
                result = {"cases":[{"flow":"送出報名", "actions":[["click", "報名"]]}]}
            elif len(calls) == 2:
                result = {"flows":[{"shot":"03.png","status":"沒完成","evidence":"失敗"},
                                   {"shot":"04.png","status":"完成","evidence":"手機可用"}],
                          "issues":[{"type":"死路","steps":"按報名","observed":"失敗","expected":"成功","shot":"03.png"}]}
            else:
                assert len(images) == 1 and "成功" in prompt
                result = {"flows":[{"shot":"05.png","status":"完成","evidence":"成功"}]}
        return json.dumps(result), {"canonical":{"fields":{"input_uncached":10, "output_visible":5}}}

    monkeypatch.setattr(experience_ai, "ask", reply)
    jobs = accepted(bridge, monkeypatch)
    report = work(bridge, jobs[0])
    assert report["status"] == "done" and report["repaired"] and not report["issues"]
    assert len(calls) == 4 and len(bridge.experience_usage("demo", TASK)) == 4
    assert report["check"]["tokens"] == 45 and report["repair"]["tokens"] == 15
    assert [s["width"] for s in report["shots"] if s["stage"] == "recheck"] == [1280]
    assert not list(root.rglob("*.png"))
    reused = work(bridge, bridge.start_experience("demo", "task", TASK))
    assert reused["status"] == "reused" and len(calls) == 4
    url = "/api/projects/demo/experience/" + reused["id"] + "/images/01.png"
    with TestClient(create_app(bridge.home, "session")) as client:
        assert client.get(url).status_code == 401
        client.headers["x-ccc-ui-token"] = "session"
        assert client.get(url).json()["image"].startswith("iVBOR")
        assert not list(root.rglob("*.png"))
        assert client.post(url, json={}).is_success
        assert len(list(root.rglob("*.png"))) == 1
        assert client.post("/api/projects/demo/experience/task/TASK-0001/retry", json={}).is_success
        assert len(jobs) == 3
    with pytest.raises(BridgeError):
        bridge.experience_picture("demo", reused["id"], "../01.png")
    before = experience_session.assets(root)
    page.write_text("Changed", encoding="utf8")
    assert before != experience_session.assets(root)


def test_only_trusted_loopback_preview_and_no_arbitrary_entry():
    assert experience_session.entry({}, {"passed":True,"executed_by_host":True,
                                         "stdout":"Preview: http://127.0.0.1:8123/"}) == "http://127.0.0.1:8123/"
    with pytest.raises(experience_session.Unfinished):
        experience_session.entry({}, {"passed":True,"executed_by_host":True,
                                      "stdout":"Preview: https://example.org/"})


@pytest.mark.parametrize("failure", ["load", "read", "timeout", "chrome", "install"])
def test_tool_error_never_becomes_a_claim_against_the_page(bridge, human, monkeypatch, failure):
    pytest.importorskip("playwright.sync_api")
    jobs = accepted(bridge, monkeypatch)
    row = bridge.store.one("SELECT * FROM experience_runs WHERE id=?", (jobs[0],))
    session = experience_session.Session(bridge, row)
    session.entry = "index.html"
    session.tour = walk.Walk(None, bridge, "demo")
    monkeypatch.setattr(session.tour, "step", lambda *args: {"error": failure})
    with pytest.raises(experience_session.Unfinished, match=failure):
        session.act(["open", "page"], "開始")
    experience.interrupted(bridge, jobs[0], failure)
    report = bridge.experience("demo", "task", TASK)
    assert report["status"] == "incomplete" and report["steps"][0]["error"] == failure
    assert not report["issues"] and not report.get("attempted")
    assert bridge.get_task_status("demo", TASK)["state"] == "COMPLETED"


@pytest.mark.integration
def test_repair_restores_previous_version_if_discovered_test_fails(bridge, human, monkeypatch):
    jobs = accepted(bridge, monkeypatch)
    row = bridge.store.one("SELECT * FROM experience_runs WHERE id=?", (jobs[0],))
    session = experience_session.Session(bridge, row)
    session.entry = "index.html"
    page = session.root / session.entry
    page.write_text("before", encoding="utf8")
    monkeypatch.setattr(session, "ask", lambda *_: {"edits":[{"path":"index.html","old":"before","new":"after"}]})
    monkeypatch.setattr(bridge, "_latest_test_result", lambda *a: {"executed_by_host":True, "passed":True,
                                                                  "selection":{"mode":"changed_test_files"}})

    def check(*args, **kwargs):
        assert page.read_text(encoding="utf8") == "after"
        return {"passed":False}

    monkeypatch.setattr("ccc_mcp.adapters.test_runner.execute_test_command", check)
    browser(bridge, monkeypatch)
    issue = {"type":"死路","observed":"無法送出","width":375}
    monkeypatch.setattr(session, "inspect", lambda: session.report["issues"].append(issue))
    session.execute()
    assert page.read_bytes() == b"before"
    report = bridge.experience("demo", "task", TASK)
    assert report["status"] == "done" and report["repair_reason"] == "regression"
    assert report["issues"] == [issue] and report["attempted"] and not report.get("repaired")
    assert bridge.get_task_status("demo", TASK)["state"] == experience.DELIVERED


def test_isolated_providers_have_no_project_or_tool_access(tmp_path):
    cmd, _ = experience_ai._claude("claude", "haiku", "test", [])
    assert cmd[cmd.index("--tools")+1] == ""
    assert {"--strict-mcp-config", "--safe-mode", "--no-session-persistence"} <= set(cmd)
    cmd, _ = experience_ai._codex("codex", None, "test", [], tmp_path)
    assert {"--ephemeral", "--ignore-user-config", "--ignore-rules"} <= set(cmd)
    assert {"shell_tool","unified_exec","view_image","hooks","plugins","apps","memories"} <= {
        cmd[i + 1] for i, flag in enumerate(cmd) if flag == "--disable"}


@pytest.mark.parametrize("concurrent_edit", [False, True])
def test_interruption_recovers_only_our_unverified_change(bridge, human, monkeypatch, concurrent_edit):
    from ccc_mcp.infra.security import digest

    jobs = accepted(bridge, monkeypatch)
    root = Path(bridge.project("demo")["root"])
    page = root / "index.html"
    page.write_bytes(b"original")
    change = {"path":"index.html","before":digest(b"original"),"after":digest(b"candidate")}
    experience.finish_run(bridge, jobs[0], "running", {"pending":[change], "issues":[]})
    bridge.write_authorized_project_file("demo", change["path"], "candidate", change["before"])
    if concurrent_edit:
        page.write_bytes(b"new work")
    experience.interrupted(bridge, jobs[0], "timeout")
    assert page.read_bytes() == (b"new work" if concurrent_edit else b"original")
    assert bridge.experience("demo", "task", TASK)["reason"] == ("restore" if concurrent_edit else "timeout")


@pytest.mark.integration
@pytest.mark.parametrize("delay", [0, 1500, None], ids=["instant", "delayed", "never"])
def test_submit_waits_for_the_result_and_readonly_keeps_the_verdict(bridge, human, monkeypatch, delay):
    browser(bridge, monkeypatch)
    root = Path(bridge.project("demo")["root"])
    complete = 'msg.textContent="報名成功"'
    script = complete if delay == 0 else "" if delay is None else f"setTimeout(()=>{{{complete}}},{delay})"
    (root / "index.html").write_text(f'''<!doctype html><button style="padding:16px">送出</button>
        <p role="status" id="msg"></p><script>document.querySelector('button').onclick=()=>{{
          msg.textContent="送出中…";{script}
        }}</script>''', encoding="utf8")
    jobs = accepted(bridge, monkeypatch)
    bridge.revoke_project_local("demo")
    calls = []

    def reply(provider, model, prompt, images, *args):
        calls.append(provider)
        if len(calls) == 1:
            return json.dumps({"cases":[{"flow":"報名","actions":[["click","送出"]]}]}), {}
        assert len(calls) == 2 and len(images) == 2
        evidence = json.loads(prompt[prompt.rindex('{"需求":'):])["證據"]
        flows = []
        for name, obs in evidence.items():
            done = "報名成功" in obs["screen"]
            assert done == (delay is not None)
            assert obs.get("wait") == (8 if delay is None else None)
            flows.append(dict(shot=name, status="完成" if done else "沒完成", evidence="報名成功" if done else "送出中…"))
        issues = [] if delay is not None else [
            dict(type="死路", shot=flows[0]["shot"], steps="按下送出", observed="送出中", expected="看到報名成功")]
        return json.dumps({"flows":flows,"issues":issues}), {}

    monkeypatch.setattr(experience_ai, "ask", reply)
    report = work(bridge, jobs[0])
    assert report["status"] == "done" and len(calls) == 2
    if delay is None:
        assert report["repair_reason"] == "readonly"
        issue, = report["issues"]
        assert issue["type"] == "死路" and "等了 8 秒仍沒有結果" in issue["observed"]
        assert issue["steps"] == "按下送出" and issue["expected"] == "看到報名成功"
        assert {(i["width"], i["shot"]) for i in [issue, *issue["also"]]} == {
            (1280, "03.png"), (375, "04.png")}
        assert len(report["flows"]) == 2 and all(f["status"] == "沒完成" for f in report["flows"])
        assert bridge.get_task_status("demo", TASK)["state"] == experience.DELIVERED
    else:
        assert not report["issues"]
        assert all(f["status"] == "完成" for f in report["flows"])


def test_page_activity_counts_network_and_visible_quiet_together(monkeypatch):
    from ccc_mcp.interfaces import page_activity

    class Clock:
        now = 0.0

        def monotonic(self):
            return self.now

    class Page:
        def on(self, kind, callback):
            pass

        def evaluate(self, expr):
            return ["收到" if clock.now >= 0.5 else "開始", False, ""]

        def wait_for_timeout(self, ms):
            clock.now += ms / 1000
            if request in monitor.pending and clock.now >= 1.5:
                monitor.end(request)

    clock = Clock()
    monkeypatch.setattr(page_activity, "time", clock)
    request = type("Request", (), {"resource_type":"fetch"})()
    monitor = page_activity.PageActivity(Page())
    monitor.begin(request)
    assert monitor.settle(0) == 0
    assert 2.3 <= clock.now <= 2.5
    start = clock.now
    assert monitor.settle(start) == 0
    assert clock.now - start <= 0.91


def test_same_issue_retains_all_paths_without_counting_duplicates(bridge, human, monkeypatch):
    jobs = accepted(bridge, monkeypatch)
    session = experience_session.Session(bridge, bridge.store.one("SELECT * FROM experience_runs WHERE id=?", (jobs[0],)))
    for n, width in enumerate([1280, 1280, 375]):
        name = f"{n:02d}.png"
        session.report["shots"].append(dict(name=name, flow=str(n), stage="check", width=width))
        for _ in range(2):
            session.add_issue(dict(shot=name, type="死路", observed="未完成", steps="按送出", expected="收到結果"))
    assert len(session.report["issues"]) == 1
    assert session.report["issues"][0]["also"] == [
        {"shot":"01.png", "flow":"1", "width":1280}, {"shot":"02.png", "flow":"2", "width":375}
    ]


def test_timeout_preserves_flushed_steps_and_screenshots(bridge, human, monkeypatch):
    run = accepted(bridge, monkeypatch)[0]
    png = b"\x89PNG\r\n\x1a\npartial"
    shot = experience_store.save(bridge.home, "demo", run, 1, png)
    steps = [{"action":["open","page"]},{"action":["shot"],"shot":"01.png"}]
    experience.finish_run(bridge, run, "running", {"steps":steps, "shots":[{"name":"01.png","sha256":shot["sha256"]}],
                                                    "issues":[]})
    experience.interrupted(bridge, run, "timeout")
    report = bridge.experience("demo", "task", TASK)
    assert report["status"] == "incomplete" and report["reason"] == "timeout"
    assert not report["issues"] and report["steps"] == steps
    assert bridge.experience_picture("demo", run, "01.png") == png


@pytest.mark.parametrize("edit", [None, {"path": [], "old": 8}, {"path":"index.html", "old":"missing", "new":"new"}])
def test_invalid_replacement_cannot_erase_a_finding_or_edit_the_page(bridge, human, monkeypatch, edit):
    run = accepted(bridge, monkeypatch)[0]
    session = experience_session.Session(bridge, bridge.store.one("SELECT * FROM experience_runs WHERE id=?", (run,)))
    session.entry = "index.html"
    page = session.root / session.entry
    page.write_bytes(b"original")
    session.report["issues"] = [{"type":"死路","observed":"無法送出"}]
    monkeypatch.setattr(session, "ask", lambda *_: {"edits":[edit]})
    assert not session.try_repair(experience_session.assets(session.root))
    assert session.report["repair_reason"] == "patch"
    assert session.report["issues"][0]["observed"] == "無法送出"
    assert page.read_bytes() == b"original"


@pytest.mark.parametrize("reason", ["source", "patch", "builder", "readonly", "regression", "answer", "model"])
def test_no_safe_repair_does_not_invalidate_observations(bridge, human, monkeypatch, reason):
    run = accepted(bridge, monkeypatch)[0]
    session = experience_session.Session(bridge, bridge.store.one("SELECT * FROM experience_runs WHERE id=?", (run,)))
    session.report["issues"] = [{"type":"死路","observed":"不能送出"}]

    def unavailable(files):
        raise experience_session.Unfinished(reason)

    monkeypatch.setattr(session, "repair", unavailable)
    assert not session.try_repair({})
    assert session.report["repair_reason"] == reason and session.report["issues"][0]["type"] == "死路"


@pytest.mark.parametrize("mode", ["permanent", "archive"])
def test_machine_local_evidence_does_not_travel_or_survive_history_reset(bridge, human, monkeypatch, mode):
    from ccc_mcp.core.project_storage import clean, inventory

    run = accepted(bridge, monkeypatch)[0]
    with pytest.raises(BridgeError, match="Wait"):
        bridge.export_project_bundle("demo")
    png = b"\x89PNG\r\n\x1a\nlocal"
    photo = Path(experience_store.save(bridge.home, "demo", run, 1, png)["path"])
    bridge.store.execute("INSERT INTO experience_calls VALUES(?,?,?,?,?,?)",
                         ("call", run, "check", "claude", "{}", 1))
    experience.finish_run(bridge, run, "done", {"steps":["private-form-entry"], "shots":[], "issues":[]})
    bundle = bridge.export_project_bundle("demo")
    assert "private-form-entry" not in bundle
    assert json.loads(bundle)["payload"]["omitted"]["experience_runs"] == 1
    if mode == "archive":
        archive = bridge.clear_project_history_local("demo")["archive"]
        assert (Path(archive) / "experience" / run / "01.png").read_bytes() == png
    else:
        clean(bridge, "demo", {"mode":mode, "ids":[TASK], "revision":inventory(bridge, "demo")["revision"],
                               "confirm":"permanent demo"})
    assert not photo.exists()
    assert bridge.experience("demo", "task", TASK) is None
    assert not bridge.store.one("SELECT 1 FROM experience_calls WHERE run_id=?", (run,))


@pytest.mark.integration
def test_experience_cards_group_visual_issues_and_hide_measurements():
    from playwright.sync_api import sync_playwright

    chrome = find_chrome()
    if not chrome:
        pytest.skip("Chrome or Edge required")
    assets = Path(walk.__file__).parent / "webui_static"
    with sync_playwright() as pw:
        instance = walk.launch_browser(pw, chrome, real_environment())
        page = instance.new_page(viewport={"width":375, "height":900})
        page.add_style_tag(path=str(assets / "app.css"))
        for name in ("i18n.js", "experience.js"):
            page.add_script_tag(path=str(assets / name))
        page.evaluate("""() => {
            window.cccI18n.setLocale("zh-TW");
            const shot = {name:"02.png", width:375, flow:"打開頁面", stage:"check"};
            const issues = ["89px", "67px"].map((value, n) => ({
                shot:shot.name, width:375, steps:shot.flow, type:"外觀瑕疵",
                observed:"姓名 Email 場次 週六上午 週日下午 週末手作工作坊 需要截斷" + n,
                measure:{type:"overflow", value, limit:"0px", text:"受影響的表單欄位名稱真的非常的長" + n}
            }));
            document.body.innerHTML = window.cccExperience.html("demo", {
              issues, shots:[shot], steps:[{action:["open","page"],width:375}], status:"done",
              check:{model:"claude-haiku-5-5", tokens:15, seconds:1},
              repair:{model:"claude-opus-5-5", tokens:20, seconds:1}
            }, String);
        }""")
        card = page.locator("article")
        assert card.count() == 1
        text = page.locator("body").inner_text()
        assert "手機畫面" in text and "超出螢幕" in text and "操作紀錄（1 步）" in text
        assert "Claude Haiku" in text and "Claude Opus" in text
        assert not any(t in text for t in ("89px", "67px", ".png", "需要截斷", "claude-haiku-5-5"))
        assert "一打開頁面就看得到" in card.inner_text()
        toggle = card.locator("summary")
        assert toggle.evaluate("e => getComputedStyle(e).listStyleType") == "disclosure-closed"
        toggle.click()
        assert toggle.evaluate("e => getComputedStyle(e).listStyleType") == "disclosure-open"
        assert "89px" in card.inner_text() and "67px" in card.inner_text()
        page.evaluate("""() => {
          const issue = {type:"外觀瑕疵", width:375,
            measure:{type:"contrast", text:"完成", value:"1.4:1", limit:"4.5:1"}};
          document.body.insertAdjacentHTML("beforeend", window.cccExperience.correctionCard("demo",
            {issue, run:"check", shots:[]}, String));
        }""")
        correction = page.locator("article.xp")
        marker = correction.locator("summary")
        assert marker.evaluate("e => getComputedStyle(e).listStyleType") == "disclosure-closed"
        marker.click()
        assert marker.evaluate("e => getComputedStyle(e).listStyleType") == "disclosure-open"
        assert "1.4:1" in correction.inner_text()
        correction.evaluate("e => e.remove()")
        page.locator(".xp-shots summary").click()
        assert "手機畫面 · 第一次檢查 · 打開頁面" in page.locator(".xp-shots").inner_text()
        page.evaluate("""() => {
            const issue = {type:"外觀瑕疵", width:375, shot:"01.png", flow:"新手要能完成：填姓名",
              measure:{type:"contrast",text:"完成",value:"1.4:1",limit:"4.5:1"}};
            const render = () => document.body.innerHTML = window.cccExperience.html("demo", {
              issues:[issue], shots:[], steps:[], status:"done"
            }, String);
            render();
            window.showMultiple = () => {
              issue.also = [{shot:"02.png",flow:"新手要能完成：送出"},
                            {shot:"03.png",flow:"新手要能完成：選場次"}];
              render();
            };
        }""")
        assert "怎麼看到這個問題：填姓名" in card.inner_text() and "新手要能完成" not in card.inner_text()
        page.evaluate("showMultiple()")
        assert "在這 3 種操作下都看得到：" in card.inner_text()
        assert card.locator("li").all_inner_texts() == ["填姓名", "送出", "選場次"]
        for locale in ["en", "zh-TW"]:
            page.evaluate("""lang => {
                window.cccI18n.setLocale(lang);
                document.body.innerHTML = window.cccExperience.direction(
                  ["「上班族」 「安靜」 · 留白", "「上班族」 「安靜」 · 降低彩度"], String) +
                  window.cccExperience.html("demo", {documents:["deck.pptx"], web:false, reason:"load",
                    issues:[], shots:[], steps:[], status:"incomplete"}, String);
            }""", locale)
            assert page.locator("li").all_inner_texts() == ["留白", "降低彩度"]
            body = page.locator("body").inner_text()
            assert body.count("上班族") == 1 and "本機預覽" not in body and "local preview" not in body
        instance.close()


@pytest.mark.integration
def test_experience_clock_stops_on_live_result():
    from playwright.sync_api import sync_playwright

    chrome = find_chrome()
    if not chrome:
        pytest.skip("Chrome or Edge required")
    assets = Path(walk.__file__).parent / "webui_static"
    with sync_playwright() as pw:
        instance = walk.launch_browser(pw, chrome, real_environment())
        page = instance.new_page()
        page.clock.install()
        for name in ("i18n.js", "morph.js", "experience.js"):
            page.add_script_tag(path=str(assets / name))
        page.evaluate("""() => {
            cccI18n.setLocale("zh-TW");
            const start = window.setInterval, stop = window.clearInterval;
            window.intervals = new Set();
            window.setInterval = (...args) => {
                const id = start(...args);
                intervals.add(id);
                return id;
            };
            window.clearInterval = id => { intervals.delete(id); stop(id); };
            window.render = changes => {
                const html = cccExperience.html("demo", {...window.run, ...changes}, String);
                cccMorph.morph(document.body, html);
            };
        }""")
        for documents in (["events.xlsx"], None):
            for reason in ("", "stopped", "office_busy" if documents else "load"):
                page.evaluate("""documents => {
                    window.run = {id:"same-run", status:"running", stage:"local", documents,
                                  started:Date.now()/1000, issues:[], shots:[], steps:[]};
                    render({});
                }""", documents)
                clock = page.locator("[data-xp-clock]")
                initial = clock.inner_text()
                page.clock.run_for(1200)
                assert clock.inner_text() != initial
                assert page.evaluate("intervals.size") == 1
                page.evaluate("""reason => render({
                    status:reason ? "incomplete" : "done", reason,
                    issues:reason || !run.documents ? [] : [{
                        document:"events.xlsx", type:"看不懂", severity:"must", position:"C9",
                        observed:"合計漏算", expected:"補上漏算的金額"
                    }]
                })""", reason)
                result = page.locator("body").inner_text()
                assert "已過" not in result and clock.count() == 0
                if documents and not reason:
                    assert "文件的自動修正還沒開放" in result
                assert page.evaluate("intervals.size") == 0
                page.clock.run_for(2500)
                assert page.locator("body").inner_text() == result
        instance.close()


def test_goal_retries_document_only_delivery_even_with_mixed_plan(bridge, human, monkeypatch):
    jobs = []
    monkeypatch.setattr(experience, "spawn", lambda home, run: jobs.append(run))
    cmd = [sys.executable, "-m", "pytest"]
    plan = plan_dict(cmd)
    plan["phases"][0].update(scope="介面與簡報", outputs=["recruit.pptx"])
    goal = make_ready_goal(bridge, cmd, plan=plan)["id"]
    run = bridge.start_goal_run("demo", goal, adapter="fake", spawn=False)
    monkeypatch.setattr(experience.visual_delivery, "delivery_outputs", lambda *a: ["recruit.pptx"])
    assert bridge._set_goal_status(run["id"], "PASSED")
    assert bridge.experience("demo", "goal", goal)["web"] is False
    experience.finish_run(bridge, jobs[0], "incomplete", {"web": True, "reason": "load", "documents": ["recruit.pptx"]})
    bridge.start_experience("demo", "goal", goal, force=True)
    assert len(jobs) == 2
    assert bridge.experience("demo", "goal", goal)["stage"] == "rendering"


@pytest.mark.integration
def test_invented_form_exercise_is_not_a_dead_end_or_repair(bridge, human, monkeypatch):
    browser(bridge, monkeypatch)
    root = Path(bridge.project("demo")["root"])
    (root / "index.html").write_text("<h1>手沖咖啡</h1>", encoding="utf8")
    answers = iter([
        {"cases":[{"flow":"看咖啡種類","actions":[]}, {"flow":"不填資料直接送出","actions":[["click","送出"]]}]},
        {"flows":[{"shot":name,"status":"沒完成","evidence":"畫面上沒有需要填寫的表單"} for name in ["03.png","04.png"]],
         "issues":[{"shot":"03.png","type":"死路","observed":"無法測試不填資料直接送出","expected":"送出","steps":"填寫表單"}]}
    ])
    monkeypatch.setattr(experience_ai, "ask", lambda *a: (json.dumps(next(answers)), {}))
    report = work(bridge, accepted(bridge, monkeypatch, "製作咖啡網頁，介紹手沖咖啡")[0])
    assert report["status"] == "done" and not report["issues"] and "repair" not in report
    assert [f["status"] for f in report["flows"]] == ["不適用"] * 4


def test_correction_timeout_preserves_receipts_and_leaves_time(bridge, human, monkeypatch):
    from ccc_mcp.infra.errors import AgentTimeout
    from ccc_mcp.infra.telemetry import LIVE_OUTPUT

    run = accepted(bridge, monkeypatch)[0]
    session = experience_session.Session(bridge, bridge.store.one("SELECT * FROM experience_runs WHERE id=?", (run,)))
    session.stage = "repair"
    monkeypatch.setattr(session, "elapsed", lambda: 480)

    def stalled(provider, model, prompt, images, timeout, cancelled):
        assert timeout == 30
        LIVE_OUTPUT.get()(0, b'{"type":"assistant","message":{"usage":{"input_tokens":12,"output_tokens":7}}}\n')
        raise AgentTimeout("test")

    monkeypatch.setattr(experience_ai, "ask", stalled)
    with pytest.raises(experience_session.Unfinished, match="repair_timeout"):
        session.ask("private")
    assert session.report["repair"]["tokens"] == 19 and session.report["repair"]["unknown"]
    log = (experience_store.folder(bridge.home, "demo", run) / "repair.jsonl").read_text(encoding="utf8")
    assert "AgentTimeout" in log and "private" not in log
    monkeypatch.setattr(session, "elapsed", lambda: 550)
    with pytest.raises(experience_session.Unfinished, match="repair_timeout"):
        session.ask("no time")
    assert session.report["repair"]["calls"] == 1


def test_supervisor_reconciles_cost_after_force_stop(bridge, human, monkeypatch):
    import time

    run = accepted(bridge, monkeypatch)[0]
    report = {"repair":{"tokens":0, "seconds":0, "calls":1}, "stage":"repair", "issues":[]}
    experience.finish_run(bridge, run, "running", report)
    data = {"started":time.time()-47, "limit":120, "requested":{}, "provider":"claude",
            "usage":{"canonical":{"fields":{"input_uncached":20,"output_visible":3}}}}
    bridge.store.execute("INSERT INTO experience_calls VALUES(?,?,?,?,?,0)",
                         ("receipt", run, "repair", "claude", json.dumps(data)))
    bridge.store.execute("UPDATE experience_runs SET report=json_set(report,'$.stage','repair') WHERE id=?", (run,))
    live = bridge.experience("demo", "task", TASK)["repair"]
    assert live["seconds"] >= 47 and live["tokens"] == 23
    experience.interrupted(bridge, run, "stopped")
    cost = bridge.experience("demo","task",TASK)["repair"]
    assert cost["seconds"] >= 47 and cost["tokens"] == 23 and cost["unknown"]


@pytest.mark.integration
def test_desktop_skips_mobile_only_click_and_empty_followup_uses_current_result(bridge, human, monkeypatch):
    browser(bridge, monkeypatch)
    root = Path(bridge.project("demo")["root"])
    (root / "index.html").write_text("""<style>@media(min-width:600px){.mini-bar{display:none}}</style>
        <button onclick="document.querySelector('p').innerText='總價 100'">加一份</button>
        <button class="mini-bar">查看預購清單</button><p>總價 0</p>""", encoding="utf8")
    events = []
    def answer(_provider, _model, prompt, *_args):
        if '"cases"' in prompt:
            result = {"cases":[
                {"flow":"看總價", "actions":[["click","加一份"],["click","查看預購清單"]]},
                {"flow":"單一操作無效","actions":[[]]},
                {"flow":"看合計", "actions":[["click","加一份"],["click","開啟合計"]]},
                {"flow":"在預購清單保持預設的情況下直接送出","actions":[["click","送出"]]}]}
        elif "畫面操作需要接續" in prompt:
            events.append("follow")
            result = {"actions":[]}
        else:
            assert "總價 100" in prompt
            result = {"issues":[], "flows":[dict(shot=f"0{n}.png",status="完成",evidence="總價 100")
                                          for n in range(3,7)]}
        return json.dumps(result), {}
    monkeypatch.setattr(experience_ai, "ask", answer)
    r = work(bridge, accepted(bridge, monkeypatch,"做預購網頁，加一份後顯示總價")[0])
    assert r["status"] == "done" and not r["issues"] and not r.get("attempted")
    assert [f["status"] for f in r["flows"]].count("完成") == 4
    assert [f["status"] for f in r["flows"]].count("不適用") == 2
    assert [f["status"] for f in r["flows"]].count("沒驗到") == 2
    assert events == ["follow", "follow"]


def test_wrong_section_is_one_requirement_mismatch_with_both_screens(bridge, human, monkeypatch):
    run = accepted(bridge, monkeypatch)[0]
    s = experience_session.Session(bridge, bridge.store.one("SELECT * FROM experience_runs WHERE id=?", (run,)))
    for w in (1280,375):
        s.report["shots"].append(dict(name=str(w), flow="找地址", stage="check", width=w))
        s.add_issue(dict(type="死路", shot=str(w), steps="看頁尾", observed="地址放在 main，沒有放在頁尾", expected="放在頁尾"))
    issue, = s.report["issues"]
    assert issue["type"] == "和需求不符" and issue["also"][0]["width"] == 375
    assert experience.delivery_state("COMPLETED", dict(status="done", issues=[issue])) == experience.DELIVERED


@pytest.mark.integration
def test_repeated_buttons_use_current_viewport_and_misses_are_unverified(bridge, human, monkeypatch):
    browser(bridge, monkeypatch)
    root = Path(bridge.project("demo")["root"])
    # Native button heights vary with platform fonts. Keep both targets large
    # enough for the mobile layout while changing their positions on resize.
    (root / "index.html").write_text("""<style>
        button { min-width: 64px; min-height: 32px }
        @media(max-width:400px) { button { display: block } }
        </style>
        <button>加一份</button><button onclick="document.querySelector('p').innerText='總價 80'">加一份</button>
        <p>總價 0</p>""", encoding="utf8")

    def answer(_provider, _model, prompt, *_args):
        if '"cases"' in prompt:
            return json.dumps({"cases":[
                {"flow":"第二款", "actions":[["click","加一份",2]]},
                {"flow":"沒有點到按鈕", "actions":[["click_at",210,350]]}]}), {}
        assert "總價 80" in prompt and "沒有點到按鈕" not in prompt
        return json.dumps({"issues":[], "flows":[dict(shot=f"0{i}.png", status="完成", evidence="總價 80")
                                                  for i in [3,4]]}), {}

    monkeypatch.setattr(experience_ai, "ask", answer)
    result = work(bridge, accepted(bridge, monkeypatch)[0])
    assert result["status"] == "done" and not result["issues"] and not result.get("attempted")
    assert sorted(f["status"] for f in result["flows"]) == ["完成","完成","沒驗到","沒驗到"]


def test_below_fold_is_not_an_obstruction():
    from ccc_mcp.core.experience_scenarios import below_fold

    issue = dict(type="外觀瑕疵", observed="總額在畫面下緣被切掉，沒辦法讀完")
    assert below_fold(issue, {"可往下捲動": True})
    assert not below_fold(issue, {})
    assert not below_fold({**issue, "observed":"在畫面下緣被固定選單擋住看不到"}, {"可往下捲動": True})


def test_bad_findings_are_private_and_do_not_discard_other_cards(bridge, human, monkeypatch):
    run = accepted(bridge, monkeypatch)[0]
    s = experience_session.Session(bridge, bridge.store.one("SELECT * FROM experience_runs WHERE id=?", (run,)))
    s.report["shots"].append(dict(name="03.png", flow="看地址", stage="check", width=1280))
    good = dict(shot="03.png", type="看不懂", steps="看地址", observed="地址不完整", expected="補上路名")
    s._reply = json.dumps({"issues": [good], "password": "test_secret", "contact": "test@example.org"})
    for change in (dict(shot="x"), dict(type="other"), dict(steps=[]), dict(expected=None), {}):
        s.add_issue({**good, **change})
    assert [i["observed"] for i in s.report["issues"]] == ["地址不完整"]
    log = (experience_store.folder(bridge.home, "demo", run) / "answers.jsonl").read_text("utf-8")
    assert "test_secret" not in log and "test@example.org" not in log
    records = [json.loads(line) for line in log.splitlines()]
    assert [i["field"] for i in records] == ["shot", "type", "steps", "expected"]
    assert all(i["raw"] and i["rejected"] for i in records)
    assert "_reply" not in s.report


def test_interrupted_check_labels_task_and_offers_measured_correction(bridge, human, monkeypatch):
    run = accepted(bridge, monkeypatch)[0]
    data = dict(reason="answer", shots=[], issues=[], design=[dict(
        kind="fonts", advisory=False, flow="打開頁面", width=1280, shot="01.png", measure=dict(value=6, limit=2))])
    experience.finish_run(bridge, run, "incomplete", data)
    assert bridge.work_overview("demo")["singles"][0]["check_incomplete"]
    assert len(bridge.deferred_issues("demo")) == 1
    goal = bridge.experience_action("demo", run, "solve")["goal_id"]
    assert goal and bridge.deferred_issues("demo")[0]["solver"] == goal


def test_real_goal_schedules_once_before_final_checks_and_binds_page_hash(bridge, human, monkeypatch):
    jobs = []
    monkeypatch.setattr(experience, "spawn", lambda home, run: jobs.append(run))
    cmd = [sys.executable, "-m", "pytest"]
    plan = plan_dict(cmd)
    plan["phases"][0].update(scope="製作簡報", outputs=["recruit.pptx", "報名頁"])
    goal = make_ready_goal(bridge, cmd, plan=plan)["id"]
    run = bridge.start_goal_run("demo", goal, adapter="fake", spawn=False)
    row = dict(bridge._goal_run(run["id"]), adapter="real")
    monkeypatch.setattr(experience.visual_delivery, "delivery_outputs", lambda *a: ["recruit.pptx"])
    monkeypatch.setattr(bridge, "_ledger", lambda _: [{}])
    assert bridge.check_goal_outputs(row, [{}])
    assert bridge.check_goal_outputs(row, [{}])
    assert len(jobs) == 1
    root = Path(bridge.goal_root("demo", goal))
    file = root / "recruit.pptx"
    file.write_bytes(b"v1")
    from ccc_mcp.core.reader import hashes
    name = file.name
    photo = experience_store.save(bridge.home, "demo", jobs[0], 1, b"\x89PNG\r\n\x1a\npage")
    report = dict(ledger_count=1, reading=[dict(name=name, complete=True, seen=["1"], hash=hashes(root,[name])[name])],
                  shots=[dict(document=name,name="01.png",sha256=photo["sha256"])])
    experience.finish_run(bridge, jobs[0], "done", report)
    assert not bridge.check_goal_outputs(row, [{}])
    for expected in (1, 0):
        checks = [dict(kind="slides", evidence=[])]
        experience.add_preview_evidence(bridge, row, checks, root)
        assert len(checks[0]["evidence"]) == expected
        file.write_bytes(b"changed")
    bridge._set_goal_status(run["id"], "PASSED")
    assert len(jobs) == 1


@pytest.mark.integration
def test_web_observer_receives_one_output_contract(bridge, human, monkeypatch):
    guide = experience_session.guide()
    assert "JSON Lines" not in guide and '"screenshot":' not in guide
    assert "和需求不符" in guide and "1280" in guide and "375" in guide
    browser(bridge, monkeypatch)
    (Path(bridge.project("demo")["root"]) / "index.html").write_text("<p>Store</p>", encoding="utf8")
    run = accepted(bridge, monkeypatch, "做一個網站，在頁尾放地址")[0]
    bridge.revoke_project_local("demo")
    issues = [dict(shot="98.png"), dict(type="unknown", shot="03.png", steps="s", observed="o", expected="e"),
              dict(type="看不懂", shot="03.png", steps=[], observed="o", expected="e"),
              dict(type="外觀瑕疵", shot="04.png", observed=[], expected="e", steps="s")]
    for shot, phrase in [("03.png", "主內容出現「地址資料」，頁尾只有版權"), ("04.png", "「地址資料」在 main，未放到頁尾")]:
        issues.append(dict(screenshot=shot, steps=["看頁尾"], type="和需求不符", observed=phrase, expected="改放頁尾"))
    answers = iter([dict(cases=[dict(flow="找地址", actions=[])]),
                    dict(issues=issues, flows=[dict(shot=f"0{n}.png",status="沒完成",evidence="沒有地址") for n in [3,4]])])
    monkeypatch.setattr(experience_ai, "ask", lambda *args: (json.dumps(next(answers)), {}))
    report = work(bridge, run)
    assert report["status"] == "done" and len(report["issues"]) == 1
    card = report["issues"][0]
    assert card["type"] == "和需求不符" and card["also"][0]["width"] == 375


@pytest.mark.integration
def test_skip_link_is_keyboard_only_but_missed_touch_flow_is_named():
    from playwright.sync_api import sync_playwright

    from ccc_mcp.core.experience_scenarios import keyboard_only, pointer_action

    chrome = find_chrome()
    if not chrome:
        pytest.skip("Chrome or Edge required")
    assets = Path(walk.__file__).parent / "webui_static"
    with sync_playwright() as pw:
        instance = walk.launch_browser(pw, chrome, real_environment())
        page = instance.new_page(viewport={"width":375, "height":900})
        page.set_content('<a href="#order" style="position:absolute;top:-100px">跳到預購清單</a>'
                         '<a href="#order">看清單</a><button aria-label="加入咖啡豆">加入預購</button>')
        assert keyboard_only({"flow":"前往清單", "actions":[["click","跳到預購清單"]]}, page)
        assert not keyboard_only({"flow":"前往清單", "actions":[["click","看清單"]]}, page)
        assert pointer_action(page, ["click","加入預購",1])[0] == "click_at"
        for name in ("i18n.js", "experience.js"):
            page.add_script_tag(path=str(assets / name))
        step = page.evaluate("""() => {
            window.cccI18n.setLocale("zh-TW");
            const flows = ["用鍵盤跳到清單","確認總價"].map(flow=>({width:375,status:"沒驗到",flow}));
            return window.cccExperience.step({status:"done",issues:[],flows}, s=>s);
        }""")
        assert "手機畫面沒驗到：確認總價" in step and "鍵盤" not in step
        instance.close()


def test_immediate_replay_probe_is_scoped_to_an_explicit_game_action():
    from ccc_mcp.core.experience_scenarios import replay_actions

    steps = [["click", "開始"], ["click", "投籃"], ["click", "重玩"]]
    request = "做一個投籃遊戲，重玩後立即開始"
    assert replay_actions(request, steps) == steps + [["click", "投籃"]]
    assert replay_actions(request, replay_actions(request, steps)) == steps + [["click", "投籃"]]
    for other in ("做投籃遊戲，重玩後回到選單", "按重玩後立即開始投籃", "遊戲重玩後直接開始"):
        assert replay_actions(other, steps) == steps
    assert replay_actions(request, [*steps, ["click", "開始"]])[-1] == ["click", "開始"]


@pytest.mark.integration
@pytest.mark.parametrize("enabled", [True, False])
def test_immediate_replay_checks_playability_after_reset(bridge, human, monkeypatch, enabled):
    browser(bridge, monkeypatch)
    root = Path(bridge.project("demo")["root"])
    (root / "index.html").write_text(f"""
        <button onclick="play.disabled=false">開始</button>
        <button id="play" disabled onclick="statusText.textContent='已投籃'">投籃</button>
        <button onclick="statusText.textContent='零分';play.disabled={json.dumps(not enabled)}">重玩</button>
        <p id="statusText">零分</p>""", encoding="utf8")
    run = accepted(bridge, monkeypatch, "做網頁投籃遊戲，重玩後直接開始")[0]
    bridge.revoke_project_local("demo")
    seen = []

    def answer(_provider, _model, prompt, *_args):
        if '"cases"' in prompt:
            return json.dumps({"cases": [{"flow": "重玩", "actions": [
                ["click", "開始"], ["click", "投籃"], ["click", "重玩"], ["read"]]}]}), {}
        evidence = json.loads(prompt[prompt.rindex('{"需求":'):])["證據"]
        flows = []
        for name, item in evidence.items():
            assert ("已投籃" in item["screen"]) == enabled
            assert ("重玩後再試一次但無法執行的動作" in item) != enabled
            seen.append(item["width"])
            flows.append({"shot": name, "status": "完成" if enabled else "沒完成",
                          "evidence": "已投籃" if enabled else "投籃按鈕停用"})
        return json.dumps({"flows": flows, "issues": []}), {}

    monkeypatch.setattr(experience_ai, "ask", answer)
    result = work(bridge, run)
    assert result["status"] == "done" and sorted(seen) == [375, 1280]
    assert bool([i for i in result["issues"] if i["type"] == "死路"]) != enabled


@pytest.mark.integration
def test_three_game_scenarios_keep_mobile_replay_within_action_limit(bridge, human, monkeypatch):
    browser(bridge, monkeypatch)
    root = Path(bridge.project("demo")["root"])
    (root / "index.html").write_text("""
        <button onclick="reset()">開始</button><button onclick="play()">投籃</button>
        <button onclick="reset()">重玩</button><p id="score">等待</p>
        <script>let n = 0;
        function reset(){n=0;score.textContent='開始投籃'}
        function play(){score.textContent='出手次數'+(++n)}
        onkeydown = e => {if(e.code==='Space'){e.preventDefault();play()}}</script>""", encoding="utf8")
    run = accepted(bridge, monkeypatch, "做網頁投籃遊戲，重玩後直接開始")[0]
    bridge.revoke_project_local("demo")
    start = [["click", "開始"]]
    play = [["click", "投籃"]]
    seen = {}

    def answer(_provider, _model, prompt, *_args):
        if '"cases"' in prompt:
            return json.dumps({"cases": [
                {"flow": "投三次", "actions": start + play * 3 + [["read"]]},
                {"flow": "用空白鍵出手", "actions": start + [["press", "Space"]] * 3 + [["read"]]},
                {"flow": "重玩", "actions": start + play * 3 + [["click", "重玩"]] + play}]}), {}
        evidence = json.loads(prompt[prompt.rindex('{"需求":'):])["證據"]
        for entry in evidence.values():
            seen[entry["width"], entry["flow"]] = entry["screen"]
        return json.dumps({"flows": [{"shot": name, "status": "完成", "evidence": "已看到次數"}
                                     for name in evidence], "issues": []}), {}

    monkeypatch.setattr(experience_ai, "ask", answer)
    result = work(bridge, run)
    assert result["status"] == "done"
    for width in (1280, 375):
        assert "出手次數1" in seen[width, "重玩"]
        assert "出手次數3" in seen[width, "投三次"]
    assert "出手次數3" in seen[1280, "用空白鍵出手"]
    assert (375, "用空白鍵出手") not in seen
    assert not any(step["action"] == ["read"] for step in result["steps"])


def test_selection_before_cancel_is_evidence_and_capture_gap_never_requests_repair(bridge, human, monkeypatch):
    browser(bridge, monkeypatch)
    root = Path(bridge.project("demo")["root"])
    (root / "index.html").write_text("""
        <button onclick="document.querySelector('section').hidden=false">選擇</button>
        <section hidden>暗房放相 1/23 NT$1680
        <button onclick="this.parentElement.hidden=true">取消選擇</button></section>""", encoding="utf8")
    gap = "截圖只拍到取消之後回到的列表畫面，無法確認選好的場次名稱、日期與金額有顯示。"

    def answer(_provider, _model, prompt, *_args):
        if '"cases"' in prompt:
            return json.dumps({"cases": [{"flow": "選好再取消", "actions": [
                ["click", "選擇"], ["click", "取消選擇"]]}]}), {}
        data = json.loads(prompt[prompt.rindex('{"需求":'):])["證據"]
        assert len(data) == 2
        for obs in data.values():
            assert "暗房放相" in obs["取消前新增內容"] and "暗房放相" not in obs["screen"]
        return json.dumps({
            "issues": [dict(type="卡住", shot=s, steps="選好再取消", observed=gap, expected="列出金額") for s in data],
            "flows": [dict(shot=s, status="沒完成", evidence=gap) for s in data]}), {}

    monkeypatch.setattr(experience_ai, "ask", answer)
    result = work(bridge, accepted(bridge, monkeypatch)[0])
    assert result["status"] == "done" and not result["issues"] and not result.get("attempted")
    assert sorted(f["status"] for f in result["flows"]) == ["沒驗到", "沒驗到"]


def test_nested_web_plan_recovers_only_complete_cases_and_never_repairs_edits():
    import json

    import pytest

    from ccc_mcp.core.experience_session import Unfinished, _unpack_cases, parse_answer

    a = {"flow": "混合試算", "actions": [["click", "彩色"]]}
    b = {"flow": "調整選項", "actions": [["click", "精細"]]}
    c = {"flow": "清空", "actions": [["click", "重設"]]}
    nested = {"cases": [a, {"cases": [b, c]}]}
    raw = json.dumps(nested)[:-2]
    assert _unpack_cases(nested) == parse_answer(raw, planning=True) == {"cases": [a, b, c]}
    with pytest.raises(Unfinished):
        parse_answer(raw)
    for invalid in [raw[:-4], json.dumps({"edits": [nested]})[:-2], json.dumps({"cases": [a]})[:-2]]:
        with pytest.raises(Unfinished):
            parse_answer(invalid, planning=True)
