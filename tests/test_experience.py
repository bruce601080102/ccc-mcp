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
        assert provider == "claude" and model == "haiku" and not cancelled()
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
        assert {i["width"] for i in report["issues"]} == {375, 1280}
        assert all(i["type"] == "死路" and "等了 8 秒仍沒有結果" in i["observed"] for i in report["issues"])
        desktop = next(i for i in report["issues"] if i["width"] == 1280)
        assert desktop["steps"] == "按下送出" and desktop["expected"] == "看到報名成功"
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
    assert len(session.report["issues"]) == 2
    assert session.report["issues"][0]["also"] == [{"shot":"01.png", "flow":"1"}]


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
