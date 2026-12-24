"""Recovery and handoff can change project files. Run these tests on every platform."""
import json
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from test_experience import TASK, accepted, browser, work

from ccc_mcp.adapters import experience_ai
from ccc_mcp.core import experience, experience_actions, experience_store
from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.infra.security import digest
from ccc_mcp.interfaces import walk
from ccc_mcp.interfaces.web import create_app

DEAD = {"type":"死路", "observed":"送出失敗", "steps":"按送出", "shot":"01.png", "width":375, "expected":"報名成功"}
NOTE = {**DEAD, "type":"看不懂", "observed":"ERR_EMAIL_FORMAT"}


def recorded(hub, name):
    path = Path(hub.project("demo")["root"]) / name
    path.write_bytes(b"before")
    hub.write_authorized_project_file("demo", name, "after", digest(b"before"))
    return {"path":name, "before":digest(b"before"), "after":digest(b"after")}


def test_conflicting_path_does_not_block_other_files_or_allow_retries(bridge, human, monkeypatch):
    run = accepted(bridge, monkeypatch)[0]
    changes = [recorded(bridge, n) for n in ("a.html", "b.css", "c.js")]
    root = Path(bridge.project("demo")["root"])
    (root / "a.html").write_bytes(b"someone else's work")
    experience.finish_run(bridge, run, "running", {"pending":changes, "issues":[]})
    with monkeypatch.context() as m:
        old = bridge.write_authorized_project_file

        def blocked(project, path, *args, **kwargs):
            if path == "b.css":
                raise OSError("busy")
            return old(project, path, *args, **kwargs)
        m.setattr(bridge, "write_authorized_project_file", blocked)
        experience.interrupted(bridge, run, "timeout")
    report = bridge.experience("demo", "task", TASK)
    assert [f["state"] for f in report["files"]] == ["conflict", "pending", "restored"]
    with pytest.raises(BridgeError, match="Restore"):
        bridge.start_experience("demo", "task", TASK, force=True)
    assert not bridge.experience_action("demo", run, "restore")["restored"]
    assert (root / "a.html").read_bytes() == b"someone else's work"
    assert (root / "b.css").read_bytes() == b"before"
    (root / "a.html").write_bytes(b"before")
    assert bridge.experience_action("demo", run, "restore")["restored"]
    new = bridge.experience_action("demo", run, "retry")["id"]
    assert new != run
    with pytest.raises(BridgeError):
        bridge.experience_action("demo", run, "restore")


def test_undo_checks_all_hashes_then_restores_cards_and_content(bridge, human, monkeypatch):
    run = accepted(bridge, monkeypatch)[0]
    changes = [recorded(bridge, n) for n in ("index.html", "style.css")]
    root = Path(bridge.project("demo")["root"])
    experience.finish_run(bridge, run, "done", {"edits":changes,"repaired":True,"initial":[DEAD],"issues":[NOTE]})
    assert "+after" in bridge.experience("demo", "task", TASK)["files"][0]["diff"]
    (root / "style.css").write_text("later", encoding="utf8")
    with pytest.raises(BridgeError):
        bridge.experience_action("demo", run, "undo")
    assert (root / "index.html").read_bytes() == b"after"
    (root / "style.css").write_bytes(b"after")
    bridge.revoke_project_local("demo")
    with pytest.raises(BridgeError):
        bridge.experience_action("demo", run, "undo")
    bridge.authorize_project_web("demo", "demo")
    assert bridge.experience_action("demo", run, "undo")["restored"]
    assert all((root / c["path"]).read_bytes() == b"before" for c in changes)
    assert bridge.experience("demo", "task", TASK)["issues"] == [DEAD]
    assert [i["role"] for i in bridge.deferred_issues()] == ["死路"]
    with pytest.raises(BridgeError):
        bridge.experience_action("demo", run, "undo")


def test_correction_goal_has_evidence_and_recheck_replaces_the_backlog(bridge, human, monkeypatch):
    run = accepted(bridge, monkeypatch)[0]
    issue = {**DEAD, "width":1280}
    pic = experience_store.save(bridge.home, "demo", run, 1, b"\x89PNG\r\n\x1a\nevidence")
    experience.finish_run(bridge, run, "done", {"issues":[NOTE, DEAD, issue],"repair_reason":"unchanged",
                        "shots":[{"name":"01.png","sha256":pic["sha256"]}]})
    task = bridge.work_overview("demo")["singles"][0]
    assert not task["finished"] and task["needs_user"] == "experience"
    assert [i["role"] for i in bridge.deferred_issues()] == ["死路", "看不懂"]
    result = bridge.experience_action("demo", run, "solve")
    assert bridge.experience_action("demo", run, "solve") == result
    req = bridge.get_goal("demo", result["goal_id"])["requirement"]
    cards = experience_actions.correction_items(bridge, "demo", result["goal_id"])
    assert len(cards) == 2 and cards[0]["shots"][0]["name"] == "01.png"
    assert "按送出" in req and "01.png" in req and "ERR_EMAIL_FORMAT" in req
    assert all(i["state"] == "in_progress" for i in bridge.deferred_issues())
    next_run = bridge.start_experience("demo","task",TASK,force=True)
    experience.finish_run(bridge,next_run,"done",{"issues":[NOTE]})
    task = bridge.work_overview("demo")["singles"][0]
    assert task["finished"] and task["small_issues"] == 1 and task["state"] == "COMPLETED"
    card, = bridge.deferred_issues()
    bridge.dismiss_deferred_issues("demo",[card["id"]])
    assert not bridge.deferred_issues()
    experience.finish_run(bridge,bridge.start_experience("demo","task",TASK,force=True),"done",{"issues":[]})
    assert not bridge.deferred_issues() and "small_issues" not in bridge.work_overview("demo")["singles"][0]


def test_stop_cannot_be_lost_to_checkpoint_or_revoke_acceptance(bridge, human, monkeypatch):
    run = accepted(bridge, monkeypatch)[0]
    report = {"issues":[DEAD], "steps":[{"action":["open","page"]}], "shots":[]}
    experience.finish_run(bridge,run,"running",report)
    with TestClient(create_app(bridge.home, "local")) as client:
        url = f"/api/projects/demo/experience/{run}/action/stop"
        assert client.post(url,json={}).status_code == 401
        client.headers["x-ccc-ui-token"] = "local"
        assert client.post(url,json={}).json()["stopping"]
    experience.finish_run(bridge,run,"running",{"issues":[]})
    experience.finish_run(bridge,run,"done",{})
    experience.interrupted(bridge,run,"unexpected")
    task = bridge.get_task_status("demo", TASK)
    assert task["state"] == "COMPLETED" and task["experience"]["reason"] == "stopped"
    assert task["experience"]["issues"] == [DEAD] and not bridge.deferred_issues()


def test_missing_browser_retries_only_after_detection(bridge, human, monkeypatch):
    jobs = accepted(bridge, monkeypatch)
    experience.finish_run(bridge, jobs[0], "incomplete", {"reason":"chrome","issues":[]})
    monkeypatch.setattr(walk, "find_chrome", lambda: None)
    with pytest.raises(BridgeError, match="Browser"):
        bridge.experience_action("demo",jobs[0],"browser")
    assert len(jobs) == 1
    monkeypatch.setattr(walk, "find_chrome", lambda: "installed")
    assert bridge.experience_action("demo",jobs[0],"browser")["id"] == jobs[-1]
    assert len(jobs) == 2


@pytest.mark.integration
def test_readonly_continuation_skips_planning_and_the_unaffected_view(bridge,human,monkeypatch):
    browser(bridge, monkeypatch)
    jobs = accepted(bridge,monkeypatch)
    page = Path(bridge.project("demo")["root"]) / "index.html"
    page.write_text('<button style="padding:20px">失敗</button>', encoding="utf8")
    replies = [
        {"cases":[{"flow":"看結果","actions":[["read"]]}]},
        {"flows":[{"shot":"03.png","status":"沒完成","evidence":"失敗"},
                  {"shot":"04.png","status":"完成","evidence":"完成"}]},
        {"summaries":{"index.html":"送出後顯示成功。"}, "edits":[{"path":"index.html","old":"失敗","new":"成功"}]},
        {"flows":[{"shot":"05.png","status":"完成","evidence":"報名成功"}]}]
    monkeypatch.setattr(experience_ai,"ask",lambda *args: (json.dumps(replies.pop(0)),{}))
    bridge.revoke_project_local("demo")
    assert work(bridge,jobs[0])["repair_reason"] == "readonly"
    with pytest.raises(BridgeError):
        bridge.experience_action("demo",jobs[0],"repair")
    bridge.authorize_project_web("demo","demo")
    run = bridge.experience_action("demo",jobs[0],"repair")["id"]
    report = work(bridge,run)
    assert report["status"] == "done" and report["repaired"] and not replies and not report["issues"]
    assert [s["width"] for s in report["shots"] if s["stage"]=="recheck"] == [1280]
    assert report["files"][0]["summary"] == "送出後顯示成功。"
    assert "成功" in page.read_text(encoding="utf8") and not bridge.deferred_issues()
    assert experience_actions.failure_detail({"stdout":"FAILED test_signup.py::test_email"},None)["name"] == "test_signup.py::test_email"

@pytest.mark.integration
def test_console_actions_require_consent_and_resume_after_sign_in():
    from browser_driver import find_chrome
    from clean_machine import real_environment
    from playwright.sync_api import sync_playwright

    chrome = find_chrome()
    if not chrome:
        pytest.skip("Chrome or Edge required")
    assets = Path(walk.__file__).parent / "webui_static"
    with sync_playwright() as pw:
        instance = walk.launch_browser(pw, chrome, real_environment())
        page = instance.new_page(viewport={"width":375, "height":900})
        page.route("http://127.0.0.1/**", lambda r: r.fulfill(body="<main></main>",content_type="text/html"))
        page.goto("http://127.0.0.1/")
        for name in ("i18n.js","experience.js"):
            page.add_script_tag(path=str(assets / name))
        page.evaluate("""issues => {
          cccI18n.setLocale("zh-TW");
          window.posts = [];
          window.signedIn = false;
          const api = async (path, opts) => {
            if (opts?.method === 'POST') {posts.push(path);return {};}
            if (path.endsWith('/settings')) return {editable:{roles:{RD:{provider:'claude'}}}};
            return {providers:{claude:{installed:true,logged_in:signedIn}}};
          };
          cccExperience.bind(api,()=>{},(p, confirm)=>window.consent=confirm,()=>{});
          window.render = extra=>document.querySelector("main").innerHTML=cccExperience.html('demo',{
             status:'done',id:'round',work:'TASK-0001',kind:'task',issues,shots:[],steps:[],...extra
          },String);
          render({repair_reason:'readonly',needs_write:true});
        }""",[NOTE,DEAD])
        assert "死路" in page.locator("article strong").first.inner_text()
        page.locator("[data-xp=repair]").click()
        assert page.evaluate("posts") == []
        page.evaluate("consent()")
        assert page.evaluate("posts") == ["/projects/demo/experience/round/action/repair"]
        page.evaluate("render({status:'incomplete',reason:'provider',issues:[]})")
        page.locator("[data-xp=setup]").click()
        assert page.url.endswith("#/settings/cli-claude")
        page.evaluate("signedIn=true; cccExperience.resume()")
        page.wait_for_function("posts.length===2")
        assert page.evaluate("posts[1]").endswith("/action/resume-claude")
        page.evaluate("cccExperience.resume()")
        assert len(page.evaluate("posts")) == 2
        page.evaluate("render({status:'incomplete',reason:'provider',issues:[]})")
        page.locator("[data-xp=retry]").wait_for()
        assert "Claude Code" in page.locator("[data-xp-reason]").inner_text()
        assert "可以重新檢查" in page.locator("[data-xp-reason]").inner_text()
        page.locator("[data-xp=retry]").click()
        assert page.evaluate("posts[2]").endswith("/action/resume-claude")
        page.evaluate("render({status:'running',started:Date.now()/1000,stage:'repair'})")
        page.locator("[data-xp=stop]").click()
        assert page.locator("[data-xp=stop]").is_disabled()
        assert page.evaluate("posts[3]").endswith("/action/stop")
        instance.close()



@pytest.mark.parametrize(("request_text", "expected"), [
    ("做一個咖啡店的菜單頁，要有飲料和價格", True),
    ("設計一個首頁", True),
    ("幫我改首頁的標題", True),
    ("加一個聯絡我們的表單", True),
    ("首頁", True),
    ("表單", True),
    ("頁面", True),
    ("網站", True),
    ("按鈕", True),
    ("選單", True),
    ("幫我把按鈕移到選單右側", True),
    ("第 3 頁的報告", False),
    ("做成 10 頁的簡報", False),
    ("README 第 2 頁", False),
    ("這份文件有幾頁", False),
    ("整理成 Excel 表單", False),
    ("填寫請假表單的流程說明", False),
    ("製作填寫請假表單的流程說明", False),
    ("不要改按鈕，只更新 API", False),
    ("設計首頁並製作簡報", True),
    ("幫我做登入頁", True),
    ("建立會員表單", True),
    ("調整結帳頁面", True),
    ("幫我做一份報告，標示頁數", False),
    ("調整第 3 頁的報告", False),
    ("製作簡報的首頁", False),
    ("新增查詢訂單的 API", False),
    ("做一份安裝說明文件", False),
])
def test_web_requests_and_numbered_document_pages(request_text, expected):
    from ccc_mcp.core.visual_delivery import kinds

    assert ("ui" in kinds(request_text)) is expected


@pytest.mark.parametrize("name", ["menu.htm", "coffee.HTML", "Menu.vue", "page.tsx", "app.svelte"])
def test_delivered_page_triggers_inspection_without_ui_words(bridge, human, monkeypatch, name):
    from ccc_mcp.core.experience_session import entry

    jobs = []
    monkeypatch.setattr(experience, "spawn", lambda home, run: jobs.append(run))
    bridge.authorize_project_web("demo", "demo")
    root = Path(bridge.project("demo")["root"])
    (root / "index.html").write_bytes(b"old")
    task = bridge.create_task("demo", "更新飲料價格", new_stream=True)
    (root / name).write_bytes(b"new")
    # Use actual execution evidence, not file timestamps (precision differs on Windows).
    bridge.store.execute(
        "INSERT INTO agent_executions(id,project_id,task_id,agent,role,context_version,instruction,adapter,"
        "options,status,package,result,created) VALUES('web','demo',?,'codex','RD',1,'','fake','{}',"
        "'SUCCEEDED','{}',?,?)",
        (TASK, json.dumps({"untracked_files": [name]}), bridge.task("demo", task["id"])["created"]))
    bridge.store.execute("UPDATE tasks SET state='AWAITING_PM_REVIEW' WHERE project_id='demo' AND id=?", (TASK,))
    bridge.accept_local("demo", TASK)
    report = bridge.experience("demo", "task", TASK)
    assert jobs == [report["id"]] and report["outputs"] == [name]
    if name.lower().endswith((".html", ".htm")):
        assert entry(["index.html", name], {}, report["outputs"]) == name


def test_file_decisions_are_bound_to_current_bytes_and_original_receipts(bridge, human, monkeypatch):
    run = accepted(bridge, monkeypatch)[0]
    changes = [recorded(bridge, n) for n in ("about.html", "removed.html", "moved.html")]
    root = Path(bridge.project("demo")["root"])
    about = root / "about.html"
    about.write_bytes(b"someone else")
    (root / "removed.html").unlink()
    (root / "moved.html").rename(root / "other.html")
    experience.finish_run(bridge, run, "incomplete", {"pending": changes, "reason": "restore", "issues": []})
    files = bridge.experience("demo", "task", TASK)["files"]
    assert "+someone else" in files[0]["current_diff"] and "+after" in files[0]["diff"]
    assert all(f["current_diff"] is None and f["version"] == "missing" for f in files[1:])
    choice = {"path": "about.html", "version": digest(b"someone else")}
    with pytest.raises(BridgeError):
        bridge.experience_action("demo", run, "replace", choice)
    about.write_bytes(b"newer")
    choice["confirmed"] = True
    with pytest.raises(BridgeError):
        bridge.experience_action("demo", run, "replace", choice)
    assert about.read_bytes() == b"newer"
    choice["version"] = digest(b"newer")
    bridge.revoke_project_local("demo")
    with pytest.raises(BridgeError):
        bridge.experience_action("demo", run, "replace", choice)
    bridge.experience_action("demo", run, "keep", {"path": "moved.html", "version": "missing"})
    bridge.authorize_project_web("demo", "demo")
    assert bridge.experience_action("demo", run, "replace", choice)["remaining"]
    assert about.read_bytes() == b"before"
    bridge.experience_action("demo", run, "replace", {"path": "removed.html", "version": "missing", "confirmed": True})
    assert (root / "removed.html").read_bytes() == b"before"
    assert not (root / "moved.html").exists() and (root / "other.html").read_bytes() == b"after"
    assert bridge.experience("demo", "task", TASK)["resolved"]
    assert bridge.experience_action("demo", run, "retry")["id"] != run


def test_failed_design_repair_can_start_a_nonblocking_correction(bridge, human, monkeypatch):
    run = accepted(bridge, monkeypatch)[0]
    pic = experience_store.save(bridge.home, "demo", run, 1, b"\x89PNG\r\n\x1a\nevidence")
    card = dict(kind="fonts", width=1280, shot="01.png", flow="打開頁面",
                measure=dict(value=6, limit=2, added=["Verdana"]), advisory=False)
    experience.finish_run(bridge, run, "done", dict(
        issues=[], repair_reason="answer", design=[card, {**card, "advisory": True}],
        shots=[dict(name="01.png", sha256=pic["sha256"])]))
    assert bridge.work_overview("demo")["singles"][0]["finished"]
    result = bridge.experience_action("demo", run, "solve")
    cards = experience_actions.correction_items(bridge, "demo", result["goal_id"])
    assert len(cards) == 1 and cards[0]["shots"][0]["name"] == "01.png"
    assert "Verdana" in bridge.get_goal("demo", result["goal_id"])["requirement"]
