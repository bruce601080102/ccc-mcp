# ruff: noqa: UP031
"""The console in a real browser: background updates never reload, never take away what a person is
typing or reading, and recover from a lost connection without repeating anything.

Headless Chrome is driven over the DevTools protocol (tests/browser_driver.py). The server is the real
console app on a local port; "the background" is a second service object writing to the same SQLite
home, exactly what ChatGPT's tools or a worker would do. No model is called. If no Chrome, Chromium
or Edge is installed these tests skip.
"""

import asyncio
import base64
import json
import os
import random
import shutil
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import portalocker
import psutil
import pytest
import uvicorn
from starlette.middleware.base import BaseHTTPMiddleware

pytest.importorskip("aiohttp", reason="the browser driver needs aiohttp (pip install -e '.[dev]')")
from browser_driver import PATIENCE, Browser, find_chrome, free_port  # noqa: E402
from clean_machine import real_environment  # noqa: E402
from phase_support import drive_goal, install_fake_cli, plan_dict, scripted_test
from test_goal_planner import good_plan

from ccc_mcp.adapters.storage import now
from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.interfaces.web import create_app
from ccc_mcp.service import CCCMCP

TOKEN = "browser-token"
pytestmark = pytest.mark.skipif(find_chrome() is None, reason="no Chrome, Chromium or Edge installed")


@pytest.fixture(autouse=True)
def _leave_nothing_running(request):
    """The tests of this file share one project and one database. A test that fails half way must not leave a
    goal run or a chat turn working behind it: every test after it would then be refused ("a goal is running in
    this project") and fail for that reason, whichever order the runner happens to use."""
    yield
    if "env" not in request.fixturenames:
        return
    shared = request.getfixturevalue("env")
    # The console outlives each test's PATH. A standby worker started here
    # cannot see the next test's CLI, even if it has never handled a message.
    shared["app"].state.bridge.chat_workers.close()
    bg = shared["bg"]
    for row in bg.store.all("SELECT id,project_id FROM goal_runs WHERE status IN "
                            "('RUNNING','WAITING_USER','PAUSED','VERIFYING')"):
        try:
            bg.cancel_goal_run(row["project_id"], row["id"])
        except Exception:      # already gone or already over
            pass
    bg.store.execute("UPDATE chat_turns SET status='FAILED', finished=? WHERE status='RUNNING'", (now(),))
    bg.store.execute("UPDATE agent_executions SET status='CANCELLED' WHERE status IN ('QUEUED','RUNNING')")
    # an unfinished task would be taken up again by the next test's request, with the old steps still in it
    bg.store.execute("UPDATE tasks SET state='CANCELLED' WHERE state NOT IN ('COMPLETED','CANCELLED','REJECTED')")
    # what one test allowed for ChatGPT or put off for later is not another test's starting point either
    (Path(request.getfixturevalue("env")["home"]) / "skill-chatgpt.json").unlink(missing_ok=True)
    for project in {item["project_id"] for item in bg.deferred_issues() if item["state"] == "waiting"}:
        waiting = [item["id"] for item in bg.deferred_issues()
                   if item["project_id"] == project and item["state"] == "waiting"]
        bg.dismiss_deferred_issues(project, waiting)


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    root = tmp_path_factory.mktemp("browser")
    repo = root / "repo"
    repo.mkdir()
    (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=T", "-c", "user.email=t@example.invalid",
                                                  "commit", "-q", "-m", "init"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    home = root / "home"
    service = CCCMCP(home)
    service.register_project(repo, "demo", "browser tests")
    # The model list comes from whichever Codex / Claude CLIs this machine has; the browser tests must not
    # depend on that. With no list the model field is the plain text box these tests type into.
    no_lists = patch("ccc_mcp.interfaces.web.provider_models", lambda refresh=False: {
        name: {"source": "builtin", "models": [], "efforts": [], "reason": "not_installed"}
        for name in ("codex", "claude")})
    no_lists.start()
    app = create_app(home, token=TOKEN)
    if delay := int(os.environ.get("CCC_TEST_SLOW") or 0):
        # answers come late and out of order, as on a busy runner
        async def slow(request, call_next):
            await asyncio.sleep(random.uniform(0, delay) / 1000)
            return await call_next(request)

        app.add_middleware(BaseHTTPMiddleware, dispatch=slow)
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + PATIENCE
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    browser = Browser(find_chrome())
    background = CCCMCP(home)          # a second process-like writer on the same database
    yield {"base": f"http://127.0.0.1:{port}", "browser": browser, "bg": background, "repo": repo, "app": app,
           "home": home, "repos": root}
    browser.close()
    server.should_exit = True
    thread.join(5)
    no_lists.stop()


def open_page(env, route):
    page = env["browser"].page("about:blank")
    page.goto(f"{env['base']}/#token={TOKEN}")
    page.wait_for("document.getElementById('sheet')")
    page.eval(f"location.hash = {route!r}; return 1;")
    return page


def test_github_support_remembers_opening_the_link_without_contacting_github(env):
    page = open_page(env, "#/")
    star = "document.querySelector('#github-support svg')"
    filled = f"getComputedStyle({star}).fill === getComputedStyle({star}).color"
    try:
        page.wait_for(star)
        assert page.eval(f"return getComputedStyle({star}).fill;") == "none"
        assert page.eval("""
            const a = document.getElementById('github-support');
            return [a.href, a.target, a.relList.contains('noopener'), a.relList.contains('noreferrer')];
        """) == ["https://github.com/bruce601080102/MemoWagon", "_blank", True, True]
        # Block only the browser's navigation. No response from GitHub is needed.
        page.eval("""
            const a = document.getElementById('github-support');
            a.addEventListener('click', e => e.preventDefault(), {once: true});
            a.click();
        """)
        page.wait_for(filled)
        page.close()
        page = open_page(env, "#/settings")
        page.wait_for(f"{star} && {filled}")
    finally:
        page.eval("localStorage.removeItem('ccc_github_support_opened');")
        page.close()


def mark(page):
    """Anything a reload would erase."""
    page.eval("window.__alive = Math.random(); return window.__alive;")
    return page.eval("return window.__alive;")


def not_reloaded(page, token):
    return page.eval("return window.__alive;") == token and page.eval(
        "return performance.getEntriesByType('navigation').length;") == 1


def caret(page, selector):
    return page.eval(f"const e = document.querySelector({selector!r}); "
                     "return [e.value, e.selectionStart, e.selectionEnd, document.activeElement === e];")


def test_tasks_page_updates_in_place_and_keeps_what_the_person_is_doing(env):
    bg = env["bg"]
    first = bg.start_goal_work("demo", "Build the invoicing module with tests", title="Invoicing",
                               plan=good_plan(2))
    page = open_page(env, "#/p/demo/tasks")
    page.wait_for("document.querySelector('[data-key=\"goal:%s\"]')" % first["id"])
    token = mark(page)

    page.eval("document.getElementById('work-new-toggle').click(); return 1;")
    page.eval("document.getElementById('work-text').focus(); return 1;")
    page.key("half a request")
    page.eval("const e = document.getElementById('work-text'); e.setSelectionRange(2, 6); return 1;")
    page.eval("document.querySelector('[data-toggle=\"%s\"]').click(); return 1;" % first["id"])
    assert page.eval("return document.querySelector('[data-key=\"goal:%s\"] .work-steps').hidden;"
                     % first["id"]) is True

    # background: a rename, a plan change, and a brand-new piece of work
    bg.rename_goal("demo", first["id"], "Invoicing (renamed elsewhere)")
    second = bg.start_goal_work("demo", "Write the quarterly tax export script", title="Tax export")
    page.wait_for("[...document.querySelectorAll('.work-group-title')]"
                  ".some(e => e.textContent.includes('renamed elsewhere')) && "
                  "document.querySelector('[data-key=\"goal:%s\"]')" % second["id"])

    assert not_reloaded(page, token)
    assert caret(page, "#work-text") == ["half a request", 2, 6, True]
    assert page.eval("return document.querySelector('[data-key=\"goal:%s\"] .work-steps').hidden;"
                     % first["id"]) is True           # the group stays collapsed
    page.eval("const input = document.getElementById('work-text'); input.value = ''; input.dispatchEvent(new Event('input'));")
    page.close()


def test_a_goal_page_keeps_typed_text_focus_selection_and_open_sections(env):
    bg = env["bg"]
    goal = bg.start_goal_work("demo", "Add a refund workflow to the shop with tests", title="Refunds",
                              plan=good_plan(1))
    page = open_page(env, "#/p/demo/tasks/%s" % goal["id"])
    page.wait_for("document.getElementById('goal-change')")
    token = mark(page)
    page.eval("document.querySelector('details.goal-versions').open = true; "
              "const e = document.getElementById('goal-change'); e.focus(); return 1;")
    page.key("split phase one")
    page.eval("document.getElementById('goal-change').setSelectionRange(3, 8); return 1;")

    bg.plan_goal_work("demo", goal["id"], plan=good_plan(3), change_request="three phases")
    page.wait_for("document.querySelectorAll('.goal-phase').length === 3")

    assert not_reloaded(page, token)
    assert caret(page, "#goal-change") == ["split phase one", 3, 8, True]
    assert page.eval("return document.querySelector('details.goal-versions').open;") is True
    assert "(2)" in page.eval("return document.querySelector('details.goal-versions summary').textContent;")
    page.close()


def test_approval_guides_the_user_through_setup_and_into_execution(env, monkeypatch):
    bg = env["bg"]
    project = "goal-setup"
    root = env["repos"] / project
    root.mkdir()
    bg.register_project(root, project)
    bg.authorize_project_web(project, project)
    bg.configure_role(project, "SA", "codex")
    bg.configure_role(project, "SD", "chatgpt")
    goal = bg.create_goal(project, "Add a testable change to the project")
    gid = goal["id"]
    bg.import_goal_plan(project, gid, good_plan(1), 0)
    monkeypatch.setattr("ccc_mcp.core.goals.native_executable", lambda provider: provider)
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr("ccc_mcp.interfaces.web.provider_models", lambda refresh=False: {
        "codex": {"source": "cli", "models": [
            {"id": "test-model", "label": "Test model", "efforts": ["low", "high"]},
        ], "efforts": ["low", "medium", "high"], "defaults": {}},
    })

    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.send("Emulation.setDeviceMetricsOverride", width=375, height=812,
                  deviceScaleFactor=1, mobile=False)
        page.wait_for("document.getElementById('goal-approve')")
        assert page.eval("return document.documentElement.scrollWidth <= document.documentElement.clientWidth;")
        page.eval("document.getElementById('goal-review-plan').click();")
        assert page.eval("return document.activeElement.id === 'goal-plan-heading';")
        page.eval("document.getElementById('goal-return-to-review').click();")
        assert page.eval("return document.activeElement.id === 'goal-approve';")
        page.eval(f"""
          document.getElementById('goal-approve').click();
          document.getElementById('mf-0').value = 'APPROVE {gid} v1';
          document.getElementById('modal-confirm').click();
        """)
        page.wait_for("!document.getElementById('modal-overlay') && "
                      "document.activeElement.id === 'goal-execution-heading'")
        assert page.eval("return document.getElementById('goalrun-start').disabled;")
        assert page.eval("return document.getElementById('goal-test-setup') === null;")
        assert page.eval("return document.querySelector('.goal-launch').compareDocumentPosition("
                         "document.getElementById('goal-plan-details')) & Node.DOCUMENT_POSITION_FOLLOWING;")

        page.eval("window.startButton = document.getElementById('goalrun-start');")
        assert page.eval("return document.querySelectorAll('.goal-setup-checks .is-done').length === 2;")
        assert bg.get_project_settings(project)["roles"]["SD"]["provider"] == "chatgpt"
        page.eval("document.getElementById('goal-phase-tools').open = true;"
                  "const tool = document.querySelector('[data-goal-role=SD]');"
                  "tool.value = 'codex'; tool.dispatchEvent(new Event('change'));")
        page.wait_for("document.querySelector('[data-goal-model-role=SD]')")
        page.eval("document.getElementById('goal-phase-tools').open = true;"
                  "document.querySelector('[data-goal-model-role=SD]').click();")
        page.wait_for("document.getElementById('goal-edit-model')")
        page.eval("const model = document.getElementById('goal-edit-model');"
                  "model.value = 'test-model'; model.dispatchEvent(new Event('change'));")
        assert page.eval("return Array.from(document.getElementById('goal-edit-effort').options, o => o.value);"
                         ) == ["", "low", "high"]
        page.eval("document.getElementById('goal-edit-effort').value = 'high';"
                  "document.getElementById('modal-confirm').click();")
        page.wait_for("!document.getElementById('modal-overlay') && "
                      "document.querySelector('[data-key=goal-tool-role-SD]').textContent.includes('test-model')")
        saved = bg.goal_role_settings(project, bg.get_goal(project, gid))["roles"]["SD"]
        assert saved == {"provider": "codex", "model": "test-model", "effort": "high"}
        page.eval(
                  "document.getElementById('goal-return-to-setup').click();")
        assert page.eval("return document.activeElement.id === 'goal-execution-heading';")
        page.wait_for("document.getElementById('goal-check-git')")
        assert page.eval("return window.startButton.disabled;")
        page.eval("document.getElementById('goal-check-git').click();")
        page.wait_for("document.getElementById('goal-launch-feedback').textContent.includes('還沒有 Git 提交')")
        with pytest.raises(BridgeError, match="initial Git commit"):
            bg.start_goal_run(project, gid, adapter="real", spawn=False)
        assert bg.get_goal(project, gid)["goal_run"] is None
        # the person asks the console to make the first commit; a password file is kept out of it
        (root / ".env").write_text("TOKEN=abc\n")
        (root / "server.pem").write_text("not a real key\n")
        page.eval("document.getElementById('goal-make-git').click();")
        page.wait_for("!document.getElementById('goalrun-start').disabled")
        assert bg.goal_has_git_baseline(project)
        assert not {".env", "server.pem"} & set(subprocess.run(
            ["git", "-C", str(root), "ls-tree", "-r", "--name-only", "HEAD"],
            capture_output=True, text=True, check=True).stdout.split())
        assert page.eval("return document.getElementById('goal-launch-feedback').textContent.includes('server.pem');")
        assert page.eval("return window.startButton === document.getElementById('goalrun-start');")
        assert page.eval("return document.querySelectorAll('.goal-current-step').length === 1 && "
                         "!document.getElementById('goal-check-git');")
        page.eval("const tool = document.querySelector('[data-goal-role=SD]');"
                  "tool.value = 'chatgpt'; tool.dispatchEvent(new Event('change'));")
        page.wait_for("document.querySelector('.goal-current-step').textContent.includes('使用 ChatGPT 協作執行') && "
                      "!document.getElementById('goalrun-start').disabled")
        assert bg.goal_role_settings(project, bg.get_goal(project, gid))["roles"]["SD"] == "chatgpt"
        page.eval("const tool = document.querySelector('[data-goal-role=SA]');"
                  "tool.value = 'chatgpt'; tool.dispatchEvent(new Event('change'));")
        page.wait_for("document.querySelector('.goal-current-step').textContent.includes('系統分析師') && "
                      "!document.getElementById('goalrun-start').disabled")
        assert bg.get_goal(project, gid)["goal_run"] is None
        page.eval("document.getElementById('goalrun-start').click();")
        page.wait_for("document.getElementById('modal-confirm')")
        assert page.eval("return document.getElementById('modal-overlay').textContent.includes('ChatGPT');")
        page.eval("document.getElementById('modal-confirm').click();")
        page.wait_for("!document.getElementById('modal-overlay') && "
                      "document.activeElement.id === 'goal-next-title'")
        run = bg.get_goal(project, gid)["goal_run"]
        assert run["status"] == "RUNNING"
        bg.run_goal_worker(run["id"])
        page.wait_for("document.getElementById('goalrun-copy-handoff')")
        assert page.eval("return document.querySelector('.goalrun-handoff').textContent.includes('系統分析師');")
        page.eval("Object.defineProperty(navigator, 'clipboard', {value: {writeText: async (text) => {window.copied = text;}}});"
                  "document.getElementById('goalrun-copy-handoff').click();")
        handoff = bg.get_goal_run(project, run["id"])["chatgpt_handoff"]
        page.wait_for(f"window.copied?.includes({handoff['execution_id']!r})")
    finally:
        page.close()


def test_goal_shows_the_review_blocker_before_history_and_explains_a_stopped_phase(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    plan = plan_dict(command, phases=1)
    plan["phases"][0]["workflow"] = "full"
    goal = bg.create_goal(project, "Exercise the review gate status")
    gid = goal["id"]
    bg.import_goal_plan(project, gid, plan, 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, adapter="fake", fake_scenario="AR:reject", spawn=False)
    bg.pause_goal_run(project, run["id"])

    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('[data-grun-act=resume]')")
        page.eval("""
          const fetch = window.fetch;
          window.fetch = async (url, options) => {
            if (String(url).endsWith('/resume')) await new Promise((resolve) => { window.continueResume = resolve; });
            return fetch(url, options);
          };
          document.querySelector('[data-grun-act=resume]').click();
          document.getElementById('modal-confirm').click();
        """)
        page.wait_for("document.getElementById('modal-confirm').textContent.includes('正在重新檢查') && "
                      "document.getElementById('modal-confirm').disabled")
        page.eval("window.continueResume();")
        page.wait_for("!document.getElementById('modal-overlay') && "
                      "document.querySelector('.goal-run .run-status-message').textContent.includes('已收到恢復請求')")
        bg.step_goal_run(run["id"])
        page.wait_for("document.querySelector('.goal-run .run-status-message').textContent.includes('已排入階段')")
        assert drive_goal(bg, run["id"])["reason"] == "PRE_IMPLEMENTATION_REVIEW"
        page.wait_for("document.querySelector('.goal-run .run-review-finding')")
        text = page.eval("return document.querySelector('.goal-run .run-status-summary').textContent;")
        assert "Scripted fundamental flaw" in text and "專案測試尚未執行" in text
        assert page.eval("return document.querySelector('.design-question .btn.primary')?.textContent.includes('繼續');")
        assert page.eval("return !document.querySelector('.phase-run .phase-history').open && "
                         "!document.querySelector('.phase-run .chat-post');")
        page.eval("document.querySelector('[data-phase-act=revise-plan]').click();")
        page.wait_for("document.getElementById('modal-overlay')")
        assert page.eval("return document.querySelector('.modal h2').textContent.includes('修訂');")
        page.eval("document.getElementById('modal-cancel').click();"
                  "document.querySelector('[data-phase-act=cancel]').click();")
        assert page.eval("return document.getElementById('modal-overlay').textContent.includes('結束整個目標執行');")
        page.eval("document.getElementById('modal-confirm').click();")
        page.wait_for("!document.getElementById('modal-overlay')")
        bg.step_goal_run(run["id"])
        page.wait_for("document.querySelector('.goal-run .run-status-message')?.textContent.includes('P1 已停止')")
        for index, target in enumerate(("goal-plan-heading", "goal-approval-record-heading", "goal-phase-tools-summary", "goal-run-heading")):
            page.eval(f"""document.querySelector('[data-goal-step="{index}"]').click();""")
            assert page.eval(f"return document.activeElement.id === '{target}';")
        page.eval("document.getElementById('goal-restart-to-edit').click();")
        assert page.eval("return document.querySelector('.modal h2').textContent === '重試';")
        page.eval("document.getElementById('modal-confirm').click();")
        page.wait_for("document.getElementById('goal-review-heading')?.textContent.includes('檢查重跑計畫')")
        assert page.eval("return document.querySelector('.goal-review .run-review-finding').textContent.includes('Scripted fundamental flaw');")
        page.eval("document.getElementById('goal-open-revision').click();")
        assert page.eval("return document.getElementById('goal-change').value.includes('Scripted fundamental flaw');")
        new_id = bg.get_goal(project, gid)["restart_draft_id"]
        assert bg.get_goal(project, new_id)["approval"] is None
        page.eval("document.querySelector('[data-goal-edit-phase=P1]').click();")
        page.wait_for("document.getElementById('wf-steps')")
        page.eval("""
          document.querySelector('#wf-steps li[data-i="2"] [data-down]').click();
          const role = document.querySelector('#wf-steps li[data-i="2"] [data-pick]');
          role.value = 'SW';
          role.dispatchEvent(new Event('change', {bubbles: true}));
          document.getElementById('modal-confirm').click();
        """)
        page.wait_for("!document.getElementById('modal-overlay') && "
                      "document.getElementById('goal-plan-heading').textContent.includes('2')")
        ordered = bg.goal_role_settings(project, bg.get_goal(project, new_id))["phase_teams"]["P1"]
        assert [item["id"] for item in ordered][:4] == ["SA", "SD", "SW", "AR"]
        page.eval(f"document.getElementById('goal-approve').click();"
                  f"document.getElementById('mf-0').value = 'APPROVE {new_id} v2';"
                  "document.getElementById('modal-confirm').click();")
        page.wait_for("!document.getElementById('modal-overlay') && document.getElementById('goalrun-start')")
    finally:
        page.close()


def _signed_in_tools(monkeypatch):
    """The in-process stand-ins do not ship a CLI for login status."""
    monkeypatch.setattr("ccc_mcp.interfaces.web.provider_login_status", lambda: {
        name: {"logged_in": True, "installed": True, "hint": None} for name in ("codex", "claude", "gemini")
    })


def test_the_tasks_page_explains_itself_and_starts_work_on_the_chosen_team(env, monkeypatch):
    _signed_in_tools(monkeypatch)
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: True))
    env["bg"].authorize_project_web("demo", "demo")
    bg = env["bg"]
    page = open_page(env, "#/p/demo/tasks")
    try:
        page.wait_for("document.querySelector('#work-team')")
        assert page.eval("return document.querySelector('.work-intro').textContent.includes('每個階段');")
        # only teams that can run stages are offered, each with the scene it is for
        page.wait_for("[...document.querySelectorAll('#work-team option')].some((o) => o.value === 'spec')")
        offered = page.eval("return [...document.querySelectorAll('#work-team option')].map((o) => o.value);")
        assert offered[0] == "auto" and "spec" in offered and "life" not in offered
        page.eval("const select = document.getElementById('work-team'); select.value = 'spec';"
                  "select.dispatchEvent(new Event('change'));")
        assert page.eval("return document.getElementById('work-team-help').textContent.includes('規格');")
        before = {g["id"] for g in bg.list_goals("demo")}
        page.eval("document.getElementById('work-text').value = 'Write the notification module spec, please';"
                  "document.getElementById('work-start').click();")
        page.wait_for("location.hash.startsWith('#/p/demo/tasks/GOAL-')")
        created = [g for g in bg.list_goals("demo") if g["id"] not in before]
        assert len(created) == 1
        assert bg._goal_workflow_choice("demo", {"id": created[0]["id"]}) == "spec"
        bg.cancel_goal("demo", created[0]["id"], "test over")
    finally:
        page.close()


def test_a_finished_stage_asks_for_a_one_click_confirmation(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    plan = plan_dict(command, phases=2)
    gid = bg.create_goal(project, "Two stages")["id"]
    bg.import_goal_plan(project, gid, plan, 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, adapter="fake", confirm_each_phase=True, spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "PHASE_CHECKPOINT"
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-next h2')?.textContent.includes('完成了')")
        assert page.eval("return document.querySelector('.goal-next-state').textContent.includes('沒有在執行');")
        assert page.eval("return document.querySelector('.goal-next .btn.primary').textContent.includes('繼續');")
        page.eval("const e=document.querySelector('#goal-delivery'); e.value='quick'; "
                  "e.dispatchEvent(new Event('change'))")
        page.wait_for("document.querySelector('#goal-delivery:enabled')?.value === 'quick'")
        page.eval("document.querySelector('#goal-local-tools').click()")
        page.wait_for("document.querySelector('#goal-local-tools:enabled')?.checked")
        current = bg.get_goal(project, gid)
        assert current["goal_run"]["reason"] == "PHASE_CHECKPOINT"
        settings = bg.goal_role_settings(project, current)
        assert settings["local_tools"] and len(settings["phase_teams"]["P1"]) == 4
        assert [step["id"] for step in settings["phase_teams"]["P2"]] == ["RD"]
        with pytest.raises(BridgeError, match="locked"):
            bg.save_goal_role_settings(project, gid, {"delivery": "team", "roles": {"RD": "claude"}})
        # continue, stop here, or change which AI does the next stages
        labels = page.eval("return [...document.querySelectorAll('.goal-next .btn')].map((b) => b.textContent);")
        assert labels == ["看起來沒問題，繼續", "到此為止", "更換 AI 工具"], labels
        page.eval("document.querySelector('.goal-next .btn.primary').click();")
        page.wait_for("document.querySelector('.goal-next-state')?.classList.contains('is-running')")
        assert drive_goal(bg, run["id"])["status"] == "PASSED"      # the second stage ran, no second stop
        assert [step["role"] for step in bg._task_flow(project, gid + "-P2")["steps"]] == ["RD"]
    finally:
        page.close()


def test_a_delivery_pm_stop_shows_the_command_the_reason_and_asks_for_an_instruction(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["fail"])
    bg.configure_test_command(project, command)
    gid = bg.create_goal(project, "Tests cannot pass")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=2), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, adapter="fake", pm_scenario="needs_human", spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "PHASE_NEEDS_PERSON"
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-next h2')?.textContent.includes('找不到安全的修法')")
        text = page.eval("return document.querySelector('.goal-next').textContent;")
        assert "測試指令" in text and "gate_test.py" in text            # the command that failed is named
        labels = page.eval("return [...document.querySelectorAll('.goal-next .btn')].map((b) => b.textContent);")
        assert any("告訴團隊" in label for label in labels) and not any("修改測試指令" in label for label in labels), labels
        # One thing to press, saying what it does; the rest is folded away.
        assert page.eval("return document.querySelector('.goal-next .btn.primary').textContent;") == "讓團隊自己修"
        assert "不用打字" in text
        # the two ways to go on, and skipping a failed test that is this computer's fault
        assert page.eval("return document.querySelectorAll('.goal-next > .goal-next-actions .btn, .goal-next-actions .btn').length;") == 3
        assert page.eval("return document.querySelector('.goal-next-actions [data-skip-test]').classList.contains('primary');") is False
        assert page.eval("return document.querySelector('.goal-next-other').open;") is False
        page.eval("[...document.querySelectorAll('.goal-next .btn')].find((b) => b.textContent.includes('告訴團隊')).click();")
        page.wait_for("document.querySelector('#modal-overlay h2')?.textContent === '告訴團隊該怎麼做'")
        page.eval("document.getElementById('modal-confirm').click();")                       # nothing written
        page.wait_for("document.querySelector('#modal-overlay')?.textContent.includes('請先寫下')")
        page.eval("document.getElementById('modal-cancel').click();")
    finally:
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_a_delivery_pm_whose_tool_failed_says_so_and_its_tool_can_be_changed_there(env, tmp_path, monkeypatch):
    install_fake_cli(tmp_path, monkeypatch)
    shutil.copy2(tmp_path / "bin/claude", tmp_path / "bin/gemini")
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["fail"])
    bg.configure_test_command(project, command)
    gid = bg.create_goal(project, "The PM cannot run")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=2), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, adapter="fake", pm_scenario="error", spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "PHASE_NEEDS_PERSON"
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-next h2')?.textContent.includes('Delivery PM 沒有跑起來')")
        labels = page.eval("return [...document.querySelectorAll('.goal-next .btn')].map((b) => b.textContent);")
        assert labels == ["更換 AI 工具", "不更換，直接再試一次", "這是電腦環境問題，略過這個測試"], labels
        page.eval("document.querySelector('.goal-next .btn.primary').click();")
        page.wait_for("document.querySelector('.auto-row[data-role=\"__pm__\"] [data-field=tool]')")
        pm = "document.querySelector('.auto-row[data-role=\"__pm__\"] [data-field=tool]')"
        assert page.eval(f"return [...{pm}.options].map((o) => o.value);") == ["codex", "claude", "gemini", "chatgpt"]
        assert page.eval(f"return {pm}.value;") == "claude"       # the tool that failed is not preselected
        page.eval(f"{pm}.value = 'codex'; {pm}.dispatchEvent(new Event('change', {{ bubbles: true }}));")
        # "Change every role to ChatGPT" moves the Delivery PM too, and says what that means.
        every = "const e = document.querySelector('[data-every]'); e.value = '{}'; e.onchange();"
        page.eval(every.format("chatgpt"))
        assert page.eval(f"return {pm}.value;") == "chatgpt"
        assert "不另外分析" in page.eval(f"return {pm}.selectedOptions[0].textContent;")
        page.eval(every.format("claude"))
        assert page.eval(f"return {pm}.value;") == "claude"
        page.wait_for("!document.getElementById('modal-confirm').disabled")
        page.eval("document.getElementById('modal-confirm').click();")
        page.wait_for("!document.getElementById('modal-overlay')", 20)
        # Saving only saves: nothing runs until the person presses the next step.
        seen = bg.get_goal_run(project, run["id"])
        assert seen["pm_tool"]["provider"] == "claude" and seen["status"] == "WAITING_USER", seen
        page.wait_for("document.querySelector('.goal-next .btn.primary')?.textContent === '用新設定再試一次'", 20)
        page.eval("document.querySelector('.goal-next .btn.primary').click();")
        page.wait_for("!!document.getElementById('modal-overlay') || true")
        if page.eval("return !!document.getElementById('modal-confirm');"):
            page.eval("document.getElementById('modal-confirm').click();")
        deadline = time.time() + PATIENCE
        while bg.get_goal_run(project, run["id"])["status"] != "RUNNING":
            assert time.time() < deadline, bg.get_goal_run(project, run["id"])
            time.sleep(0.2)
    finally:
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_a_model_list_that_could_not_be_read_is_read_again_and_says_why(env, tmp_path, monkeypatch):
    """One failed read was remembered for the life of the tab: no model list, whatever the person did."""
    install_fake_cli(tmp_path, monkeypatch)
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["fail"])
    bg.configure_test_command(project, command)
    gid = bg.create_goal(project, "Models cannot be read at first")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=2), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    for name in ("spawn_goal_worker", "spawn_phase_worker", "spawn_worker"):
        monkeypatch.setattr(CCCMCP, name, lambda *args: None)
    failing = [True]

    def models(refresh=False):
        if failing[0]:
            raise BridgeError("codex did not answer")
        return {name: {"source": "cli", "efforts": ["low", "high"], "reason": "", "defaults": {"model": "", "effort": ""},
                       "models": [{"id": f"{name}-model", "label": f"{name}-model", "description": "", "efforts": [],
                                   "effort_notes": {}, "default_effort": ""}]} for name in ("codex", "claude")}

    monkeypatch.setattr("ccc_mcp.interfaces.web.provider_models", models)
    run = bg.start_goal_run(project, gid, adapter="fake", pm_scenario="error", spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "PHASE_NEEDS_PERSON"
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    open_dialog = "document.querySelector('.goal-next .btn.primary').click();"
    try:
        page.wait_for("document.querySelector('.goal-next h2')?.textContent.includes('沒有跑起來')")
        page.eval(open_dialog)
        page.wait_for("document.querySelector('.auto-row .team-model-note')?.textContent.includes('讀不到模型清單')", 20)
        page.eval("document.getElementById('modal-cancel').click();")
        failing[0] = False
        page.eval(open_dialog)
        page.wait_for("document.querySelector('.auto-row select[data-field=model]')", 20)
        assert "-model" in page.eval("return document.querySelector('.auto-row select[data-field=model]').textContent;")
        page.eval("document.getElementById('modal-cancel').click();")
    finally:
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_missing_console_key_does_not_show_connected_or_offer_actions(env):
    page = env["browser"].page("about:blank")
    try:
        page.goto(env["base"] + "/")
        page.wait_for("document.querySelector('#session-expired')?.textContent.includes('#token=')")
        assert not page.eval("return !!document.querySelector('.sidebar-foot .status-dot.on, #btn-create-project')")
    finally:
        page.close()


def test_phone_menu_reaches_settings_without_horizontal_scrolling(env):
    page = open_page(env, "#/")
    try:
        page.send("Emulation.setDeviceMetricsOverride", width=375, height=812, deviceScaleFactor=1, mobile=False)
        page.wait_for("document.querySelector('#btn-create-project')")
        page.eval("document.querySelector('#nav-toggle').click()")
        assert page.eval("""
            return [...document.querySelectorAll('[data-nav]')].every(item => {
              const r = item.getBoundingClientRect();
              return r.width > 0 && r.left >= 0 && r.right <= innerWidth && r.bottom < innerHeight;
            })
        """)
        page.eval("document.querySelector('[data-nav=settings]').click()")
        page.wait_for("document.querySelector('#set-cli') && !document.querySelector('.sidebar.expanded')")
        assert page.eval("return document.querySelectorAll('.nav-item.active').length") == 1
    finally:
        page.close()


def test_a_tab_left_from_before_a_restart_says_it_no_longer_works(env):
    page = open_page(env, "#/p/demo/overview")
    try:
        page.wait_for("document.querySelector('#sheet .content h1, #sheet .content h2')", 20)
        assert not page.eval("return !!document.getElementById('session-expired');")
        old = env["app"].state.ui_token
        env["app"].state.ui_token = "a-restarted-console"           # what a restart does to this tab
        try:
            page.eval("location.hash = '#/'; return 1;")
            page.wait_for("document.getElementById('session-expired')?.textContent.includes('已經失效')", 20)
        finally:
            env["app"].state.ui_token = old
    finally:
        page.close()


def test_a_document_goal_asks_for_confirmation_once_at_the_end_from_the_top_card(env, tmp_path, monkeypatch):
    """No stage waits for the person: what only a person can judge is asked once, when everything is done."""
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["fail"])                   # a code test that would never pass
    bg.configure_test_command(project, command)
    plan = plan_dict(command, phases=2)
    for phase in plan["phases"]:
        phase["workflow"] = "spec"
        # a document: nothing here for a command to decide (a listed host_test would be run)
        phase["acceptance"] = [{"id": item["id"], "statement": item["statement"],
                                "verify": {"kind": "reviewer_check", "description": "Read it"}}
                               for item in phase["acceptance"]]
    gid = bg.create_goal(project, "Write the specification")["id"]
    bg.import_goal_plan(project, gid, plan, 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, adapter="fake", spawn=False)
    done = drive_goal(bg, run["id"])
    assert done["reason"] == "FINAL_ACCEPTANCE_NEEDED", done
    assert [phase["state"] for phase in done["phases"]] == ["PASSED", "PASSED"]       # neither stage stopped
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-next h2')?.textContent.includes('需要你決定')")
        assert page.eval("return document.querySelector('.goal-next .btn.primary').textContent.includes('驗收');")
        page.eval("document.querySelector('.goal-next .btn.primary').click();")
        page.wait_for("document.getElementById('modal-overlay')")
    finally:
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_work_can_be_deleted_from_the_list_and_from_its_page_and_working_work_is_stopped_first(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)

    def made(title, *, stop):
        gid = bg.create_goal(project, title)["id"]
        bg.import_goal_plan(project, gid, plan_dict(command, phases=2), 0)
        saved = bg.get_goal(project, gid)["plan"]
        bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
        run = bg.start_goal_run(project, gid, adapter="fake", spawn=False)
        bg.step_goal_run(run["id"])
        if stop:
            bg.cancel_goal_run(project, run["id"], "no longer wanted")
        return gid, run["id"]

    stopped, _ = made("Stopped work", stop=True)
    working, working_run = made("Working work", stop=False)
    page = open_page(env, f"#/p/{project}/tasks")
    try:
        page.wait_for(f"document.querySelector('[data-key=\"goal:{working}\"]')")
        assert page.eval(f"return 'active' in document.querySelector('[data-key=\"goal:{working}\"] [data-delete-goal]').dataset;")
        page.eval(f"document.querySelector('[data-key=\"goal:{stopped}\"] [data-delete-goal]').click();")
        page.wait_for("document.querySelector('#modal-overlay h2')?.textContent.includes('刪除')")
        page.eval("document.getElementById('modal-confirm').click();")
        page.wait_for(f"!document.querySelector('[data-key=\"goal:{stopped}\"]')")
        assert stopped not in [g["id"] for g in bg.list_goals(project)]
        # the working one: its page has the button too, and the dialog says it is stopped first
        page.eval(f"location.hash = '#/p/{project}/tasks/{working}'; return 1;")
        page.wait_for("document.getElementById('goal-delete')")
        page.eval("document.getElementById('goal-delete').click();")
        page.wait_for("document.querySelector('#modal-overlay')?.textContent.includes('會先永久停止')")
        page.eval("document.getElementById('modal-confirm').click();")
        page.wait_for(f"location.hash === '#/p/{project}/tasks'")
        assert working not in [g["id"] for g in bg.list_goals(project)]
        assert bg.get_goal_run(project, working_run)["status"] == "CANCELLED"
    finally:
        page.close()


def test_projects_are_put_in_groups_shown_as_cards_or_a_list(env):
    bg = env["bg"]
    bg.save_project_groups([])
    # "#/" is also what the console shows first: arriving from another page draws it once, not twice
    page = open_page(env, "#/settings")
    page.wait_for("document.getElementById('connect-name') || document.querySelector('.content h1')")
    page.eval("location.hash = '#/'; return 1;")
    try:
        page.wait_for("document.getElementById('btn-new-group')")
        page.eval("document.getElementById('btn-new-group').click();")
        page.eval("document.getElementById('group-name').value = '工作';"
                  " document.querySelector('.group-picks input[value=\"demo\"]').click();"
                  " document.getElementById('modal-confirm').click();")
        page.wait_for("document.querySelector('.project-card footer h2')?.textContent === '工作'")
        assert bg.project_groups() == [{"name": "工作", "projects": ["demo"]}]
        # something waiting lights the project, without reloading the page
        goal = bg.create_goal("demo", "light me up")["id"]
        page.wait_for("document.querySelector('[data-project=\"demo\"] .project-light.is-waiting')")
        bg.delete_goal("demo", goal)
        page.eval("document.querySelector('[data-view=\"list\"]').click();")
        page.wait_for("document.querySelector('.project-group-head h2')?.textContent === '工作'")
        # dragged onto "not in a group" it leaves the group, and dragged back it returns
        drag = ("const dt = new DataTransfer(); const row = document.querySelector('[data-project=\"demo\"]');"
                " const to = document.querySelector('[data-group=\"%s\"]');"
                " for (const [node, type] of [[row, 'dragstart'], [to, 'dragover'], [to, 'drop']])"
                " node.dispatchEvent(new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: dt }));")
        for target, members in (("-1", []), ("0", ["demo"])):
            page.eval(drag % target)
            page.wait_for(f"document.querySelector('[data-group=\"{target}\"] [data-project=\"demo\"]')")
            deadline = time.monotonic() + PATIENCE
            while bg.project_groups()[0]["projects"] != members and time.monotonic() < deadline:
                time.sleep(0.1)
            assert bg.project_groups() == [{"name": "工作", "projects": members}]
        page.eval("document.querySelector('[data-edit-group]').click();")
        page.eval("const b = document.getElementById('group-remove'); b.click(); b.click();")
        page.wait_for("!document.querySelector('#modal-overlay') && !document.querySelector('[data-edit-group]')")
        assert bg.project_groups() == []
    finally:
        bg.save_project_groups([])
        page.close()


def test_a_run_nobody_is_working_on_says_so_and_a_chatgpt_handoff_shows_where_it_is_in_the_stage(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    gid = bg.create_goal(project, "Hand-offs")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=2), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.save_goal_role_settings(project, gid, {"roles": {"RD": "chatgpt"}})
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    run = bg.start_goal_run(project, gid, adapter="fake", spawn=False, allow_chatgpt=True)
    bg.step_goal_run(run["id"])
    # the worker that was on it died: its execution is gone and nothing else is running
    bg.store.execute("UPDATE agent_executions SET status='CANCELLED' WHERE status IN ('QUEUED','RUNNING')")
    monkeypatch.setattr(CCCMCP, "goal_stall_seconds", 0, raising=False)
    monkeypatch.setattr(CCCMCP, "phase_stall_seconds", 0, raising=False)
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        # nobody is working on it: the top card says so instead of "working", and offers the way on
        page.wait_for("document.querySelector('.goal-next h2')?.textContent.includes('沒有任何東西在執行')")
        assert page.eval("return document.querySelector('.goal-next-state').textContent.includes('停住');")
        assert page.eval("return document.querySelector('.goal-next .btn.primary').textContent.includes('只查看狀態');")
        assert page.eval("return document.querySelector('.goal-next [data-next-click*=recover]').textContent.includes('從上次進度繼續');")
        assert not page.eval("return document.querySelector('.goal-next time[data-since]');")
        # the developer's turn is ChatGPT's: the card names the step and shows the team with where it is
        phase = bg.get_goal_run(project, run["id"])["phases"][0]
        bg.store.execute("UPDATE goal_phase_runs SET status='NEEDS_HUMAN',reason='CHATGPT_HANDOFF',detail=? WHERE id=?",
                         (json.dumps({"execution_id": "EXEC-x", "role": "RD"}), phase["phase_run_id"]))
        bg.store.execute("UPDATE goal_runs SET status='WAITING_USER',reason='CHATGPT_HANDOFF' WHERE id=?", (run["id"],))
        page.wait_for("document.querySelector('.goal-next h2')?.textContent.includes('ChatGPT')")
        assert "開發者" in page.eval("return document.querySelector('.goal-next h2').textContent;")
        members = page.eval("return [...document.querySelectorAll('.goal-next-team li')].map((li) => li.textContent);")
        assert len(members) >= 4 and any("ChatGPT" in member for member in members), members
        assert page.eval("return document.querySelector('.goal-next-team li.is-now').textContent.includes('開發者');")
    finally:
        bg.store.execute("UPDATE goal_runs SET status='RUNNING' WHERE id=?", (run["id"],))
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_a_reviewers_verdict_is_shown_with_its_findings_and_the_team_can_be_let_to_fix_it(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["fail"])
    bg.configure_test_command(project, command)
    plan = plan_dict(command, phases=2)
    for phase in plan["phases"]:
        phase["workflow"] = "spec"
        # a document: nothing here for a command to decide (a listed host_test would be run)
        phase["acceptance"] = [{"id": item["id"], "statement": item["statement"],
                                "verify": {"kind": "reviewer_check", "description": "Read it"}}
                               for item in phase["acceptance"]]
    gid = bg.create_goal(project, "Reviewer asks for changes")["id"]
    bg.import_goal_plan(project, gid, plan, 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, adapter="fake", fake_scenario="SR:revision,success", spawn=False)
    with monkeypatch.context() as old_build:
        old_build.setattr(CCCMCP, "_classify", staticmethod(lambda test, detail, document=False: "host_test_not_run"))
        assert drive_goal(bg, run["id"])["reason"] == "PHASE_NEEDS_PERSON"
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-next h2')?.textContent.includes('要求修改')")
        text = page.eval("return document.querySelector('.goal-next').textContent;")
        assert "Scripted blocking problem" in text and "環境" not in text      # the reviewer's own words, no false cause
        labels = page.eval("return [...document.querySelectorAll('.goal-next .btn')].map((b) => b.textContent);")
        assert any("讓團隊自己修" in label for label in labels) and any("補充我的指示" in label for label in labels), labels
        page.eval("[...document.querySelectorAll('.goal-next .btn')].find((b) => b.textContent.includes('讓團隊自己修')).click();")
        page.wait_for("!document.querySelector('.goal-next h2')?.textContent.includes('要求修改')")
    finally:
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_a_role_that_flagged_something_is_named_with_its_words_and_can_be_answered(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    gid = bg.create_goal(project, "Flagged by a role")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=2), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, adapter="fake", spawn=False)
    bg.step_goal_run(run["id"])
    detail = {"message": "A phase stopped and needs a person.", "phase_id": "P1", "phase_reason": "TASK_NEEDS_DECISION",
              "asked_role": "SD", "said": "The requirement text is cut off at line 347",
              "risks": ["Section 8.1 was never received"], "next_action": "1. Please send the missing section",
              "done": ["Wrote a draft design"]}
    bg.store.execute("UPDATE goal_runs SET status='WAITING_USER',reason='PHASE_NEEDS_PERSON',detail=? WHERE id=?",
                     (json.dumps(detail), run["id"]))
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-next h2')?.textContent.includes('提出了')")
        # how far it got, what is missing and what it asks for are all readable on the card itself
        report = page.eval("return document.querySelector('.goal-next-report').textContent;")
        for words in ("line 347", "Section 8.1 was never received", "Please send the missing section", "還缺什麼"):
            assert words in report, (words, report)
        labels = page.eval("return [...document.querySelectorAll('.goal-next .btn')].map((b) => b.textContent);")
        assert any("回覆" in label for label in labels) and any("假設" in label for label in labels), labels
        # What each button will do is written out, and the machine's tags are said in words.
        assert "按了會怎樣" in page.eval("return document.querySelector('.goal-next-effects').textContent;")
        assert "[major]" not in report and "[blocker]" not in report, report
        assert page.eval("return !document.querySelector('.goalrun-handoff');")     # no stale ChatGPT card
        page.eval("document.querySelector('.goal-next .btn.primary').click();")
        page.wait_for("document.querySelector('#modal-overlay h2')?.textContent.includes('回覆')")
        said = page.eval("return document.querySelector('#modal-overlay .body, .modal .body').textContent;")
        assert "假設" in said and "Please send the missing section" in said, said   # still in view while answering
        # the answer is written in sentences: a roomy box, not a one-line field
        box = page.eval("const b = document.querySelector('#modal-overlay #mf-0').getBoundingClientRect();"
                        "return [document.querySelector('#modal-overlay #mf-0').tagName, b.width, b.height];")
        assert box[0] == "TEXTAREA" and box[1] > 450 and box[2] >= 140, box
        shot = __import__("os").environ.get("CCC_SHOT")
        if shot:
            open(shot, "wb").write(__import__("base64").b64decode(page.send("Page.captureScreenshot")["data"]))
        # a developer that says "not done" can also be taken as it is, straight to test and review
        bg.store.execute("UPDATE goal_runs SET detail=? WHERE id=?",
                         (json.dumps({**detail, "asked_role": "RD"}), run["id"]))
        page.reload()
        page.wait_for("[...document.querySelectorAll('.goal-next .btn')].some((b) => b.textContent.includes('只測寫好的'))")
        page.eval("[...document.querySelectorAll('.goal-next .btn')].find((b) => b.textContent.includes('只測寫好的')).click();")
        page.wait_for("document.querySelector('#modal-overlay h2')?.textContent.includes('只測寫好的')")
        said = page.eval("return document.querySelector('#modal-overlay .body, .modal .body').textContent;")
        assert "最後仍由你驗收" in said and "Section 8.1 was never received" in said, said
        # the analyst asking before it plans: the questions are on the card, with both ways on
        bg.store.execute("UPDATE goal_runs SET detail=? WHERE id=?", (json.dumps(
            {**detail, "phase_reason": "PLAN_REVIEW_NEEDED", "asked_role": "SA"}), run["id"]))
        page.reload()
        page.wait_for("document.querySelector('.goal-next h2')?.textContent.includes('才能規劃')")
        assert "Please send the missing section" in page.eval(
            "return document.querySelector('.goal-next-report').textContent;")
        labels = page.eval("return [...document.querySelectorAll('.goal-next .btn')].map((b) => b.textContent);")
        assert any("回覆" in label for label in labels) and any("不回答" in label for label in labels), labels
        page.eval("document.querySelector('.goal-next .btn.quiet').click();")
        page.wait_for("document.querySelector('#modal-overlay h2')?.textContent.includes('不回答')")
        page.eval("document.getElementById('modal-cancel').click();")
        # tests that did not pass: one press lets the team work it out, nothing to type and no permission
        bg.store.execute("UPDATE goal_runs SET detail=? WHERE id=?", (json.dumps(
            {**detail, "phase_reason": "PM_NEEDS_HUMAN", "failing_lines": ["--- FAIL: TestX (0.00s)"]}), run["id"]))
        page.reload()
        page.wait_for("document.querySelector('.goal-next .btn.primary')?.textContent === '讓團隊自己修'")
        labels = page.eval("return [...document.querySelectorAll('.goal-next .btn')].map((b) => b.textContent);")
        assert not any("測試寫錯了" in label for label in labels), labels
        assert "TestX" in page.eval("return document.querySelector('.goal-next').textContent;")
        # which AI does the work can be changed from the same card
        page.eval("[...document.querySelectorAll('.goal-next .btn')].find((b) => b.textContent.includes('更換 AI 工具')).click();")
        page.wait_for("document.querySelector('.auto-row [data-field=tool]') && !document.getElementById('modal-confirm').disabled")
        page.eval("const all = document.querySelector('[data-every]'); all.value = 'chatgpt';"
                  "all.dispatchEvent(new Event('change', {bubbles: true}));")
        picked = page.eval("return [...document.querySelectorAll('.auto-row [data-field=tool]')].map((s) => s.value);")
        assert picked and set(picked) == {"chatgpt"}, picked
        assert page.eval("return !document.querySelector('input[name=auto-scope]');")
    finally:
        bg.store.execute("UPDATE goal_runs SET status='RUNNING' WHERE id=?", (run["id"],))
        bg.cancel_goal_run(project, run["id"])
        page.close()


@pytest.mark.parametrize("route", ["reply", "approve", "choice"])
def test_a_rejection_before_development_is_answered_in_the_same_phase(env, tmp_path, monkeypatch, route):
    from ccc_mcp.adapters.agents.fake import FakeAgentAdapter

    queued = []
    if route != "reply":
        monkeypatch.delenv("CCC_MCP_ASK_BEFORE_DECIDING")
        monkeypatch.setattr(CCCMCP, "spawn_planning_worker", lambda self, key: queued.append(key))
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    plan = plan_dict(command, phases=1)
    plan["phases"][0]["workflow"] = "full"
    plan["decisions_needed"] = [{"question": "Old question", "options": ["One", "Two"]}]
    gid = bg.create_goal(project, "Answer the reviewer")["id"]
    bg.import_goal_plan(project, gid, plan, 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, adapter="fake", fake_scenario="AR:reject", spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "PRE_IMPLEMENTATION_REVIEW"

    if route != "reply":
        def proposal(self, package, *args):
            plan = package["content"]["base_plan"]
            plan.pop("budget")
            plan.pop("schema_version")
            plan["phases"][0]["scope"] = "Keep both formats"
            if route == "choice" and len(queued) == 1:
                plan["decisions_needed"].append({"question": "Which format?", "options": ["CSV", "JSON"]})
            elif len(queued) == 2:
                plan["phases"][0]["scope"] = "Keep JSON"
            return {"message": "Keep both formats", "plan": plan}

        monkeypatch.setattr(FakeAgentAdapter, "run", proposal)
        bg.execute_planning_run(queued[0])
        assert bg._run_by_id(queued[0])["status"] == "SUCCEEDED", bg._run_by_id(queued[0])["error"]
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.design-question textarea')")
        if route == "choice":
            assert page.eval("return document.querySelector('.design-question legend').textContent === 'Which format?';")
            page.eval("document.querySelectorAll('.design-question input')[1].click();"
                      "document.querySelector('.design-question button').click();")
            page.wait_for("document.querySelector('#goal-stop-plan')")
            assert len(queued) == 2 and "JSON" in bg._run_by_id(queued[-1])["request"]
            bg.execute_planning_run(queued[-1])
            assert bg._run_by_id(queued[-1])["status"] == "SUCCEEDED", bg._run_by_id(queued[-1])["error"]
            page.wait_for("document.querySelector('.design-question input:checked')?.value === 'approve'")
            current = bg.get_goal(project, gid)["plan"]["plan"]
            assert current["phases"][0]["scope"] == "Keep JSON" and not current["decisions_needed"]
            return
        if route == "approve":
            page.eval("document.querySelector('.design-question button').click();")
            page.wait_for("document.getElementById('mf-0')")
            page.eval(f"document.getElementById('mf-0').value = 'APPROVE {gid} v2';"
                      "document.getElementById('modal-confirm').click();")
            page.wait_for("!document.getElementById('modal-overlay') && !document.querySelector('.design-question')")
            assert bg._goal_run(run["id"])["status"] == "RUNNING"
            return
        assert page.eval("return document.querySelector('.goal-next h2').textContent.includes('審查');")
        page.eval("const a = document.querySelector('.design-question textarea');"
                  "a.value = 'Keep the installer, add a read-only probe'; a.dispatchEvent(new Event('input'));")
        assert page.eval("return document.querySelector('.design-question input:checked').value === 'custom';")
        page.eval("document.querySelector('.design-question .btn.primary').click();")
        page.wait_for("!document.querySelector('.design-question')")
        run_now = drive_goal(bg, run["id"])
        task_id = run_now["phases"][0]["task_id"]
        roles = [row["role"] for row in bg.store.all(
            "SELECT role FROM agent_executions WHERE task_id=? ORDER BY created", (task_id,))]
        # sent back twice by itself before it asked the person, then once more with the person's reply
        assert roles == ["SA", "SD", "AR", "SD", "AR", "SD", "AR", "SD", "AR"], roles
        assert run_now["reason"] == "PRE_IMPLEMENTATION_REVIEW"
        redo = bg.store.one("SELECT instruction FROM agent_executions WHERE task_id=? AND role='SD' "
                            "ORDER BY created DESC", (task_id,))["instruction"]
        assert "read-only probe" in redo
    finally:
        bg.cancel_goal_run(project, run["id"])           # one goal at a time works on the project
        page.close()


def test_asking_for_a_revised_plan_shows_what_happens_next_at_every_step(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    plan = plan_dict(command, phases=1)
    plan["phases"][0]["workflow"] = "full"
    gid = bg.create_goal(project, "Revise after the review gate")["id"]
    bg.import_goal_plan(project, gid, plan, 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, adapter="fake", fake_scenario="AR:reject", spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "PRE_IMPLEMENTATION_REVIEW"

    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('[data-grun-act=revise]')")
        # One question with a recommended answer. Nothing is sent until the user confirms.
        assert page.eval("return document.querySelector('.design-question input:checked')?.value === 'revise' "
                         "&& !document.querySelector('#goal-stop-plan');")
        # asking ends the open stage for good, and the dialog says so before anything happens
        page.eval("document.querySelector('.design-question .btn.primary').click();")
        page.wait_for("document.querySelector('#modal-overlay .body')?.textContent.includes('無法復原')")
        page.eval("document.getElementById('modal-cancel').click();")
        planned = bg.draft_goal_revision(project, run["id"], fake_scenario="phases:2", spawn=False)
        # planning: the page says so, offers to stop it and no longer tells the person to ask again
        page.wait_for("document.querySelector('.goal-revision-card #goal-stop-plan') && document.querySelector('.goal-run')")
        assert page.eval("return !document.querySelector('[data-grun-act=revise]');")
        assert "請要求修訂計畫" not in page.eval("return document.querySelector('.goal-run').textContent;")
        # the running box stays in view while the page is scrolled, and shows a clock that moves
        assert page.eval("return getComputedStyle(document.querySelector('.goal-next')).position === 'sticky';")
        first = page.eval("return document.querySelector('.goal-next time[data-since]').textContent;")
        assert first.endswith('秒')
        page.wait_for(f"document.querySelector('.goal-next time[data-since]').textContent !== {first!r}", timeout=5)
        assert page.eval("return [...document.querySelectorAll('.goalrun-phases .pill')].some((el) => el.textContent.includes('等待計畫修訂'));")
        # the Delivery PM's draft reuses P1, a phase that already ran: the page says so, up front, and
        # offers no approve and no resume for a plan this run cannot use
        bg.execute_planning_run(planned["id"])
        page.wait_for("document.querySelector('.goal-next')?.textContent.includes('無法接續')")
        assert page.eval("return !document.querySelector('#goal-approve') && "
                         "document.querySelector('.goal-next [data-next-click]')?.textContent.includes('再請');")
        assert page.eval("return !document.querySelector('[data-grun-act=resume]');")
        # the stop recorded before the new plan (here: waiting for acceptance) must not come back as a dead button
        bg.store.execute("UPDATE goal_runs SET reason='PHASE_AWAITING_ACCEPTANCE' WHERE id=?", (run["id"],))
        page.reload()
        page.wait_for("document.querySelector('.goal-next')?.textContent.includes('無法接續')")
        assert page.eval("return document.querySelector('.goal-next').textContent.includes('交付協調者的說明') "
                         "&& !document.querySelector('.goal-next [data-next-click*=accept]');")
        # a plan that gives the work a new phase id is the way on: read it, approve it here, then resume
        fixed = plan_dict(command, phases=1)
        fixed["phases"][0].update(id="P9", title="Phase 9")
        fixed["phases"][0]["workflow"] = "full"
        bg.import_goal_plan(project, gid, fixed, bg.get_goal(project, gid)["current_version"])
        page.wait_for("document.querySelector('.goal-next #goal-approve')")
        version = bg.get_goal(project, gid)["current_version"]
        # a draft can be talked about before it is approved, and the stage's conversation is one click away
        page.eval("[...document.querySelectorAll('.goal-next .btn')].find((b) => b.textContent.includes('繼續討論')).click();")
        page.wait_for("document.querySelector('#modal-overlay h2')?.textContent.includes('繼續討論')")
        assert page.eval("return document.getElementById('mf-0').tagName;") == "TEXTAREA"
        page.eval("document.getElementById('modal-confirm').click();")
        page.wait_for("document.querySelector('#modal-overlay .modal-error:not([hidden])')?.textContent.includes('請先寫下')")
        page.eval("document.getElementById('modal-cancel').click();")
        assert page.eval("return document.querySelector('.goal-next-talk').getAttribute('href');") == (
            f"#/p/{project}/tasks/{gid}-P1")
        assert page.eval(f"return !!document.querySelector('.goalrun-phases a[href=\"#/p/{project}/tasks/{gid}-P1\"]');")
        page.eval(f"document.getElementById('goal-approve').click();"
                  f"document.getElementById('mf-0').value = 'APPROVE {gid} v{version}';"
                  "document.getElementById('modal-confirm').click();")
        page.wait_for("document.querySelector('.goal-next [data-next-click]')?.textContent.includes('恢復執行')")
        # the page says, in words, that nothing is running yet
        assert page.eval("return document.querySelector('.goal-next-state').textContent.includes('沒有在執行');")
        # Resume under the approved new plan continues the run; it must not offer to send anything back
        page.eval("document.querySelector('.goal-next [data-next-click]').click();")
        page.wait_for("document.querySelector('#modal-overlay h2')?.textContent === '恢復執行'")
        assert page.eval("return !document.getElementById('modal-confirm').textContent.includes('退回');")
        page.eval("document.getElementById('modal-confirm').click();")
        page.wait_for("!document.getElementById('modal-overlay') && "
                      "document.querySelector('.goal-next-state')?.classList.contains('is-running')")
        assert page.eval("return document.querySelector('.goal-next-state').textContent.includes('執行中');")
    finally:
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_chat_does_not_snatch_the_scroll_position_and_a_lost_connection_repeats_nothing(env, monkeypatch):
    from test_task_handoff import report

    bg = env["bg"]
    # Corrections are available only once someone has submitted a result.
    bg.authorize_project_web("demo", "demo")
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    task = bg.create_task("demo", "Fix the rounding bug in totals")["id"]
    execution = bg.dispatch_agent("demo", task, "codex", "SA", bg.latest("demo")["version"], "Analyze", adapter="fake")
    bg.finish_execution(execution["execution_id"], report=report(document="Check totals"))
    for i in range(30):
        bg.add_task_message("demo", task, f"early {i}: " + "lorem ipsum " * 12, pause=False)
    page = open_page(env, f"#/p/demo/tasks/{task}")
    page.wait_for("document.querySelectorAll('.conversation-feed > *').length >= 30")
    token = mark(page)
    page.eval("document.getElementById('task-message').focus(); return 1;")
    page.key("my correction")
    page.eval("const f = document.querySelector('.conversation-feed'); "
              "f.scrollTop = Math.floor((f.scrollHeight - f.clientHeight) / 2); return 1;")
    before = page.eval("return document.querySelector('.conversation-feed').scrollTop;")
    assert before > 100

    bg.add_task_message("demo", task, "arrived while reading", pause=False)
    page.wait_for("document.querySelector('.conversation-feed').textContent.includes('arrived while reading')")
    assert abs(page.eval("return document.querySelector('.conversation-feed').scrollTop;") - before) < 3
    assert page.eval("return !!document.querySelector('.feed-new-hint');") is True   # a hint, not a jump
    assert caret(page, "#task-message")[0] == "my correction"

    # the connection drops, messages keep arriving, then it comes back
    page.eval("window.__fetch = window.fetch; window.fetch = () => Promise.reject(new TypeError('offline')); return 1;")
    bg.add_task_message("demo", task, "during the outage", pause=False)
    page.wait_for("document.getElementById('live-offline')", timeout=30)
    assert "arrived while reading" in page.eval("return document.querySelector('.conversation-feed').textContent;")
    page.eval("window.fetch = window.__fetch; return 1;")
    page.wait_for("document.querySelector('.conversation-feed').textContent.includes('during the outage')", 40)
    page.wait_for("!document.getElementById('live-offline')")

    text = page.eval("return document.querySelector('.conversation-feed').textContent;")
    for phrase in ("arrived while reading", "during the outage"):
        assert text.count(phrase) == 1, phrase                 # nothing shown twice after reconnecting
    assert not_reloaded(page, token)
    page.close()


def test_two_tabs_see_the_same_state_and_an_outdated_action_is_refused_cleanly(env):
    bg = env["bg"]
    goal = bg.start_goal_work("demo", "Add rate limiting to the public API with tests", title="Rate limit",
                              plan=good_plan(1))
    a = open_page(env, "#/p/demo/tasks/%s" % goal["id"])
    b = open_page(env, "#/p/demo/tasks")
    a.wait_for("document.getElementById('goal-approve')")
    b.wait_for("document.querySelector('[data-key=\"goal:%s\"]')" % goal["id"])

    # tab B renames it through the console's own API; tab A shows the new name without a reload
    token = mark(a)
    b.eval("const r = await fetch('/api/projects/demo/goals/%s/rename', {method: 'POST', "
           "headers: {'X-CCC-UI-Token': '%s', 'Content-Type': 'application/json'}, "
           "body: JSON.stringify({title: 'Rate limit v2'})}); return r.status;" % (goal["id"], TOKEN))
    a.wait_for("document.querySelector('h1').textContent.includes('Rate limit v2')")
    assert not_reloaded(a, token)

    # tab A goes stale (its reads are held), the plan changes elsewhere, and A then tries to approve v1
    a.eval("window.__fetch = window.fetch; window.fetch = (u, o) => (!o || !o.method || o.method === 'GET') "
           "? new Promise((resolve, reject) => o.signal.addEventListener('abort', () => reject(o.signal.reason), {once: true})) "
           ": window.__fetch(u, o); return 1;")
    bg.plan_goal_work("demo", goal["id"], plan=good_plan(2), change_request="two phases")
    a.eval("document.getElementById('goal-approve').click(); return 1;")
    a.wait_for("document.getElementById('mf-0')")
    a.eval("document.getElementById('mf-0').focus(); return 1;")
    a.key("APPROVE %s v1" % goal["id"])
    a.eval("document.getElementById('modal-confirm').click(); return 1;")
    a.wait_for("document.querySelector('.modal-error:not([hidden])')")
    locale = a.eval("return document.documentElement.lang;")
    message = a.eval("return document.querySelector('.modal-error').textContent;")
    assert ("此計畫已不是最新版本" if locale == "zh-TW" else "no longer the current plan") in message
    assert bg.get_goal("demo", goal["id"])["approval"] is None          # nothing was approved

    a.eval("window.fetch = window.__fetch; return 1;")
    a.wait_for("document.querySelector('details.goal-versions summary').textContent.includes('(2)')", 25)
    assert not_reloaded(a, token)
    a.close()
    b.close()


def test_projects_and_settings_pages_obey_the_same_rule(env):
    bg = env["bg"]
    bg.configure_test_command("demo", None)       # the test types into an empty field, whatever ran before it
    page = open_page(env, "#/")
    page.wait_for("document.querySelector('.project-row')")
    token = mark(page)
    other = env["repos"] / "second"
    other.mkdir()
    subprocess.run(["git", "-C", str(other), "init", "-q"], check=True, capture_output=True)
    bg.register_project(other, "second", "added in the background")
    page.wait_for("[...document.querySelectorAll('.project-row-name')].some(e => e.textContent === 'second')", 20)
    assert not_reloaded(page, token)

    page.eval("location.hash = '#/settings'; return 1;")
    page.wait_for("document.getElementById('connect-name') || document.getElementById('btn-disconnect')")
    token = mark(page)
    page.eval("const e = document.getElementById('connect-name'); if (e) e.focus(); return 1;")
    page.key("Work profile")
    time.sleep(5)                                     # two polls of the connection status go by
    assert not_reloaded(page, token)
    assert caret(page, "#connect-name")[0] == "Work profile"

    page.eval("location.hash = '#/p/demo/overview'; return 1;")
    page.wait_for("document.getElementById('runtime-version')")
    page.eval("document.querySelector('#team-settings > summary').click()")
    assert page.eval("return !document.getElementById('test-command')")
    token = mark(page)
    assert page.eval("return !document.querySelector('#save-test-command')")
    page.eval("const lang=document.getElementById('runtime-language'); lang.value='python'; "
              "lang.dispatchEvent(new Event('change')); const e=document.getElementById('runtime-version'); "
              "e.value=''; e.focus();")
    page.key("3.12")
    bg.start_goal_work("demo", "An unrelated background change to the project", title="Noise")
    time.sleep(3.5)
    assert not_reloaded(page, token)
    assert caret(page, "#runtime-version")[0] == "3.12"
    page.close()


def test_team_editor_in_traditional_chinese_keeps_drafts_and_saves_one_request(env):
    import base64
    import os
    from pathlib import Path

    page = open_page(env, "#/p/demo/overview")

    def set_value(selector, value):
        page.eval(
            "const el = document.querySelector(%r); el.value = %r;"
            " el.dispatchEvent(new Event('input', {bubbles: true}));"
            " el.dispatchEvent(new Event('change', {bubbles: true}));" % (selector, value))

    def click(selector):
        page.eval("document.querySelector(%r).click();" % selector)

    folder = os.environ.get("CCC_TEAM_EVIDENCE")

    def screenshot(name):
        if folder:
            data = page.send("Page.captureScreenshot", format="png")["data"]
            Path(folder, name).write_bytes(base64.b64decode(data))

    page.wait_for("document.querySelector('#team-workflow')")
    page.eval("window.__oldTeam = document.querySelector('#team-card');")
    set_value("#ui-locale", "zh-TW")
    page.wait_for("!window.__oldTeam.isConnected && document.querySelector('#team-card h2')?.textContent === 'AI 團隊與工作流'")
    click("#team-settings > summary")
    token = mark(page)
    page.eval("window.__posts = []; const send = fetch; window.fetch = (url, options) => {"
              "if (options?.method === 'POST') window.__posts.push(url); return send(url, options); };")
    click("#team-new-role")
    set_value("#role-name", "規格把關員")
    set_value("#role-base", "SR")
    set_value("#role-text", "檢查需求是否可以驗收。")
    click("#modal-confirm")
    page.wait_for("!document.querySelector('#modal-overlay') || document.querySelector('.team-dialog-error:not([hidden])')")
    assert page.eval("return document.querySelector('.team-dialog-error:not([hidden])')?.textContent ?? null;") is None
    assert page.eval("return document.querySelector('#team-dirty').textContent;") == "角色已儲存。"
    click("#team-new-workflow")
    set_value("#wf-name", "規格驗收團隊")
    while page.eval("return document.querySelectorAll('#wf-steps li').length;") < 5:
        click("#wf-add")
    for index, role in enumerate(["SA", "SD", "RD", "REVIEW", "SR"]):
        set_value(f'#wf-steps [data-i="{index}"] select', role)
    click('#wf-steps [data-i="4"] [data-up]')
    click("#modal-confirm")
    page.wait_for("!document.querySelector('#modal-overlay') && document.querySelectorAll('.team-step').length === 5")
    assert page.eval("return [...document.querySelectorAll('.team-step-name strong')].map(e => e.textContent.trim());") == [
        "分析師", "設計師", "開發者", "規格審查員", "程式碼審查員",
    ]
    click("#team-edit-workflow")
    role_id = env["bg"].custom_role_directory("demo")[-1]["id"]
    set_value('#wf-steps [data-i="3"] select', role_id)
    screenshot("team-workflow-editor-zh.png")
    click("#modal-confirm")
    page.wait_for("document.querySelector('.team-step [data-edit-role]')")
    click(".team-step [data-edit-role]")
    page.wait_for("document.querySelector('#role-text')")
    assert page.eval("return document.querySelector('#role-text').value;") == "檢查需求是否可以驗收。"
    set_value("#role-text", "確認每條需求都有具體驗收證據。")
    screenshot("team-role-editor-zh.png")
    click("#modal-confirm")
    page.wait_for("!document.querySelector('#modal-overlay')")
    set_value('[data-step="1"] [data-field=provider]', "codex")
    set_value('[data-step="2"] [data-field=provider]', "codex")
    click('[data-step="1"] [data-more]')
    page.eval("const input = document.querySelector('[data-step=\"1\"] [data-field=model]');"
              "input.value = ''; input.focus(); input.scrollIntoView({block: 'center'});")
    page.key("team-model")
    scroll = page.eval("return document.querySelector('#sheet').scrollTop;")
    env["bg"].start_goal_work("demo", "Team editor background activity", title="背景工作")
    time.sleep(3.5)
    assert page.eval("return document.querySelector('#sheet').scrollTop;") == scroll
    assert caret(page, '[data-step="1"] [data-field=model]') == ["team-model", 10, 10, True]
    assert page.eval("const h = document.querySelector('#team-locked-hint');"
                     "return [document.querySelector('#team-new-workflow').disabled, h.hidden, h.textContent.includes('儲存')];") == [True, False, True]
    click("#team-save")
    page.wait_for("document.querySelector('#team-dirty')?.textContent === '團隊設定已儲存。'")
    assert page.eval("return document.querySelector('#team-locked-hint').hidden;") is True
    assert page.eval("return window.__posts.filter(p => p.endsWith('/config/team')).length;") == 1
    assert not_reloaded(page, token)
    page.eval("document.querySelector('#team-card').scrollIntoView({block: 'start'});")
    screenshot("team-custom-zh.png")

    reopened = open_page(env, "#/p/demo/overview")
    reopened.wait_for("document.querySelector('.team-step [data-edit-role]')")
    assert reopened.eval("return document.querySelector('[data-step=\"1\"] [data-field=model]').value;") == "team-model"
    assert reopened.eval("return document.querySelector('[data-step=\"1\"] [data-field=provider]').value;") == "codex"
    reopened.close()
    stale = open_page(env, "#/p/demo/overview")
    stale.wait_for("document.querySelector('#team-workflow')")
    set_value("#team-workflow", "content")
    assert page.eval("return [...document.querySelectorAll('.team-step-name strong')].map(e => e.textContent.trim());") == [
        "個人助理", "研究員", "撰稿人", "編輯", "事實查核員",
    ]
    assert page.eval("return document.activeElement.id;") == "team-workflow"
    click("#team-save")
    page.wait_for("document.querySelector('#team-dirty')?.textContent === '團隊設定已儲存。'")
    page.eval("document.querySelector('#team-card').scrollIntoView({block: 'start'});")
    screenshot("team-content-zh.png")

    stale.eval("const flow = document.querySelector('#team-workflow'); flow.value = 'standard';"
               "flow.dispatchEvent(new Event('change', {bubbles: true}));")
    stale.eval("document.querySelector('#team-save').click();")
    stale.wait_for("document.querySelector('#team-dirty')?.textContent.includes('另一個工作階段')")
    assert stale.eval("return document.querySelector('#team-workflow').value;") == "standard"
    stale.eval("document.querySelector('#team-discard').click();")
    stale.wait_for("document.querySelector('#team-workflow')?.value === 'content'")
    stale.close()

    saved_flow = env["bg"].workflow_catalog("demo")["workflows"][-1]["id"]
    set_value("#team-workflow", saved_flow)
    click("#team-save")
    page.wait_for("!document.querySelector('#team-delete-workflow')?.disabled")
    click("#team-delete-workflow")
    click("#modal-confirm")
    page.wait_for("!document.querySelector('#modal-overlay') && document.querySelector('#team-workflow')?.value === 'classic'")
    assert not_reloaded(page, token)
    page.close()


def test_traditional_chinese_main_pages_and_imported_role_confirmation(env):
    bg = env["bg"]
    source = env["repos"] / "team-source"
    target = env["repos"] / "team-import"
    source.mkdir()
    target.mkdir()
    for root in (source, target):
        subprocess.run(["git", "-C", str(root), "init", "-q"], check=True, capture_output=True)
    source_service = CCCMCP(env["repos"] / "team-source-home")
    source_service.register_project(source, "team-source", "匯入測試")
    source_service.create_custom_role("team-source", "文字校訂", "ED",
                                      prompt={"mode": "freeform", "freeform": "核對具體用字與標點。"})
    imported = bg.import_project_bundle(source_service.export_project_bundle("team-source"), target)
    project = imported["project_id"]
    goal = bg.start_goal_work(project, "整理一份文字規範", title="文字規範", plan=good_plan(1))
    page = open_page(env, "#/")
    page.wait_for("document.querySelector('.project-row')")
    page.eval("const select = document.querySelector('#ui-locale'); select.value = 'zh-TW';"
              " select.dispatchEvent(new Event('change'));")
    page.wait_for("document.querySelector('#sheet h1')?.textContent === '專案'")
    page.eval("document.querySelector('#btn-import-project').click();")
    page.wait_for("document.querySelector('#modal-overlay h2')?.textContent.includes('匯入')")
    page.eval("document.querySelector('#modal-cancel').click();")
    page.eval(f"location.hash = '#/p/{project}/overview';")
    page.wait_for("document.querySelector('#team-settings[open] [data-review-role]')")
    page.eval("document.querySelector('[data-review-role]').click();")
    page.wait_for("document.querySelector('#modal-overlay h2')?.textContent === '信任這個匯入的角色'")
    assert "核對具體用字與標點。" in page.eval("return document.querySelector('.modal .body').textContent;")
    assert bg.pending_imported_roles(project)
    page.eval("document.querySelector('#modal-confirm').click();")
    page.wait_for("document.querySelector('.modal-error:not([hidden])')?.textContent.includes('確認')")
    assert not page.eval("return !!document.querySelector('#toast.error')")
    assert page.eval("const dialog = document.querySelector('#modal-overlay [role=dialog]');"
                     "return document.getElementById(dialog.getAttribute('aria-labelledby')) === dialog.querySelector('h2')"
                     " && dialog.querySelector('[role=alert]:not([hidden])').textContent.includes('確認');")
    assert bg.pending_imported_roles(project)
    page.eval("const phrase = document.querySelector('#mf-0'); phrase.value = phrase.placeholder;"
              "document.querySelector('#modal-confirm').click();")
    page.wait_for("!document.querySelector('[data-review-role]')")
    assert bg.pending_imported_roles(project) == []

    page.eval(f"location.hash = '#/p/{project}/tasks';")
    page.wait_for("document.querySelector('#work-text')")
    assert page.eval("return document.querySelector('#work-start').textContent.includes('開始');")
    page.eval(f"location.hash = '#/p/{project}/tasks/{goal['id']}';")
    page.wait_for("document.querySelector('#goal-approve')")
    page.eval("document.querySelector('#goal-approve').click();")
    page.wait_for("document.querySelector('#modal-overlay h2')?.textContent.includes('核准')")
    assert "計畫" in page.eval("return document.querySelector('.modal .body').textContent;")
    page.eval("const phrase = document.querySelector('#mf-0'); phrase.value = phrase.placeholder;"
              "document.querySelector('#modal-confirm').click();")
    page.wait_for("document.querySelector('#toast')?.textContent === '計畫已核准。'")
    page.wait_for("!document.querySelector('#modal-overlay')")
    task = bg.create_task(project, "檢查工作紀錄")["id"]
    page.eval(f"location.hash = '#/p/{project}/tasks/{task}';")
    page.wait_for("document.querySelector('#sheet h1')?.textContent === '任務討論'")
    page.eval("location.hash = '#/settings';")
    page.wait_for("document.querySelector('#connect-name')")
    assert "設定" in page.eval("return document.querySelector('#sheet h1').textContent;")
    assert "連線" in page.eval("return document.querySelector('[for=connect-name]').textContent;")
    page.close()


def test_each_workflow_shows_its_own_roles_in_traditional_chinese_without_a_reload(env):
    page = open_page(env, "#/p/demo/overview")
    page.wait_for("document.querySelector('#team-workflow')")

    def choose(flow_id):
        page.eval("const select = document.querySelector('#team-workflow'); select.value = %r;"
                  " select.dispatchEvent(new Event('change', {bubbles: true})); return 1;" % flow_id)

    def team():
        return page.eval(
            "return {names: [...document.querySelectorAll('.team-step-name strong')].map(e => e.textContent.trim()),"
            " tools: [...document.querySelectorAll('.team-step-tool')].map(e => e.querySelector('select')?.value"
            " ?? e.textContent.trim()), hint: Boolean(document.querySelector('#team-goal-hint')),"
            " open: [...document.querySelectorAll('#team-card details')].some(e => e.open)"
            " || [...document.querySelectorAll('.team-step-more')].some(e => !e.hidden)};")

    page.eval("window.__oldTeam = document.querySelector('#team-card');"
              " const select = document.querySelector('#ui-locale'); select.value = 'zh-TW';"
              " select.dispatchEvent(new Event('change', {bubbles: true})); return 1;")
    # The sidebar is translated before the overview has finished fetching and rendering.
    page.wait_for("!window.__oldTeam.isConnected && "
                  "document.querySelector('#team-card h2')?.textContent === 'AI 團隊與工作流'")
    assert page.eval("return document.getElementById('skip-link').textContent;") == "跳到主要內容"
    assert page.eval("return document.querySelector('nav.sidebar').getAttribute('aria-label');") == "主選單"
    token = mark(page)
    choose("content")
    page.wait_for("document.querySelectorAll('.team-step').length === 5 && "
                  "document.querySelector('.team-step-name strong').textContent.trim() === '個人助理'")
    content = team()
    assert content["names"] == ["個人助理", "研究員", "撰稿人", "編輯", "事實查核員"]
    assert set(content["tools"]) == {"chatgpt"}
    assert content["hint"] is True and content["open"] is False
    assert "SD" not in " ".join(content["names"]) and "開發者" not in content["names"]
    choose("standard")
    page.wait_for("document.querySelector('.team-step-name strong').textContent.trim() === '分析師'")
    standard = team()
    assert standard["names"] == ["分析師", "設計師", "開發者", "程式碼審查員"]
    assert standard["hint"] is False and standard["open"] is False
    choose("life")
    page.wait_for("document.querySelector('.team-step-name strong').textContent.trim() === '個人助理'")
    assert team()["names"] == ["個人助理", "研究員", "資料分析師", "規劃師", "事實查核員"]
    assert not_reloaded(page, token)
    page.close()


def test_a_goal_that_stopped_part_way_offers_to_carry_on_with_what_is_left(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass", "pass"])
    bg.configure_test_command(project, command)
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    gid = bg.create_goal(project, "Two stages")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=2, budget={"max_agent_dispatches": 4}), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    run = bg.start_goal_run(project, gid, adapter="fake", spawn=False)
    done = drive_goal(bg, run["id"])
    assert done["status"] == "EXHAUSTED" and "continue_rest" in done["actions"], done
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-next h2')?.textContent.includes('AI 呼叫次數上限')")
        # the card's own button reaches a real control: pressing it must open the confirmation
        page.eval("document.querySelector('.goal-next .btn.primary').click();")
        page.wait_for("document.getElementById('modal-overlay')")
        assert page.eval("return document.querySelector('.modal h2').textContent.includes('剩下');")
        assert page.eval("return document.getElementById('modal-overlay').textContent.includes('P1');")
        page.eval("document.getElementById('modal-confirm').click();")
        page.wait_for("!document.getElementById('modal-overlay')")
        new_id = bg.get_goal(project, gid)["restart_draft_id"]
        assert new_id and new_id != gid
        assert [p["id"] for p in bg.get_goal(project, new_id)["plan"]["plan"]["phases"]] == ["P2"]
        assert bg.get_goal(project, new_id)["plan"]["plan"]["budget"]["max_agent_dispatches"] == 0
        with bg.store.transaction() as conn:
            bg._event(conn, project, gid, "goal_issues_sent", "person", {
                "goal_run_id": run["id"], "items": [
                    {"id": "kept", "phase_id": "P1", "role": "person", "target": "P1", "text": "Prior fix"},
                    {"id": "pending", "phase_id": "P2", "role": "person", "target": "P2", "text": "Not done"}]})
        saved = bg.get_goal(project, new_id)["plan"]
        bg.approve_goal_web(project, new_id, 1, saved["sha256"], f"APPROVE {new_id} v1")
        resumed = bg.start_goal_run(project, new_id, adapter="fake", spawn=False)
        assert drive_goal(bg, resumed["id"])["status"] == "PASSED"
        page.eval(f"location.hash = '#/p/{project}/tasks/{new_id}'")
        page.reload()
        page.wait_for("document.querySelector('.goal-solved')")
        page.eval("document.querySelector('.goal-solved summary').click()")
        assert page.eval("return document.querySelector('.goal-solved a').hash") == f"#/p/{project}/tasks/{gid}"
        history = page.eval("return document.querySelector('.goal-solved').innerText")
        assert "Prior fix" in history and "Not done" not in history
    finally:
        page.close()


def test_the_chatgpt_turn_card_explains_the_pasting_and_can_switch_to_full_auto(env, tmp_path, monkeypatch):
    from ccc_mcp.core.goals import GoalHub
    from ccc_mcp.interfaces import web as web_module

    # the picker's list is fixed here, so the test does not ask whatever CLI this computer has
    monkeypatch.setattr(web_module, "provider_models", lambda refresh=False: {"codex": {
        "source": "cli", "efforts": ["low", "medium", "high"], "defaults": {},
        "models": [{"id": "gpt-test-model", "label": "GPT Test", "efforts": ["low", "high"]}]},
        "gemini": {"source": "cli", "efforts": [], "defaults": {},
                   "models": [{"id": "gemini-test", "label": "Gemini Test", "efforts": []}]},
        "claude": {"source": "cli", "efforts": ["low", "high", "max"], "defaults": {},
                   "models": [{"id": "claude-test-model", "label": "Claude Test", "efforts": []}]}})
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    monkeypatch.setattr(GoalHub, "_tool_installed", staticmethod(lambda provider: True))
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    gid = bg.create_goal(project, "Paste or not")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.save_goal_role_settings(project, gid, {"roles": {"SA": "chatgpt"}})
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    run = bg.start_goal_run(project, gid, adapter="fake", spawn=False, allow_chatgpt=True, confirm_each_phase=True)
    bg.step_goal_run(run["id"])
    # the analyst's turn is ChatGPT's and nobody has pasted it yet
    phase = bg.get_goal_run(project, run["id"])["phases"][0]
    bg.store.execute("UPDATE agent_executions SET status='CANCELLED' WHERE status IN ('QUEUED','RUNNING')")
    bg.store.execute("UPDATE goal_phase_runs SET status='NEEDS_HUMAN',reason='CHATGPT_HANDOFF',detail=? WHERE id=?",
                     (json.dumps({"execution_id": "EXEC-x", "role": "SA"}), phase["phase_run_id"]))
    bg.store.execute("UPDATE goal_runs SET status='WAITING_USER',reason='CHATGPT_HANDOFF' WHERE id=?", (run["id"],))
    assert "automate" in bg.get_goal_run(project, run["id"])["actions"]
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-next h2')?.textContent.includes('ChatGPT')")
        card = page.eval("return document.querySelector('.goal-next').textContent;")
        assert "沒辦法代替你在 ChatGPT" in card and "全自動（改用 Codex）" in card and "全自動（改用 Claude Code）" in card
        def press(label):
            page.eval("[...document.querySelectorAll('.goal-next button')]"
                      f".find((b) => b.textContent.includes('{label}')).click();")

        ready_dialog = ("document.querySelector('.auto-row [data-field=effort]') && "
                        "!document.getElementById('modal-confirm').disabled")
        # the mix: every role that ChatGPT plays gets its own tool, model and thinking level
        assert "Gemini CLI" in card
        press("為每個角色選擇 AI 工具")
        page.wait_for(ready_dialog)
        rows = page.eval("return [...document.querySelectorAll('.auto-row')].map((r) => "
                         "[r.dataset.role, r.querySelector('[data-field=tool]').value, r.hidden]);")
        assert rows == [["SA", "codex", False]], rows
        page.eval("""const tool = document.querySelector('.auto-row [data-field=tool]');
          tool.value = 'claude'; tool.dispatchEvent(new Event('change', {bubbles: true}));""")
        assert page.eval("return [...document.querySelectorAll('.auto-row [data-field=model] option')]"
                         ".some((o) => o.value === 'claude-test-model');")
        page.eval("document.getElementById('modal-cancel').click();")
        press("改用 Codex")
        page.wait_for(ready_dialog)
        said = page.eval("return document.querySelector('.modal .team-dialog-body').textContent;")
        assert "只有這個階段" in said and "所有剩下的階段" in said and "文件" not in said, said
        assert page.eval("return document.querySelector('input[name=auto-scope]:checked').value;") == "stage"
        page.eval("""
          document.querySelector('input[name=auto-scope][value=all]').click();
          const model = document.querySelector('.auto-row [data-field=model]');
          model.value = 'gpt-test-model'; model.dispatchEvent(new Event('change', {bubbles: true}));
          document.querySelector('.auto-row [data-field=effort]').value = 'high';
          document.getElementById('modal-confirm').click();
        """)
        page.wait_for("!document.getElementById('modal-overlay')")
        row = bg.store.one("SELECT allow_chatgpt,confirm_each,role_overrides FROM goal_runs WHERE id=?", (run["id"],))
        assert row["allow_chatgpt"] is None and row["confirm_each"] is None
        assert json.loads(row["role_overrides"])["SA"] == {"provider": "codex", "model": "gpt-test-model", "effort": "high"}
        event = bg.store.one("SELECT detail FROM goal_events WHERE goal_id=? AND kind='goal_run_automated'", (gid,))
        assert json.loads(event["detail"])["was"]["confirm_each_phase"] is True
    finally:
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_a_stage_that_spent_its_tries_shows_why_and_asks_what_to_do(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    gid = bg.create_goal(project, "Out of tries")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, adapter="fake", spawn=False)
    bg.step_goal_run(run["id"])
    detail = {"message": "A phase stopped and needs a person.", "phase_id": "P1", "phase_reason": "ATTEMPTS_EXHAUSTED",
              "tries": 3, "failing_lines": ["FAILED test_app.py::test_words"], "objections": ["The retry is missing"],
              "said": "Added a first version", "next_action": "1. Which shell should it use?", "risks": [],
              "gate": {"role": "REVIEW", "findings": ["The retry is missing"]}}
    bg.store.execute("UPDATE goal_runs SET status='WAITING_USER',reason='PHASE_NEEDS_PERSON',detail=? WHERE id=?",
                     (json.dumps(detail), run["id"]))
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-next h2')?.textContent.includes('3 次')")
        card = page.eval("return document.querySelector('.goal-next').textContent;")
        for words in ("test_words", "The retry is missing", "Which shell should it use?"):
            assert words in card, (words, card)
        labels = page.eval("return [...document.querySelectorAll('.goal-next .btn')].map((b) => b.textContent);")
        assert any("告訴它怎麼做" in label for label in labels) and any("再試一次" in label for label in labels), labels
        # The green button needs nothing typed; saying what to change is the one beside it.
        assert page.eval("return document.querySelector('.goal-next .btn.primary').textContent;") == "讓它再試一次"
        page.eval("[...document.querySelectorAll('.goal-next .btn')].find((b) => b.textContent.includes('告訴它怎麼做')).click();")
        page.wait_for("document.getElementById('modal-overlay')")
        assert page.eval("return document.querySelector('.modal h2').textContent.includes('告訴它怎麼做');")
        assert page.eval("return document.querySelector('.modal .body').textContent.includes('新的')"
                         " || document.querySelector('.modal .body').textContent.includes('重新');")
    finally:
        bg.store.execute("UPDATE goal_runs SET status='RUNNING' WHERE id=?", (run["id"],))
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_a_stage_its_developer_cannot_finish_is_split_and_approving_the_split_carries_on(
        env, tmp_path, monkeypatch):
    """The card offered the same round again, for ever. A run already stopped that way offers smaller stages
    instead, and one approval carries on."""
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    smaller = plan_dict(command, phases=2)
    for number, item in enumerate(smaller["phases"]):
        item.update(id=f"P1{'AB'[number]}", depends_on=["P1A"] if number else [])
    # sent on by itself three times, still unfinished: then it asks
    install_fake_cli(tmp_path, monkeypatch, unfinished=4, progress_until=3, replan=smaller)
    gid = bg.create_goal(project, "Too much for one stage")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "_split_unfinished", lambda *args: None)     # a run stopped before this existed
    run = bg.start_goal_run(project, gid, spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "PHASE_NEEDS_PERSON"
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-next h2')?.textContent.includes('還沒做完')")
        labels = page.eval("return [...document.querySelectorAll('.goal-next .btn')].map((b) => b.textContent);")
        assert labels == ["拆成小階段", "更換 AI 工具", "跳過沒做完的，只測寫好的", "回覆開發者"], labels
        page.eval("document.querySelector('.goal-next .btn.primary').click();")
        page.wait_for("document.getElementById('modal-confirm')?.textContent === '開始拆'")
        page.eval("document.getElementById('modal-confirm').click();")
        page.wait_for("[...document.querySelectorAll('.goal-next .btn.primary')]"
                      ".some((b) => b.textContent === '核准並繼續')", 60)
        assert "已拆成幾個小階段" in page.eval("return document.querySelector('.goal-next').textContent;")
        page.eval("document.getElementById('goal-approve').click();")
        page.wait_for("document.querySelector('#modal-overlay input')")
        version = bg.get_goal(project, gid)["current_version"]
        page.eval("const i = document.querySelector('#modal-overlay input');"
                  f"i.value = 'APPROVE {gid} v{version}'; i.dispatchEvent(new Event('input', {{ bubbles: true }}));")
        page.eval("document.getElementById('modal-confirm').click();")
        page.wait_for("!document.getElementById('modal-overlay')", 20)
        seen = bg.get_goal_run(project, run["id"])
        assert seen["status"] == "RUNNING" and [p["id"] for p in seen["phases"]] == ["P1A", "P1B"], seen
    finally:
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_an_error_that_is_translated_twice_says_it_once(env):
    page = open_page(env, "#/")
    try:
        once, twice = page.eval("const e = window.cccI18n.error; const a = e('Something odd happened here');"
                                " return [a, e(a)];")
        assert once.startswith("無法完成操作") and twice == once, (once, twice)
    finally:
        page.close()


def test_open_issues_sit_beside_the_stage_as_cards_with_their_urgency(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    install_fake_cli(tmp_path, monkeypatch, always_revises=["REVIEW"], also_env=True, also_second=True)
    gid = bg.create_goal(project, "A reviewer that always finds more")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "PHASE_NEEDS_PERSON"
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-issue.is-fix')")
        assert "修好之前" in page.eval("return document.querySelector('.goal-issue.is-fix').textContent;")
        # urgency is a lamp, most urgent first
        assert page.eval("return [...document.querySelectorAll('.goal-issue-list .goal-lamp')].map((e) => e.dataset.lamp);") == ["3", "2"]
        # what this computer cannot give is not a problem to solve: it is a folded note, never a card in the list
        assert page.eval("return document.querySelectorAll('.goal-issue-list .goal-issue.is-environment').length;") == 0
        notes = page.eval("return document.querySelector('.goal-fyi').textContent;")
        assert "不需要你做任何事" in notes and "Not run on Windows" in notes, notes
        shot = os.environ.get("ISSUES_SHOT")
        if shot:
            Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
        # Passing it for now is offered in the box, never as the main thing to press on the card.
        # It is on the stage card itself as well as in the box; here a reviewer holds it, so never as the main thing.
        card = "document.querySelector('.goal-next [data-solve-defer]')"
        assert page.eval(f"return {card}.textContent;") == "跳過這 2 項沒做的"
        assert page.eval(f"return {card}.classList.contains('primary');") is False
        label = "目前問題先放行（2）"
        button = "document.querySelector('.goal-issues [data-solve-defer]')"
        assert page.eval(f"return {button}.textContent;") == label
        assert page.eval(f"return {button}.classList.contains('primary');") is False
        page.eval(f"{button}.click();")
        page.wait_for("document.getElementById('modal-confirm')?.textContent === '先放行'")
        page.eval("document.getElementById('modal-confirm').click();")
        page.wait_for("!document.getElementById('modal-overlay')", 30)
        after = drive_goal(bg, run["id"])
        assert after["reason"] == "VERIFICATION_NEEDS_PERSON", after
        page.wait_for("document.querySelector('.goal-issue.is-fix')?.textContent.includes('已先放行')", 30)
    finally:
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_a_person_accepts_an_issue_card_and_can_take_it_back(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    install_fake_cli(tmp_path, monkeypatch, always_revises=["REVIEW"])
    gid = bg.create_goal(project, "A risk the person accepts")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "PHASE_NEEDS_PERSON"
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        accept = "document.querySelector('.goal-issues [data-accept-issue]')"
        page.wait_for(accept)
        assert page.eval(f"return {accept}.textContent;") == "我接受，不用再修"
        page.eval(f"{accept}.click();")
        page.wait_for("document.getElementById('modal-confirm')?.textContent === '接受'")
        assert not bg.get_goal_run(project, run["id"])["accepted"]          # nothing before the confirmation
        page.eval("document.getElementById('modal-confirm').click();")
        page.wait_for("document.querySelector('.goal-accepted summary')?.textContent === '你已接受（1）'", 30)
        shot = os.environ.get("ACCEPT_SHOT")
        if shot:
            page.eval("document.querySelector('.goal-accepted').open = true;")
            Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
        page.eval("document.querySelector('.goal-accepted').open = true;"
                  "document.querySelector('[data-unaccept-issue]').click();")
        page.wait_for("!document.querySelector('.goal-accepted')", 30)
        assert not bg.get_goal_run(project, run["id"])["accepted"]
    finally:
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_the_change_tool_dialog_shows_what_each_role_already_runs_on(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    install_fake_cli(tmp_path, monkeypatch, flags=["RD"])
    monkeypatch.setenv("CCC_MCP_ASK_BEFORE_DECIDING", "1")      # the question is only a way to reach a stopped stage
    gid = bg.create_goal(project, "Remember my model")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "PHASE_NEEDS_PERSON"
    bg.switch_goal_run_tools(project, run["id"], {"RD": {"provider": "codex", "model": "my-model", "effort": "high"}})
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        open_dialog = "document.querySelector('[data-grun-act=\"switch-tools\"]').click();"
        row = "document.querySelector('.auto-row[data-role=\"RD\"]')"
        model = (f"(() => {{ const s = {row}.querySelector('[data-field=model]');"
                 f" return s.value === '__custom__' || {row}.querySelector('[data-field=model_custom]:not([hidden])')"
                 f" ? {row}.querySelector('[data-field=model_custom]').value : s.value; }})()")
        page.wait_for("document.querySelector('[data-grun-act=\"switch-tools\"]')")
        page.eval(open_dialog)
        page.wait_for(f"{row} && {row}.querySelector('[data-field=model]')", 30)
        assert page.eval(f"return {model};") == "my-model"
        assert page.eval(f"return {row}.querySelector('[data-field=effort]').value;") == "high"
        # Changing every role to the tool it already has must not wipe it either.
        page.eval("const e = document.querySelector('[data-every]'); e.value = 'codex'; e.onchange();")
        assert page.eval(f"return {model};") == "my-model"
        assert "選擇會存下來" in page.eval("return document.getElementById('modal-overlay').textContent;")
        # Saving what is shown, with nothing changed, is not an error: it records it for later work.
        page.wait_for("document.getElementById('modal-confirm').textContent === '儲存'")
        page.eval("document.getElementById('modal-confirm').click();")
        page.wait_for("!document.getElementById('modal-overlay')", 20)
        kept = bg.get_project_settings(project)["roles"]["RD"]
        assert (kept["model"], kept["effort"]) == ("my-model", "high"), kept
    finally:
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_issue_cards_are_dragged_into_the_box_answered_and_solved_together(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    install_fake_cli(tmp_path, monkeypatch, always_revises=["REVIEW"], also_second=True)
    gid = bg.create_goal(project, "Cards to solve")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "PHASE_NEEDS_PERSON"
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelectorAll('.goal-issue-list .goal-issue').length === 2")
        assert page.eval("return document.querySelector('[data-solve-send]').disabled;") is True
        # the order is said on the page, in numbered steps
        steps = page.eval("return [...document.querySelectorAll('.goal-send-steps li')].map((li) => li.innerText);")
        assert len(steps) == 2 and "右邊的區塊" in steps[0] and "綠色按鈕" in steps[1] and "一起送出" in steps[1]
        assert "跟你的回答一起送出" in page.eval("return document.querySelector('.goal-solve-guide').innerText;")
        # A real drag and drop of the first card into the box.
        page.eval("const data = new DataTransfer(); const card = document.querySelector('[data-issue]');"
                  "const box = document.querySelector('[data-solve-drop]');"
                  "card.dispatchEvent(new DragEvent('dragstart', { bubbles: true, dataTransfer: data }));"
                  "box.dispatchEvent(new DragEvent('dragover', { bubbles: true, cancelable: true, dataTransfer: data }));"
                  "box.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: data }));")
        page.wait_for("document.querySelectorAll('.goal-solve .goal-issue').length === 1")
        # The second one with the button, for anyone who cannot drag.
        page.eval("document.querySelector('[data-solve-add]').click();")
        page.wait_for("document.querySelectorAll('.goal-solve .goal-issue').length === 2")
        assert page.eval("return document.querySelector('[data-solve-send]').textContent;") == "解決問題（2）"
        page.eval("const radio = [...document.querySelectorAll('[data-solve-mode]')].find((r) => r.value === 'mine');"
                  "radio.click();")
        page.wait_for("document.querySelector('[data-solve-text]')")
        page.eval("const t = document.querySelector('[data-solve-text]'); t.focus();")
        page.key("Retry three times")
        time.sleep(3.5)                                   # the page refreshes itself; what was typed stays
        assert page.eval("return document.querySelector('[data-solve-text]').value;") == "Retry three times"
        shot = os.environ.get("SOLVE_SHOT")
        if shot:
            Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
        page.eval("document.querySelector('[data-solve-send]').click();")
        # The request resumes the stage before it records the submitted cards.
        # Seeing RUNNING alone can race the event write on the HTTP thread.
        deadline = time.monotonic() + PATIENCE
        while True:
            status = bg.get_goal_run(project, run["id"])["status"]
            events = [e["kind"] for e in bg.store.all("SELECT kind FROM goal_events WHERE goal_id=?", (gid,))]
            if status == "RUNNING" and "goal_issues_sent" in events:
                break
            assert time.monotonic() < deadline, (status, events)
            time.sleep(0.2)
    finally:
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_problems_passed_for_now_wait_on_their_own_page_and_can_be_solved_from_there(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    install_fake_cli(tmp_path, monkeypatch, always_revises=["REVIEW"], also_second=True)
    gid = bg.create_goal(project, "Put off then solve")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "PHASE_NEEDS_PERSON"
    bg.defer_goal_issues(project, run["id"])
    page = open_page(env, f"#/p/{project}/tasks")
    try:
        # The area is reached from the Tasks page, which says how many are waiting.
        page.wait_for("/\\(\\d+\\)/.test(document.getElementById('backlog-count')?.textContent || '')")
        page.eval("document.getElementById('open-backlog').click();")
        mine = f".backlog[data-project='{project}']"
        page.wait_for(f"document.querySelectorAll(\"{mine} .goal-issue-list [data-issue]\").length >= 2")
        assert page.eval("return document.querySelector('.sidebar .nav-item.active').dataset.nav;") == "tasks"
        before = page.eval(f"return document.querySelectorAll(\"{mine} [data-issue]\").length;")
        page.eval(f"document.querySelector(\"{mine} [data-solve-add]\").click();")
        page.wait_for(f"document.querySelector(\"{mine} .goal-solve .goal-issue\")")
        shot = os.environ.get("BACKLOG_SHOT")
        if shot:
            Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
        page.eval(f"document.querySelector(\"{mine} [data-solve-send]\").click();")
        page.wait_for("location.hash.includes('/tasks/GOAL-') && !location.hash.includes(" + f"'{gid}')", 30)
        made = page.eval("return location.hash.split('/').pop();")
        assert "解決先前放行的問題" in bg.get_goal(project, made)["title"]
        items = [i for i in bg.deferred_issues() if i["project_id"] == project and i["goal_id"] == gid]
        assert len(items) == before and sum(i["state"] == "in_progress" and i["solver"] == made for i in items) == 1
    finally:
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_an_unfinished_developer_card_has_one_button_that_passes_its_problems(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    install_fake_cli(tmp_path, monkeypatch, unfinished=99, progress_until=3)
    gid = bg.create_goal(project, "Pass what is left")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "_split_unfinished", lambda *args: None)
    run = bg.start_goal_run(project, gid, spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "PHASE_NEEDS_PERSON"
    row = bg.store.one("SELECT e.id,e.result FROM agent_executions e JOIN goal_phase_runs p ON p.task_id=e.task_id "
                       "WHERE p.goal_id=? AND e.role='RD' ORDER BY e.created DESC LIMIT 1", (gid,))
    result = json.loads(row["result"])
    result["report"]["risks"] = ["The wiring is not written", "Not checked against the release"]
    bg.store.execute("UPDATE agent_executions SET result=? WHERE id=?", (json.dumps(result), row["id"]))
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-next [data-solve-defer]')")
        labels = page.eval("return [...document.querySelectorAll('.goal-next .btn')].map((b) => b.textContent);")
        assert "跳過這 2 項沒做的" in labels and "跳過沒做完的，只測寫好的" not in labels, labels
        shot = os.environ.get("PASS_SHOT")
        if shot:
            Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
        page.eval("document.querySelector('.goal-next [data-solve-defer]').click();")
        page.wait_for("document.getElementById('modal-confirm')?.textContent === '先放行'")
        page.eval("document.getElementById('modal-confirm').click();")
        page.wait_for("!document.getElementById('modal-overlay')", 30)
        kept = [i["text"] for i in bg.deferred_issues() if i["goal_id"] == gid]
        assert sorted(kept) == ["Not checked against the release", "The wiring is not written"], kept
        assert bg.get_goal_run(project, run["id"])["status"] == "RUNNING"
    finally:
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_the_chat_page_works_on_a_message_at_once_and_shows_what_it_did(env, tmp_path, monkeypatch):
    from test_chat import install_chat_cli

    install_chat_cli(tmp_path, monkeypatch)
    listed = {"source": "cli", "reason": "", "efforts": ["low", "high"], "defaults": {"model": "m-mine", "effort": "high"},
              "models": [{"id": "m-one", "label": "Model One", "description": "", "efforts": ["low", "high"],
                          "effort_notes": {}, "default_effort": ""}]}
    monkeypatch.setattr("ccc_mcp.interfaces.web.provider_models", lambda refresh=False: {"codex": listed, "claude": listed})
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    page = open_page(env, f"#/p/{project}/chat")
    try:
        page.wait_for("document.getElementById('chat-text') && !document.getElementById('chat-send').disabled", 20)
        assert page.eval("return document.querySelector('.sidebar .nav-item.active').dataset.nav;") == "chat"
        # The CLI's models can be picked, and "Default" says which one it is.
        page.wait_for("document.getElementById('chat-model').options.length > 1", 20)
        options = page.eval("return [...document.getElementById('chat-model').options].map((o) => [o.value, o.textContent]);")
        assert options == [["", "預設 · m-mine"], ["m-one", "Model One"]], options
        page.eval("const m = document.getElementById('chat-model'); m.value = 'm-one'; m.onchange({ target: m });")
        page.eval("document.getElementById('chat-text').focus();")
        page.eval("const mode = document.getElementById('chat-route'); mode.value = 'chat'; mode.onchange();")
        page.key("write the file")
        page.eval("document.getElementById('chat-send').click();")
        page.wait_for("document.querySelector('.chat-answer')?.textContent === 'Done: write the file'", 30)
        assert page.eval("return document.querySelector('.chat-bubble').textContent;") == "write the file"
        assert "$ ls" in page.eval("return document.getElementById('chat-log').textContent;")
        page.wait_for("document.querySelector('.chat-changed')?.textContent.includes('made_by_chat.py')", 20)
        assert page.eval("return document.getElementById('chat-model').value;") == "m-one"
        # What is being typed survives the page updating itself.
        page.eval("document.getElementById('chat-text').focus();")
        page.key("and next")
        time.sleep(3)
        assert page.eval("return document.getElementById('chat-text').value;") == "and next"
        shot = os.environ.get("CHAT_SHOT")
        if shot:
            Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
    finally:
        (env["repo"] / "made_by_chat.py").unlink(missing_ok=True)
        page.close()


def test_chat_folds_finished_steps_but_keeps_the_reply_and_errors_visible(env, monkeypatch):
    bg = env["bg"]
    bg.authorize_project_web("demo", "demo")
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: True))
    _signed_in_tools(monkeypatch)
    chat = bg.create_chat("demo", "claude")["id"]

    def start(question):
        return bg.send_chat_message("demo", chat, question, spawn=False)["turns"][-1]["id"]

    previous = start("Check the folder")
    bg._add_chat_event("demo", chat, previous, "command", "$ ls")
    bg._finish_chat_turn("demo", chat, previous, "FAILED", "Folder unavailable")
    turn = start("Check the preview")
    for kind, text in [("text", "Inspecting the image"), ("command", "$ preview"),
                       ("output", "preview.png"), ("tool", "Read preview.png")]:
        bg._add_chat_event("demo", chat, turn, kind, text)
    page = open_page(env, f"#/p/demo/chat/{chat}")
    try:
        page.wait_for("document.querySelector('#chat-log .is-working')")
        assert "$ preview" in page.eval("return document.getElementById('chat-log').innerText;")
        bg._add_chat_event("demo", chat, turn, "text", "May I install the renderer?")
        bg._finish_chat_turn("demo", chat, turn, "DONE")
        page.wait_for("document.querySelector('.chat-activity:not([open]) + .is-answer')")
        assert page.eval("return document.querySelector('.chat-activity + .is-answer').innerText;") == (
            "May I install the renderer?")
        visible = page.eval("return document.getElementById('chat-log').innerText;")
        assert "$ preview" not in visible and "Inspecting the image" not in visible
        assert "$ ls" in visible and "Folder unavailable" in visible
        page.eval("document.querySelector('.chat-activity > summary').click();")
        page.eval("document.querySelector('.chat-activity .is-step summary').click();")
        expanded = page.eval("return document.querySelector('.chat-activity').innerText;")
        assert "$ preview" in expanded and "preview.png" in expanded and "Inspecting the image" in expanded
        assert "May I install" not in expanded and "$ ls" not in expanded
    finally:
        page.close()


def test_chat_copies_only_the_chosen_message_code_command_or_output(env, monkeypatch):
    bg = env["bg"]
    bg.authorize_project_web("demo", "demo")
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: True))
    _signed_in_tools(monkeypatch)
    chat = bg.create_chat("demo", "codex")["id"]
    turn = bg.send_chat_message("demo", chat, "Please check", spawn=False)["turns"][-1]["id"]
    code = "if a < b:\n    print('OK & done')"
    reply = f"**Try this**\n~~~python\n{code}\n~~~\n"
    for kind, text in [("command", "$ ls"), ("output", "a.txt\nb.txt"),
                       ("text", reply), ("text", "Then report back."), ("usage", '{"turn":{"input":100}}')]:
        bg._add_chat_event("demo", chat, turn, kind, text)
    bg._finish_chat_turn("demo", chat, turn, "DONE")
    page = open_page(env, f"#/p/demo/chat/{chat}")
    try:
        page.wait_for("document.querySelector('.chat-activity + .is-answer .chat-code .chat-copy')")
        page.eval("""
            window.copies = [];
            Object.defineProperty(navigator, 'clipboard', {value: {
                writeText: async text => window.copies.push(text)
            }});
            const click = s => document.querySelector(s).click();
            click('.is-user .chat-copy');
            click('.is-answer > .chat-copy');
            click('.chat-answer .chat-code .chat-copy');
            click('.chat-activity > summary');
            click('.is-command .chat-copy');
            click('.chat-activity .is-step summary');
            click('.chat-activity .chat-code .chat-copy');
        """)
        assert page.eval("return window.copies;") == [
            "Please check", reply + "Then report back.", code, "ls", "a.txt\nb.txt"]
        page.eval("navigator.clipboard.writeText = async () => { throw Error('blocked'); };"
                  "document.querySelector('.is-answer > .chat-copy').click();")
        page.wait_for("document.querySelector('#toast.error')?.textContent.includes('手動選取')")
    finally:
        page.close()


def test_browsing_skills_offline_keeps_the_draft_and_only_inserts_a_command(env):
    folder = env["repo"] / ".gemini" / "skills"
    for name, description in [
        ("notes", "Summarize meeting notes.\ndescription_zh_TW: 整理會議紀錄"),
        ("tables", "Review Excel spreadsheets."),
        ("unknown", "<img src=x onerror=alert(1)>")]:
        path = folder / name
        path.mkdir(parents=True)
        (path / "SKILL.md").write_text(f"---\ndescription: {description}\n---\n\nPrivate instructions", encoding="utf-8")
    page = open_page(env, "#/p/demo/chat")
    try:
        page.wait_for("document.getElementById('chat-browse')")
        page.eval("""
            window.downloads = 0;
            Object.defineProperty(window, 'Translator', {value: {
                availability: async () => 'downloadable', create: async () => { window.downloads++; }
            }});
            const box = document.getElementById('chat-text');
            box.value = 'Keep my draft';
            box.dispatchEvent(new Event('input'));
            document.getElementById('chat-browse').click();
        """)
        page.wait_for("document.querySelector('dialog.skill-picker[open]')")
        contents = page.eval("return document.querySelector('.skill-picker-list').textContent;")
        assert "整理會議紀錄" in contents and "試算表" in contents and "Private instructions" not in contents
        assert not page.eval("return !!document.querySelector('.skill-picker-list img');")
        page.eval("""
            const input = document.querySelector('.skill-picker input');
            input.value = '試算表';
            input.dispatchEvent(new Event('input'));
        """)
        assert page.eval("return document.querySelector('.skill-picker-list').innerText.includes('/notes');") is False
        page.eval("document.querySelector('.skill-picker-list article:not([hidden]) button').click();")
        assert page.eval("return document.getElementById('chat-text').value;") == "/tables Keep my draft"
        page.eval("document.getElementById('chat-browse').click();"
                  "document.querySelector('.skill-picker-list button').click();")
        assert page.eval("return document.getElementById('chat-text').value;") == "/notes Keep my draft"
        assert page.eval("return window.downloads === 0 && !document.querySelector('.chat-bubble');")
    finally:
        page.close()
        shutil.rmtree(folder, ignore_errors=True)


def test_chat_skill_translation_is_reused_only_for_unchanged_text(env, monkeypatch):
    skill = {"name": "hello", "description": "Greet the user.", "source": "Project", "descriptions": {}}
    monkeypatch.setattr(CCCMCP, "chat_skills", lambda self, project_id: [skill])
    page = open_page(env, "#/p/demo/chat")
    try:
        page.wait_for("document.getElementById('chat-browse')")
        page.eval("""
            window.translated = [];
            Object.defineProperty(window, 'Translator', {value: {
              availability: async () => 'available',
              create: async () => ({translate: async text => { window.translated.push(text); return '向使用者問好'; }})
            }});
            document.getElementById('chat-browse').click();
        """)
        page.wait_for("document.querySelector('.skill-picker-list span')?.textContent === '向使用者問好'")
        page.eval("document.querySelector('.skill-picker header button').click();"
                  "document.getElementById('chat-browse').click();")
        assert page.eval("return document.querySelector('.skill-picker-list span').textContent;") == "向使用者問好"
        assert page.eval("return window.translated;") == ["Greet the user."]
        assert page.eval("""
            return window.cccChatSkills.describe({name: 'hello', description: 'Another purpose.'}, cccI18n).needsTranslation;
        """)
    finally:
        page.close()


def test_typing_a_slash_in_the_chat_offers_the_skills(env, tmp_path, monkeypatch):
    from test_chat import install_chat_cli, make_skill

    install_chat_cli(tmp_path, monkeypatch)
    make_skill(env["repo"] / ".claude" / "skills", "zz-rhyme")
    make_skill(env["repo"] / ".claude" / "skills", "zz-review")
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    page = open_page(env, f"#/p/{project}/chat")
    try:
        page.wait_for("document.getElementById('chat-text')")
        page.eval("document.getElementById('chat-text').focus();")
        page.key("/zz-r")
        page.wait_for("document.querySelectorAll('.chat-skills [data-skill]').length === 2")
        press = ("document.getElementById('chat-text').dispatchEvent("
                 "new KeyboardEvent('keydown', {{ key: '{}', bubbles: true, cancelable: true }}));")
        page.eval(press.format("ArrowDown"))
        page.wait_for("document.querySelector('.chat-skills [aria-selected=true]')?.dataset.skill === 'zz-rhyme'"
                      " || document.querySelector('.chat-skills [aria-selected=true]')?.dataset.skill === 'zz-review'")
        chosen = page.eval("return document.querySelector('.chat-skills [aria-selected=true]').dataset.skill;")
        page.eval(press.format("Enter"))                  # completes the name; it does not send
        assert page.eval("return document.getElementById('chat-text').value;") == f"/{chosen} "
        assert page.eval("return document.querySelector('.chat-skills');") is None
        assert page.eval("return document.querySelectorAll('.chat-bubble').length;") == 0
    finally:
        import shutil

        shutil.rmtree(env["repo"] / ".claude", ignore_errors=True)
        page.close()


def test_solved_problems_sit_closed_under_the_open_ones(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    install_fake_cli(tmp_path, monkeypatch, flags=["REVIEW"])
    gid = bg.create_goal(project, "Keep what was solved")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, spawn=False)
    drive_goal(bg, run["id"])
    assert len(bg.get_goal_run(project, run["id"])["resolved"]) == 1, bg.get_goal_run(project, run["id"])
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-solved')")
        assert page.eval("return document.querySelector('.goal-solved').open;") is False          # out of the way
        assert page.eval("return document.querySelector('.goal-solved > summary').textContent;") == "已解決（1）"
        page.eval("document.querySelector('.goal-solved > summary').click();")
        text = page.eval("return document.querySelector('.goal-solved').textContent;")
        assert "The retry is missing" in text and "審查員已通過" in text, text
        time.sleep(3)                                          # it stays open while the page updates itself
        assert page.eval("return document.querySelector('.goal-solved').open;") is True
        shot = os.environ.get("SOLVED_SHOT")
        if shot:
            page.eval("document.querySelector('.goal-solved').scrollIntoView({ block: 'center' });")
            Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
    finally:
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_a_text_box_made_bigger_stays_bigger_stays_inside_its_card_and_cuts_nothing(env, tmp_path, monkeypatch):
    """The page repaints itself: the dragged size was thrown away, a wide box broke out of its card, and a long
    paste was cut off without a word."""
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    install_fake_cli(tmp_path, monkeypatch, always_revises=["REVIEW"], also_second=True)
    gid = bg.create_goal(project, "A long answer")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "PHASE_NEEDS_PERSON"
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('[data-solve-add]')")
        page.eval("document.querySelector('[data-solve-add]').click();")
        page.wait_for("document.querySelector('[data-solve-mode]')")
        page.eval("[...document.querySelectorAll('[data-solve-mode]')].find((r) => r.value === 'mine').click();")
        page.wait_for("document.querySelector('[data-solve-text]')")
        page.eval("const t = document.querySelector('[data-solve-text]'); t.value = 'x'.repeat(100001);"
                  " t.dispatchEvent(new Event('input', { bubbles: true }));"
                  " t.style.height = '320px'; t.style.width = '1200px';")        # what dragging the corner does
        assert page.eval("return document.querySelector('.goal-solve-count').textContent;") == "100001 / 100000"
        assert page.eval("return document.querySelector('.goal-solve-count').classList.contains('is-over');") is True
        # A repaint (adding the other card) keeps the size, the text and the layout.
        page.eval("document.querySelector('[data-solve-add]').click();")
        page.wait_for("document.querySelectorAll('.goal-solve .goal-issue').length === 2")
        kept = page.eval("const t = document.querySelector('[data-solve-text]');"
                         " return [t.style.height, t.value.length, t.getBoundingClientRect().width];")
        assert kept[0] == "320px" and kept[1] == 100001, kept
        inside = page.eval("const t = document.querySelector('[data-solve-text]'), c = t.closest('.goal-issue');"
                           " const list = document.querySelector('.goal-solve > ul');"
                           " return [t.getBoundingClientRect().right <= c.getBoundingClientRect().right + 1,"
                           " list.scrollWidth <= list.clientWidth + 1, list.scrollHeight <= list.clientHeight + 1];")
        assert inside == [True, True, True], inside
        shot = os.environ.get("BOX_SHOT")
        if shot:
            page.eval("document.querySelector('[data-solve-text]').scrollIntoView({ block: 'center' });")
            Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
        page.eval("document.querySelector('[data-solve-send]').click();")
        page.wait_for("document.body.textContent.includes('有一則回覆太長')")
        assert bg.get_goal_run(project, run["id"])["status"] == "WAITING_USER"
    finally:
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_the_model_lists_are_read_when_the_console_opens_not_when_a_dialog_does(env):
    page = open_page(env, "#/")
    try:
        page.wait_for("performance.getEntriesByType('resource').some((e) => e.name.includes('/provider-models'))")
    finally:
        page.close()


@pytest.mark.parametrize("limit", [None, 5000])
def test_a_stop_is_said_in_plain_words_with_the_original_folded_beneath(env, tmp_path, monkeypatch, limit):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["fail"])
    bg.configure_test_command(project, command)
    gid = bg.create_goal(project, "Say it simply", token_limit=limit)["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    # Use the inline worker to check both explicit opt-in and a capped manual request.
    monkeypatch.setattr(CCCMCP, "spawn_plain_worker", lambda self, p, r: self.write_plain(p, r))
    run = bg.start_goal_run(project, gid, adapter="fake", pm_scenario="needs_human", spawn=False)
    stopped = drive_goal(bg, run["id"])
    assert stopped["reason"] == "PHASE_NEEDS_PERSON"
    if limit:
        # A different message avoids reusing the uncapped case's project-wide explanation.
        detail = {**stopped["detail"], "why": f"Check the limited run {gid}"}
        bg.store.execute("UPDATE goal_runs SET detail=? WHERE id=?", (json.dumps(detail), run["id"]))
        assert bg.get_goal_run(project, run["id"])["plain"]["status"] == "none"
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('[data-plain-retry]')", 30)
        assert not page.eval("return !!document.querySelector('.goal-plain-wait');")
        assert bg.get_goal_run(project, run["id"])["plain"]["status"] == "none"
        page.eval("document.getElementById('reading-options').click();")
        page.wait_for("document.getElementById('mf-0')")
        assert not page.eval("return document.getElementById('mf-0').checked;")
        page.eval("document.getElementById('mf-0').click(); document.getElementById('modal-confirm').click();")
        page.wait_for("!document.getElementById('modal-overlay')")
        assert bg.reading_settings(project)["explain"]
        if limit:
            assert bg.get_goal_run(project, run["id"])["plain"]["status"] == "none"
            page.eval("document.querySelector('[data-plain-retry]').click();")
        page.wait_for("document.querySelector('.goal-plain-summary')", 30)
        text = page.eval("return document.querySelector('.goal-plain').textContent;")
        assert "會怎樣" in text and "怎麼辦" in text and "Part is missing" in text, text
        said = page.eval("return document.querySelector('.goal-next-recommend').textContent;")
        green = page.eval("return document.querySelector('.goal-next-actions .btn.primary').textContent;")
        assert "綠色" in said and green in said, (said, green)
        below = page.eval("return document.querySelector('.goal-next-actions').getBoundingClientRect().top"
                          " >= document.querySelector('.goal-next-main').getBoundingClientRect().bottom;")
        assert below, "the buttons sit under what they are about, not beside it"
        assert page.eval("return document.querySelector('.goal-plain-original').open;") is False
        original = page.eval("return document.querySelector('.goal-plain-original').textContent;")
        assert "工程師版原文" in original and "gate_test.py" in original, original
    finally:
        bg.save_reading_settings(project, {"explain": False, "translate": False, "fallback": False})
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_a_button_just_pressed_does_not_stay_behind_when_the_card_changes(env):
    """The card of an accepted stage became the "working" card, and the pressed accept button stayed on it."""
    page = open_page(env, "#/")
    try:
        page.wait_for("window.cccMorph")
        left = page.eval(
            "const box = document.createElement('div'); document.body.appendChild(box);"
            "box.innerHTML = '<div><p>pick one</p><button>review and accept</button></div>';"
            "box.querySelector('button').focus();"
            "cccMorph.morph(box, '<div><button>pause</button><button>change tool</button></div>');"
            "const found = [...box.querySelectorAll('button')].map((b) => b.textContent); box.remove(); return found;")
        assert left == ["pause", "change tool"], left
        # what a person is typing in is still never taken away
        kept = page.eval(
            "const box = document.createElement('div'); document.body.appendChild(box);"
            "box.innerHTML = '<div><textarea></textarea></div>';"
            "const field = box.querySelector('textarea'); field.focus(); field.value = 'half a sentence';"
            "cccMorph.morph(box, '<p>something else</p>');"
            "const found = box.querySelector('textarea')?.value || null; box.remove(); return found;")
        assert kept == "half a sentence", kept
        # a line above it going away (the model list arriving) does not take the cursor out of the box
        still, order = page.eval(
            "const box = document.createElement('div'); document.body.appendChild(box);"
            "const form = '<div id=\\'log\\'></div><form id=\\'f\\'><textarea></textarea></form>';"
            "box.innerHTML = '<p>reading</p><p>tool</p>' + form;"
            "const field = box.querySelector('textarea'); field.focus();"
            "cccMorph.morph(box, '<p>tool</p>' + form);"
            "const found = [document.activeElement === field, [...box.children].map((e) => e.tagName)];"
            "box.remove(); return found;")
        assert still and order == ["P", "DIV", "FORM"], (still, order)
    finally:
        page.close()


def test_a_chat_is_deleted_from_the_list_after_a_yes(env):
    bg = env["bg"]
    bg.authorize_project_web("demo", "demo")
    old = bg.create_chat("demo", "codex")["id"]
    keep = bg.create_chat("demo", "codex")["id"]
    page = open_page(env, f"#/p/demo/chat/{old}")
    try:
        button = f"document.querySelector('[data-chat-delete=\"{old}\"]')"
        page.wait_for(button)
        page.eval(f"{button}.click();")
        page.wait_for("document.querySelector('#modal-overlay h2')?.textContent.includes('刪除這個對話')")
        page.eval("document.getElementById('modal-cancel').click();")                     # a no keeps it
        assert page.eval(f"return Boolean({button});")
        page.eval(f"{button}.click();")
        page.wait_for("document.getElementById('modal-confirm')")
        page.eval("document.getElementById('modal-confirm').click();")
        page.wait_for(f"!{button} && document.querySelector('[data-chat-delete=\"{keep}\"]')")
        page.wait_for("location.hash === '#/p/demo/chat'")           # the open one went: a new chat is shown
    finally:
        page.close()
    left = [item["id"] for item in bg.list_chats("demo")]       # the browser tests share the project
    assert keep in left and old not in left, left


MARKDOWN_CASE = """# Progress
**11 of 15** stages passed, see `go test ./...` and src/**/*.go stays as it is.

- **passed**: core and CLI
- blocked:
  - Windows `**not bold**`
1. first
2. second

```
**raw** <b>tag</b>
```
<img src=x onerror="window.__owned=1"> [bad](javascript:alert(1)) [docs](https://example.com/a?b=1&c=2)
[file](/Users/me/app.go:7) [sneaky](https://e.com/"onmouseover="window.__owned=1)"""


def test_an_answer_shows_bold_and_lists_and_nothing_in_it_becomes_live_html(env):
    page = open_page(env, "#/")
    try:
        page.wait_for("window.cccMarkdown")
        seen = page.eval(
            "const esc = (v) => String(v).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')"
            ".replace(/\"/g,'&quot;').replace(/'/g,'&#39;');"
            f"const box = document.createElement('div'); box.innerHTML = cccMarkdown({json.dumps(MARKDOWN_CASE)}, esc);"
            "document.body.appendChild(box);"
            "const all = (q) => [...box.querySelectorAll(q)].map((e) => e.textContent);"
            "const result = {text: box.textContent, strong: all('strong'), code: all('code'), pre: all('pre'),"
            " ul: all('ul > li'), ol: all('ol > li'), links: [...box.querySelectorAll('a')].map((a) => [a.textContent,"
            " a.getAttribute('href'), a.getAttribute('rel'), a.attributes.length]),"
            " live: box.querySelectorAll('img, script, b, [onerror], [onmouseover]').length};"
            "box.remove(); return result;")
        assert seen["strong"][:3] == ["Progress", "11 of 15", "passed"], seen["strong"]
        assert "**" not in " ".join(seen["strong"]) and "src/**/*.go" in seen["text"], seen["text"]
        assert "go test ./..." in seen["code"] and "**not bold**" in seen["code"], seen["code"]
        assert any("passed: core and CLI" in item for item in seen["ul"]), seen["ul"]
        assert seen["ol"] == ["first", "second"], seen["ol"]
        assert seen["pre"] == ["**raw** <b>tag</b>"], seen["pre"]
        # nothing written in an answer becomes an element, a handler or a script link
        assert seen["live"] == 0 and page.eval("return window.__owned === undefined;")
        assert '<img src=x onerror="window.__owned=1">' in seen["text"]
        assert all(href.startswith("https://") and rel == "noopener noreferrer" and count == 3
                   for _, href, rel, count in seen["links"]), seen["links"]
        assert ["docs", "https://example.com/a?b=1&c=2", "noopener noreferrer", 3] in seen["links"], seen["links"]
        assert "javascript:alert(1)" in seen["text"] and "/Users/me/app.go:7" in seen["code"], seen["text"]
    finally:
        page.close()


def test_a_step_stopped_by_an_expired_sign_in_says_so_and_offers_the_button_that_fits(env, monkeypatch):
    bg = env["bg"]
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    bg.authorize_project_web("demo", "demo")
    chosen = bg.get_project_settings("demo")["workflow"]
    bg.configure_workflow("demo", "standard")        # a task on the step engine: it has steps that can be redone
    started = bg.start_project_request("demo", "Add the export button", adapter="fake")
    task = started["workstream"]["id"]
    bg.store.execute("UPDATE agent_executions SET status='FAILED', agent='claude', finished=?, error=? WHERE task_id=?", (
        "2030-01-01T00:00:00Z", "BridgeError: Claude exited 1: Failed to authenticate: OAuth session expired "
        "and could not be refreshed", task))
    signed_in = {"claude": False}
    monkeypatch.setattr("ccc_mcp.interfaces.web.provider_login_status", lambda: {
        "claude": {"installed": True, "logged_in": signed_in["claude"], "hint": None},
        "codex": {"installed": True, "logged_in": True, "hint": None}})
    page = open_page(env, f"#/p/demo/tasks/{task}")
    try:
        page.wait_for("document.querySelector('.task-next.sign-in')", 20)
        card = "document.querySelector('.task-next.sign-in')"
        shown = lambda selector: page.eval(f"const e = {card}.querySelector({selector!r}); return !!e && !e.hidden;")  # noqa: E731
        page.wait_for(f"{card}.querySelector('[data-signin-when=no]') && !{card}.querySelector('[data-signin-when=no]').hidden", 20)
        assert shown("a[href='#/settings/cli']") is True        # not signed in: the way to sign in
        assert shown("#task-signin-redo") is False          # and nothing that would only fail again
        assert "claude auth login" in page.eval(f"return {card}.textContent;")
        assert "查看技術紀錄" not in page.eval("return document.querySelector('.task-next-slot').textContent;")

        signed_in["claude"] = True                           # the person signs in; the card notices by itself
        page.wait_for(f"{card}.querySelector('#task-signin-redo') && !{card}.querySelector('#task-signin-redo').hidden", 30)
        assert shown("a[href='#/settings/cli']") is False

        before = bg.store.one("SELECT COUNT(*) AS n FROM agent_executions WHERE task_id=?", (task,))["n"]
        page.eval("document.getElementById('task-signin-redo').click(); return 1;")
        deadline = time.time() + PATIENCE
        while time.time() < deadline and bg.store.one(
                "SELECT COUNT(*) AS n FROM agent_executions WHERE task_id=?", (task,))["n"] <= before:
            time.sleep(0.2)
        assert bg.store.one("SELECT COUNT(*) AS n FROM agent_executions WHERE task_id=?", (task,))["n"] > before
    finally:
        page.close()
        # the step the button started must not stay active for the next test's request
        bg.store.execute("UPDATE agent_executions SET status='CANCELLED' WHERE task_id=? "
                         "AND status IN ('QUEUED', 'RUNNING')", (task,))
        bg.configure_workflow("demo", chosen)


def test_a_step_whose_model_was_refused_says_so_and_changes_the_model_in_two_presses(env, monkeypatch):
    bg = env["bg"]
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "_tool_installed", lambda *args: True)
    bg.authorize_project_web("demo", "demo")
    chosen = bg.get_project_settings("demo")["workflow"]
    bg.configure_workflow("demo", "standard")
    task = bg.start_project_request("demo", "Add the print button", adapter="fake")["workstream"]["id"]
    bg.store.execute("UPDATE agent_executions SET status='FAILED', agent='codex', finished=?, error=? WHERE task_id=?", (
        "2030-01-01T00:00:00Z", "AgentProcessError: Agent exited 1: {\"message\":\"The 'gpt-9-sol' model is not "
        "supported when using Codex with a ChatGPT account.\"}", task))
    page = open_page(env, f"#/p/demo/tasks/{task}")
    try:
        page.wait_for("document.querySelector('.task-next.bad-model')", 20)
        said = page.eval("return document.querySelector('.task-next.bad-model').innerText;")
        assert "Codex 用不了模型 gpt-9-sol" in said and "npm install -g @openai/codex@latest" in said
        assert "invalid_request" not in page.eval("return document.querySelector('.conversation-feed').innerText;")
        if shot := os.environ.get("MCP_SHOT"):
            page.eval("document.querySelector('.task-next.bad-model').scrollIntoView({block: 'center'}); return 1;")
            time.sleep(1)
            Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
        page.eval("document.querySelector('.task-next.bad-model [data-change-tool]').click(); return 1;")
        page.wait_for("document.querySelector('#task-model-fields [data-field=model]') && !document.querySelector('#modal-confirm').disabled")
        assert page.eval("return document.querySelector('#mf-1').value;") == "codex"       # the same tool to begin with
        assert "不要停在「預設」" in page.eval("return document.getElementById('modal-overlay').innerText;")
        before = bg.store.one("SELECT COUNT(*) AS n FROM agent_executions WHERE task_id=?", (task,))["n"]
        page.eval("document.querySelector('#task-model-fields [data-field=model]').value = 'gpt-ok';"
                  "document.querySelector('#modal-confirm').click(); return 1;")
        deadline = time.time() + PATIENCE
        count = lambda: bg.store.one("SELECT COUNT(*) AS n FROM agent_executions WHERE task_id=?", (task,))["n"]  # noqa: E731
        while time.time() < deadline and count() <= before:
            time.sleep(0.2)
        latest = bg.store.one("SELECT options FROM agent_executions WHERE task_id=? ORDER BY created DESC LIMIT 1", (task,))
        assert count() > before and '"model":"gpt-ok"' in latest["options"]      # done again, with the new model
    finally:
        page.close()
        bg.store.execute("UPDATE agent_executions SET status='CANCELLED' WHERE task_id=? "
                         "AND status IN ('QUEUED', 'RUNNING')", (task,))
        bg.configure_workflow("demo", chosen)


def test_a_role_can_be_moved_to_chatgpt_after_a_thinking_level_was_chosen_for_its_old_tool(env):
    bg = env["bg"]
    before = bg.get_project_settings("demo")
    bg.configure_workflow("demo", "standard")
    bg.configure_role("demo", "RD", "claude", effort="medium")
    page = open_page(env, "#/p/demo/overview")
    try:
        page.wait_for("document.querySelector('#team-card [data-step=\"2\"] [data-field=provider]')", 20)
        page.eval("const tool = document.querySelector('#team-card [data-step=\"2\"] [data-field=provider]');"
                  "tool.value = 'chatgpt'; tool.dispatchEvent(new Event('change', {bubbles: true})); return 1;")
        # nothing is left over from the old tool in the fields
        assert page.eval("return document.querySelector('#team-card [data-step=\"2\"] [data-field=effort]').value;") == ""
        page.eval("document.getElementById('team-save').click(); return 1;")
        deadline = time.time() + PATIENCE
        while time.time() < deadline and bg.get_project_settings("demo")["roles"]["RD"]["provider"] != "chatgpt":
            time.sleep(0.2)
        saved = bg.get_project_settings("demo")["roles"]["RD"]
        assert saved["provider"] == "chatgpt" and saved["effort"] is None and saved["model"] is None
    finally:
        page.close()
        bg.configure_workflow("demo", before["workflow"])
        old = before["roles"]["RD"]
        bg.configure_role("demo", "RD", old["provider"], old.get("model"), old.get("effort"), old.get("quota_fallback"))


def test_a_working_step_shows_that_it_is_really_running_and_notices_when_it_is_not(env, monkeypatch, tmp_path):
    bg = env["bg"]
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    bg.authorize_project_web("demo", "demo")
    chosen = bg.get_project_settings("demo")["workflow"]
    bg.configure_workflow("demo", "standard")
    started = bg.start_project_request("demo", "Add the import button", adapter="fake")
    task, execution = started["workstream"]["id"], started["first_execution"]["execution_id"]
    tool = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    options = json.loads(bg.store.one("SELECT options FROM agent_executions WHERE id=?", (execution,))["options"])
    from ccc_mcp.core.host_test_run import child_identity

    options.update(worker_spawned_at=(datetime.now(UTC) - timedelta(minutes=2)).isoformat(),
                   child=child_identity(tool.pid))
    bg.store.execute("UPDATE agent_executions SET status='RUNNING', agent='claude', options=? WHERE id=?",
                     (json.dumps(options), execution))
    lockfile = bg.home / "locks" / f"{execution}.lock"
    lockfile.parent.mkdir(exist_ok=True)
    lock = portalocker.Lock(lockfile, timeout=0)
    lock.acquire()
    page = open_page(env, f"#/p/demo/tasks/{task}")
    try:
        page.wait_for("document.querySelector('.alive-line:not([hidden]) .alive-dot.is-ok')", 30)
        assert str(tool.pid) in page.eval("return document.querySelector('.alive-line').textContent;")
        checked = "[...document.querySelectorAll('.alive-line small')].at(-1).textContent"
        first = page.eval(f"return {checked};")
        # the line is looked at again by itself: the time it was checked moves on
        page.wait_for(f"{checked} !== {first!r}", 30)

        lock.release()                                  # the worker dies; its record still says RUNNING
        tool.kill()
        tool.wait()
        page.wait_for("document.querySelector('.alive-line .alive-dot.is-gone')", 30)
    finally:
        page.close()
        try:
            lock.release()
        except Exception:
            pass
        tool.kill()
        bg.store.execute("UPDATE agent_executions SET status='CANCELLED' WHERE task_id=? "
                         "AND status IN ('QUEUED', 'RUNNING')", (task,))
        bg.configure_workflow("demo", chosen)


def test_a_chatgpt_step_says_it_waits_for_chatgpt_and_a_task_is_listed_and_renamed_by_one_line(env, monkeypatch):
    bg = env["bg"]
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    bg.authorize_project_web("demo", "demo")
    chosen = bg.get_project_settings("demo")["workflow"]
    bg.configure_workflow("demo", "standard")
    started = bg.start_project_request("demo", "Long background text that nobody wants as a name. More.",
                                       adapter="fake", title="Add the share button")
    task, execution = started["workstream"]["id"], started["first_execution"]["execution_id"]
    options = json.loads(bg.store.one("SELECT options FROM agent_executions WHERE id=?", (execution,))["options"])
    bg.store.execute("UPDATE agent_executions SET status='RUNNING', agent='chatgpt', adapter='interactive', options=? "
                     "WHERE id=?", (json.dumps({**options, "interactive": True}), execution))
    page = open_page(env, "#/p/demo/tasks")
    try:
        row = f"document.querySelector('[data-key=\"task:{task}\"]')"
        page.wait_for(f"{row} && {row}.textContent.includes('Add the share button')", 20)
        assert "Long background text" not in page.eval(f"return {row}.textContent;")
        assert "等待 ChatGPT 接手" in page.eval(f"return {row}.textContent;")

        page.eval(f"{row}.querySelector('[data-rename-task]').click(); return 1;")
        page.wait_for("document.querySelector('#mf-0')")
        page.eval("document.querySelector('#mf-0').value = '分享按鈕'; document.querySelector('#modal-confirm').click(); return 1;")
        page.wait_for(f"{row}.textContent.includes('分享按鈕')", 20)

        page.eval(f"location.hash = '#/p/demo/tasks/{task}'; return 1;")
        page.wait_for("document.querySelector('.chat-post.is-waiting')", 20)
        assert page.eval("return document.querySelector('.chat-post.is-typing');") is None
        assert page.eval("return document.querySelector('.task-title').textContent;") == "分享按鈕"
        assert "任務編號" in page.eval("return document.querySelector('.task-next-slot').textContent;")
        assert page.eval("return document.querySelector('.task-next-slot a').hash") == "#/settings/chatgpt"
        assert page.eval("return document.querySelector('#task-message-form').hidden")
        page.eval("document.querySelector('.task-more summary').click()")
        assert page.eval("return document.querySelector('#task-close').getClientRects().length > 0")
    finally:
        page.close()
        bg.store.execute("UPDATE agent_executions SET status='CANCELLED' WHERE task_id=? AND status IN ('QUEUED','RUNNING')", (task,))
        bg.configure_workflow("demo", chosen)


def test_a_review_gate_puts_the_choices_first_with_the_usual_one_green(env, monkeypatch):
    bg = env["bg"]
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    bg.authorize_project_web("demo", "demo")
    chosen = bg.get_project_settings("demo")["workflow"]
    bg.configure_workflow("demo", "standard")
    started = bg.start_project_request("demo", "Add the print button", adapter="fake")
    task = started["workstream"]["id"]
    bg.store.execute("UPDATE agent_executions SET status='SUCCEEDED' WHERE task_id=?", (task,))
    findings = [{"severity": "blocker", "claim": f"Problem number {n} " * 20} for n in range(7)]
    bg.store.execute(
        "INSERT INTO flow_escalations(id,project_id,task_id,step_index,role,reason,detail,adapter,fake_scenario,"
        "escalation,status,created) VALUES('ESC-ui','demo',?,3,'REVIEW','REVIEW still found blocking problems', ?,"
        "'fake','success','ask_user','OPEN','2030-01-01T00:00:00+00:00')", (task, json.dumps({"blocking": findings})))
    page = open_page(env, f"#/p/demo/tasks/{task}")
    try:
        page.wait_for("document.querySelector('.gate-decision')", 20)
        buttons = page.eval("return [...document.querySelectorAll('.gate-decision [data-gate-decision]')]"
                            ".map(b => [b.dataset.gateDecision, b.classList.contains('primary')]);")
        assert buttons == [["retry", True], ["proceed", False], ["stop", False]]
        # the buttons are in view without scrolling inside the card, however long the findings are
        assert page.eval("const card = document.querySelector('.gate-decision'); const b = card.querySelector('button');"
                         "return b.getBoundingClientRect().bottom <= card.getBoundingClientRect().bottom;") is True
        assert page.eval("return document.querySelector('.gate-points').open;") is False
        assert "ChatGPT" in page.eval("return document.querySelector('.gate-decision').textContent;")
        # it says which tool will do the fixing, from the task's own start, not today's team setting
        started_with = bg._task_agent_settings("demo", task, "RD")["provider"]
        note = page.eval("return document.querySelector('.gate-fixer').textContent;")
        assert {"claude": "Claude Code", "codex": "Codex", "chatgpt": "ChatGPT"}[started_with] in note, note
        # ChatGPT is told what to say when it has no tool for this
        assert "控制台" in bg.task_handoff("demo", task)["next_action"] or "console" in bg.task_handoff("demo", task)["next_action"]
    finally:
        page.close()
        bg.store.execute("UPDATE flow_escalations SET status='RESOLVED' WHERE id='ESC-ui'")
        bg.configure_workflow("demo", chosen)


def test_a_task_shows_its_own_ai_tools_and_one_role_can_be_moved_to_chatgpt(env, monkeypatch):
    bg = env["bg"]
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: True))
    _signed_in_tools(monkeypatch)
    monkeypatch.setattr("ccc_mcp.interfaces.web.provider_models", lambda refresh=False: {
        name: {"source": "cli", "efforts": ["low", "high"], "defaults": {},
               "models": [{"id": "opus", "label": "Opus", "efforts": []}]} for name in ("codex", "claude")})
    bg.authorize_project_web("demo", "demo")
    before = bg.get_project_settings("demo")
    bg.configure_workflow("demo", "standard")
    bg.configure_role("demo", "RD", "claude")
    started = bg.start_project_request("demo", "Add the archive button", adapter="fake")
    task = started["workstream"]["id"]
    page = open_page(env, f"#/p/demo/tasks/{task}")
    try:
        page.wait_for("document.querySelector('#task-change-tool')", 20)
        assert "Claude Code" in page.eval("return document.querySelector('.task-tools').textContent;")
        # the same button is in the card of the step under way, where the person is looking
        page.wait_for("document.querySelector('.task-next [data-change-tool]')", 20)
        page.eval("document.querySelector('.task-next [data-change-tool]').click(); return 1;")
        page.wait_for("document.querySelector('#mf-1')")
        page.eval("document.getElementById('modal-cancel').click(); return 1;")
        page.wait_for("!document.querySelector('#mf-1')")
        page.eval("document.getElementById('task-change-tool').click(); return 1;")
        page.wait_for("document.querySelector('#mf-0') && !document.getElementById('modal-confirm').disabled")
        # keeping a tool on this computer, its model and thinking level can be picked; ChatGPT's cannot
        assert page.eval("return document.querySelector('#task-model-fields [data-field=effort]').disabled;") is True
        page.eval("const r = document.getElementById('mf-0'); r.value = 'RD'; r.dispatchEvent(new Event('change'));"
                  "const t = document.getElementById('mf-1'); t.value = 'claude'; t.dispatchEvent(new Event('change')); return 1;")
        assert page.eval("return document.querySelector('#task-model-fields [data-field=effort]').disabled;") is False
        page.eval("document.querySelector('#task-model-fields [data-field=model]').value = 'opus';"
                  "document.querySelector('#task-model-fields [data-field=effort]').value = 'high';"
                  "document.getElementById('mf-2').checked = false; document.getElementById('modal-confirm').click(); return 1;")
        deadline = time.time() + PATIENCE
        while time.time() < deadline and bg._task_agent_settings("demo", task, "RD").get("effort") != "high":
            time.sleep(0.2)
        chosen = bg._task_agent_settings("demo", task, "RD")
        assert (chosen["provider"], chosen["model"], chosen["effort"]) == ("claude", "opus", "high")
        page.wait_for("!document.querySelector('#mf-0')")
        # and the dialog opens on what the role now uses
        page.wait_for("document.querySelector('.task-tools')?.textContent.includes('開發者 · Claude')", 30)
        page.eval("document.getElementById('task-change-tool').click(); return 1;")
        page.wait_for("document.querySelector('#mf-0') && !document.getElementById('modal-confirm').disabled")
        page.eval("const r = document.getElementById('mf-0'); r.value = 'RD'; r.dispatchEvent(new Event('change'));"
                  "const t = document.getElementById('mf-1'); t.value = 'claude'; t.dispatchEvent(new Event('change')); return 1;")
        page.wait_for("document.querySelector('#task-model-fields [data-field=effort]').value === 'high'")
        page.eval("document.getElementById('mf-1').value = 'chatgpt'; document.getElementById('mf-1').dispatchEvent(new Event('change'));"
                  "document.getElementById('mf-2').checked = false; document.getElementById('modal-confirm').click(); return 1;")
        deadline = time.time() + PATIENCE
        while time.time() < deadline and bg._task_agent_settings("demo", task, "RD")["provider"] != "chatgpt":
            time.sleep(0.2)
        assert bg._task_agent_settings("demo", task, "RD")["provider"] == "chatgpt"
        page.wait_for("document.querySelector('.task-tools').textContent.includes('開發者 · ChatGPT')", 30)
    finally:
        page.close()
        bg.store.execute("UPDATE agent_executions SET status='CANCELLED' WHERE task_id=? AND status IN ('QUEUED','RUNNING')", (task,))
        bg.configure_workflow("demo", before["workflow"])
        old = before["roles"]["RD"]
        bg.configure_role("demo", "RD", old["provider"], old.get("model"), old.get("effort"), old.get("quota_fallback"))


def test_a_skill_can_be_searched_for_picked_and_installed(env, monkeypatch):
    from ccc_mcp.adapters import skill_catalog

    asked = []
    monkeypatch.setattr(skill_catalog, "search", lambda words: {"query": words, "results": [
        {"name": "report-writer", "repo": "someone/tools", "installs": 12, "page": "",
         "installed": {"claude-code": False, "codex": False}},
        {"name": "<img src=x>", "repo": "a/b", "installs": 1, "page": "", "installed": {}}]})
    monkeypatch.setattr(skill_catalog, "install", lambda home, skill, tools, replace, log, repo=None, packages=None: (
        asked.append((skill, repo, tools, replace, packages)), {"id": skill, "packages": None})[-1])
    page = open_page(env, "#/skills")
    try:
        page.wait_for("document.getElementById('skill-search-form')", 20)
        page.eval("document.getElementById('skill-search-text').value = 'report';"
                  "document.getElementById('skill-search-form').requestSubmit(); return 1;")
        page.wait_for("document.querySelector('[data-found-install]')", 20)
        assert page.eval("return document.querySelector('#skill-search-results img');") is None   # text, not markup
        assert page.eval("return document.querySelector('.skill-search button').textContent.trim();") == "搜尋"
        page.eval("document.querySelector('[data-found-install]').click(); return 1;")
        page.wait_for("document.querySelector('#mf-3')")
        body = page.eval("return document.querySelector('.modal .body').textContent;")
        assert "github.com/someone/tools" in body and "~/.claude/skills/report-writer" in body
        assert "~/.gemini/skills/report-writer" in body
        assert page.eval("return document.querySelector('#mf-3').checked;") is False   # packages only when asked
        page.eval("document.getElementById('mf-1').checked = false; document.getElementById('mf-2').checked = false;"
                  "document.getElementById('modal-confirm').click(); return 1;")
        deadline = time.time() + PATIENCE
        while time.time() < deadline and not asked:
            time.sleep(0.2)
        assert asked == [("report-writer", "someone/tools", ["claude-code"], False, False)]
    finally:
        page.close()


def test_the_settings_page_exports_a_harness_and_imports_one_back(env, monkeypatch, tmp_path):
    user = tmp_path / "user"
    monkeypatch.setenv("HOME", str(user))
    monkeypatch.setenv("USERPROFILE", str(user))
    mine = user / ".claude" / "skills" / "ui-harness-demo"
    mine.mkdir(parents=True)
    (mine / "SKILL.md").write_text("---\nname: ui-harness-demo\n---\nDo it.\n", encoding="utf-8")
    pack = tmp_path / "pack.zip"
    env["bg"].export_harness({"global_skills": ["claude-code/ui-harness-demo"]}, pack)
    shutil.rmtree(mine)                                              # "another computer" without it

    page = open_page(env, "#/settings/backup")
    try:
        page.wait_for("document.getElementById('harness-export')", 20)
        card = page.eval("return document.getElementById('harness-card').textContent;")
        assert "你的個人化 harness" in card and "API 金鑰" in card
        page.eval("document.getElementById('harness-export').click(); return 1;")
        page.wait_for("document.querySelector('#modal-confirm')")
        assert "勾選要放進檔案的項目" in page.eval("return document.querySelector('.modal').textContent;")
        page.eval("document.getElementById('modal-cancel').click(); return 1;")

        root = page.send("DOM.getDocument")["root"]["nodeId"]
        node = page.send("DOM.querySelector", nodeId=root, selector="#harness-file")["nodeId"]
        page.send("DOM.setFileInputFiles", files=[str(pack)], nodeId=node)
        page.wait_for("document.querySelector('.modal') && document.querySelector('.modal').textContent.includes('ui-harness-demo')", 20)
        assert page.eval("return document.getElementById('mf-0').checked;") is True      # new here: ticked
        page.eval("document.getElementById('modal-confirm').click(); return 1;")
        deadline = time.time() + PATIENCE
        while time.time() < deadline and not (mine / "SKILL.md").is_file():
            time.sleep(0.2)
        assert (mine / "SKILL.md").is_file()
        page.wait_for("document.getElementById('harness-job').textContent.includes('匯入完成')", 20)
    finally:
        page.close()


def test_a_file_is_attached_to_a_chat_message_from_the_picker_and_by_paste(env, tmp_path, monkeypatch):
    bg = env["bg"]
    bg.authorize_project_web("demo", "demo")
    monkeypatch.setattr(CCCMCP, "spawn_chat_worker", lambda *args: None)
    # sending needs the chosen AI tool to be installed; nothing is run here, so the test does not depend on one
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: True))
    _signed_in_tools(monkeypatch)
    notes = tmp_path / "board-notes.txt"
    notes.write_text("numbers", encoding="utf-8")
    chat = bg.create_chat("demo", "codex")["id"]
    page = open_page(env, f"#/p/demo/chat/{chat}")
    try:
        page.wait_for("document.getElementById('chat-attach') && !document.getElementById('chat-attach').disabled", 20)
        root = page.send("DOM.getDocument")["root"]["nodeId"]
        node = page.send("DOM.querySelector", nodeId=root, selector="#chat-files")["nodeId"]
        page.send("DOM.setFileInputFiles", files=[str(notes)], nodeId=node)
        page.wait_for("document.querySelector('.chat-chip') && document.querySelector('.chat-chip').textContent.includes('board-notes.txt')"
                      " && document.querySelector('.chat-chip small').textContent.includes('KB')", 20)

        # a pasted picture becomes a second chip
        page.eval("""const data = new DataTransfer();
            data.items.add(new File([new Uint8Array([137, 80, 78, 71])], 'pasted.png', {type: 'image/png'}));
            document.getElementById('chat-text').dispatchEvent(new ClipboardEvent('paste', {clipboardData: data, bubbles: true, cancelable: true}));
            return 1;""")
        page.wait_for("document.querySelectorAll('.chat-chip').length === 2", 20)

        # removing one takes it from the page and from the waiting area
        page.eval("document.querySelector('[data-unattach=\"1\"]').click(); return 1;")
        page.wait_for("document.querySelectorAll('.chat-chip').length === 1", 20)

        page.eval("const t = document.getElementById('chat-text'); t.value = 'read this'; t.dispatchEvent(new Event('input', {bubbles: true}));"
                  "document.getElementById('chat-send').click(); return 1;")
        deadline = time.time() + PATIENCE
        while time.time() < deadline and not bg.store.one("SELECT 1 FROM chat_turns WHERE chat_id=?", (chat,)):
            time.sleep(0.2)
        turn = bg.store.one("SELECT attachments FROM chat_turns WHERE chat_id=?", (chat,))
        assert [item["name"] for item in json.loads(turn["attachments"])] == ["board-notes.txt"]
        page.wait_for("document.querySelector('.chat-item.is-attachment') && "
                      "document.querySelector('.chat-item.is-attachment').textContent.includes('board-notes.txt')", 20)
        assert page.eval("return document.querySelectorAll('.chat-chip').length;") == 0     # the waiting list was emptied
    finally:
        page.close()


def test_a_skill_is_allowed_for_chatgpt_only_after_saying_yes_in_the_dialog(env, tmp_path, monkeypatch):
    from ccc_mcp.adapters import skills as skill_registry

    folder = tmp_path / "global" / "deck-maker"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\nname: deck-maker\ndescription: Makes decks.\n---\nbody\n", encoding="utf-8")
    monkeypatch.setattr(skill_registry, "_provider_skill_roots", lambda: [("Claude Code", tmp_path / "global")])
    from ccc_mcp.service import CCCMCP as Service

    monkeypatch.setattr(Service, "_tool_installed", staticmethod(lambda provider: True))
    page = open_page(env, "#/skills")
    try:
        page.wait_for("document.querySelector('[data-chatgpt-skill=\"deck-maker\"]')", 90)
        page.eval("document.querySelector('[data-chatgpt-skill=\"deck-maker\"]').click(); return 1;")
        page.wait_for("document.querySelector('#modal-confirm')")
        assert "沒有沙盒" in page.eval("return document.querySelector('.modal').textContent;")
        assert env["bg"].skill_access() == {}, "nothing is allowed until the dialog is confirmed"
        assert page.eval("return document.querySelector('[data-chatgpt-skill=\"deck-maker\"]').checked;") is False
        page.eval("document.getElementById('modal-confirm').click(); return 1;")
        deadline = time.time() + PATIENCE
        while time.time() < deadline and "deck-maker" not in env["bg"].skill_access():
            time.sleep(0.2)
        assert env["bg"].skill_access()["deck-maker"]["tool"] == "claude"
        page.wait_for("document.querySelector('[data-chatgpt-skill=\"deck-maker\"]') && document.querySelector('[data-chatgpt-skill=\"deck-maker\"]').checked", 20)
        page.eval("document.querySelector('[data-chatgpt-skill=\"deck-maker\"]').click(); return 1;")      # turning off needs no dialog
        deadline = time.time() + PATIENCE
        while time.time() < deadline and env["bg"].skill_access():
            time.sleep(0.2)
        assert env["bg"].skill_access() == {}
    finally:
        page.close()
        env["bg"].set_skill_access  # the allow list lives in this test's home only


def test_an_installed_listed_skill_shows_it_is_allowed_for_chatgpt_and_which_ai_runs_it(env, tmp_path, monkeypatch):
    user = tmp_path / "user"
    monkeypatch.setenv("HOME", str(user))
    monkeypatch.setenv("USERPROFILE", str(user))
    folder = user / ".claude" / "skills" / "ppt-master"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\nname: ppt-master\ndescription: Makes decks.\n---\nbody\n", encoding="utf-8")
    from ccc_mcp.service import CCCMCP as Service

    monkeypatch.setattr(Service, "_tool_installed", staticmethod(lambda provider: True))
    env["bg"].set_skill_access("ppt-master", True, "codex")
    page = open_page(env, "#/skills")
    card = "document.querySelector('[data-builtin=\"ppt-master\"] [data-chatgpt-skill]')"
    try:
        page.wait_for(card, 90)
        assert page.eval(f"return {card}.checked;") is True, "an allowed skill must show as ticked"
        label = page.eval(f"return {card}.closest('label').textContent;")
        assert "Codex" in label and "由這個 AI 執行" in label
    finally:
        page.close()


def test_the_tasks_page_shows_a_skill_run_that_chatgpt_started_with_its_clock_and_latest_step(env):
    bg = env["bg"]
    project = "demo"
    chat = bg.create_chat(project, "claude")["id"]
    bg.store.execute("UPDATE chats SET origin='chatgpt', title='ChatGPT · deck-maker' WHERE id=?", (chat,))
    turn = "TURN-aaaaaaaaaaaa"
    stamp = "2026-01-01T00:00:00+00:00"
    started = now()
    bg.store.execute(
        "INSERT INTO chat_turns(id,chat_id,project_id,status,prompt,files,worker,cancel_requested,created) "
        "VALUES(?,?,?,'RUNNING','x','[]',?,0,?)", (turn, chat, project, json.dumps({"pid": os.getpid(), "create_time": psutil.Process().create_time()}), started))
    bg.store.execute("INSERT INTO chat_events(project_id,chat_id,turn_id,kind,text,created) VALUES(?,?,?,'tool',?,?)",
                     (project, chat, turn, "Read slide-outline.md", started))
    page = open_page(env, f"#/p/{project}/tasks")
    try:
        page.wait_for("document.querySelector('.skill-run')", 30)
        text = page.eval("return document.querySelector('.skill-run').textContent;")
        assert "deck-maker" in text and "Claude Code" in text and "Read slide-outline.md" in text and "1" in text
        assert page.eval("return !!document.querySelector('.skill-run [data-elapsed]');") is True
        assert page.eval("return document.querySelector('.skill-run a.btn').getAttribute('href');").endswith(f"/chat/{chat}")
    finally:
        bg.store.execute("UPDATE chat_turns SET status='FAILED', finished=? WHERE id=?", (stamp, turn))
        page.close()


def test_the_chat_page_offers_thinking_levels_for_a_model_that_lists_none_of_its_own(env, tmp_path, monkeypatch):
    from ccc_mcp.interfaces import web as web_module

    # the Claude CLI lists no levels per model: the picker must then offer the tool's own levels, not just "default"
    monkeypatch.setattr(web_module, "provider_models", lambda refresh=False: {
        "codex": {"source": "cli", "efforts": ["low", "high"], "defaults": {}, "models": []},
        "gemini": {"source": "cli", "efforts": [], "defaults": {},
                   "models": [{"id": "gemini-test", "label": "Gemini Test", "efforts": []}]},
        "claude": {"source": "cli", "efforts": ["low", "high", "max"], "defaults": {},
                   "models": [{"id": "sonnet", "label": "Sonnet (latest)", "efforts": []}]}})
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: True))
    _signed_in_tools(monkeypatch)
    page = open_page(env, "#/p/demo/chat")
    try:
        page.wait_for("document.getElementById('chat-tool')", 30)
        page.eval("const t = document.getElementById('chat-tool'); t.value = 'claude'; t.dispatchEvent(new Event('change', {bubbles: true})); return 1;")
        page.wait_for("document.getElementById('chat-model') && [...document.getElementById('chat-model').options].some((o) => o.value === 'sonnet')", 20)
        page.eval("const m = document.getElementById('chat-model'); m.value = 'sonnet'; m.dispatchEvent(new Event('change', {bubbles: true})); return 1;")
        page.wait_for("[...document.getElementById('chat-effort').options].length > 1", 20)
        assert page.eval("return [...document.getElementById('chat-effort').options].map((o) => o.value);") == ["", "low", "high", "max"]
        page.eval("const t=document.querySelector('#chat-tool'); t.value='gemini';"
                  "t.dispatchEvent(new Event('change', {bubbles:true}))")
        page.wait_for("document.querySelector('#chat-model option[value=gemini-test]')")
        assert page.eval("return document.querySelector('#chat-effort').disabled")
    finally:
        page.close()


def test_the_problems_count_and_page_belong_to_the_project_they_were_opened_from(env, tmp_path, monkeypatch):
    bg = env["bg"]
    # two projects: only "demo" has something put off
    other = tmp_path / "other-repo"
    other.mkdir()
    (other / "a.py").write_text("x = 1\n")
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=T", "-c", "user.email=t@e.invalid", "commit", "-q", "-m", "i"]):
        subprocess.run(["git", "-C", str(other), *args], check=True, capture_output=True)
    bg.register_project(other, "elsewhere", "x")
    bg.authorize_project_web("demo", "demo")
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command("demo", command)
    install_fake_cli(tmp_path, monkeypatch, always_revises=["REVIEW"], also_env=True)
    gid = bg.create_goal("demo", "Put off")["id"]
    bg.import_goal_plan("demo", gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal("demo", gid)["plan"]
    bg.approve_goal_web("demo", gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run("demo", gid, spawn=False)
    drive_goal(bg, run["id"])
    bg.defer_goal_issues("demo", run["id"])
    page = open_page(env, "#/p/elsewhere/tasks")
    try:
        page.wait_for("document.getElementById('open-backlog')", 30)
        time.sleep(1.5)
        assert page.eval("return document.getElementById('backlog-count').textContent.trim();") == ""      # nothing of its own
        page.eval("location.hash = '#/p/demo/tasks'; return 1;")
        page.wait_for("/\\(\\d+\\)/.test(document.getElementById('backlog-count')?.textContent || '')", 30)
        assert page.eval("return document.getElementById('open-backlog').getAttribute('href');") == "#/backlog/demo"
        page.eval("document.getElementById('open-backlog').click(); return 1;")
        page.wait_for("document.querySelector(\".backlog[data-project='demo']\")", 30)
        assert page.eval("return [...document.querySelectorAll('.backlog')].map((s) => s.dataset.project);") == ["demo"]
        # the other project's own link leads to an empty page, not to demo's problems
        page.eval("location.hash = '#/backlog/elsewhere'; return 1;")
        page.wait_for("document.querySelector('.empty')", 30)
        assert page.eval("return document.querySelectorAll('.backlog').length;") == 0
    finally:
        bg.cancel_goal_run("demo", run["id"])
        page.close()


def test_a_step_stopped_by_the_safety_check_lists_the_lines_and_a_person_can_let_them_through(env, monkeypatch):
    from ccc_mcp.infra.security import credential_findings

    bg = env["bg"]
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    bg.authorize_project_web("demo", "demo")
    chosen = bg.get_project_settings("demo")["workflow"]
    bg.configure_workflow("demo", "standard")
    # An earlier test of this file may leave a task unfinished, and the next request is a new round of that same
    # task: its oldest step is then not the one just started.
    bg.start_project_request("demo", "Left by an earlier test", adapter="fake")
    bg.store.execute("UPDATE agent_executions SET status='CANCELLED' WHERE status IN ('QUEUED','RUNNING')")
    started = bg.start_project_request("demo", "Add the export button", adapter="fake")
    task, execution = started["workstream"]["id"], started["first_execution"]["execution_id"]
    bg.store.execute("UPDATE agent_executions SET status='FAILED', finished=?, error=? WHERE id=?", (
        "2030-01-01T00:00:00Z", "CredentialDetected: Possible secret detected; remove credentials before saving", execution))
    line = "UPSTREAM_API_KEY = " + '"' + "abcd1234efgh5678ijkl" + '"'
    bg.keep_credential_findings(execution, credential_findings("+++ b/app/config.py\n+" + line))
    page = open_page(env, f"#/p/demo/tasks/{task}")
    try:
        page.wait_for("document.querySelector('.task-next.secret-stop')", 20)
        card = page.eval("return document.querySelector('.task-next.secret-stop').textContent;")
        assert "app/config.py" in card and "abcd1234" not in card and "這些是誤判" in card
        assert "送出意見" in page.eval("return document.getElementById('task-message-send').textContent;")
        before = bg.store.one("SELECT COUNT(*) AS n FROM agent_executions WHERE task_id=?", (task,))["n"]
        page.eval("document.getElementById('task-secret-allow').click(); return 1;")
        page.wait_for("document.querySelector('#modal-confirm')")
        assert not bg.allowed_credentials("demo"), "nothing passes until the person confirms"
        page.eval("document.getElementById('modal-confirm').click(); return 1;")
        deadline = time.time() + PATIENCE
        while time.time() < deadline and bg.store.one(
                "SELECT COUNT(*) AS n FROM agent_executions WHERE task_id=?", (task,))["n"] <= before:
            time.sleep(0.2)
        assert len(bg.allowed_credentials("demo")) == 1
        assert bg.store.one("SELECT COUNT(*) AS n FROM agent_executions WHERE task_id=?", (task,))["n"] > before
    finally:
        page.close()
        bg.store.execute("UPDATE agent_executions SET status='CANCELLED' WHERE task_id=? AND status IN ('QUEUED','RUNNING')", (task,))
        bg.store.execute("DELETE FROM credential_allowances")
        bg.configure_workflow("demo", chosen)


def test_a_steps_changes_are_listed_by_file_and_a_file_shows_its_lines(env):
    bg = env["bg"]
    project = "demo"
    task = bg.create_task(project, "show me what changed")["id"]
    began = now()
    path = f".memowagon/tasks/{task}/executions/EXEC-changes/CHANGES.diff"
    diff = ("diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n")
    bg.store.execute("INSERT INTO artifacts VALUES(?,?,?,?,?)", (project, path, diff, "x", now()))
    result = {"diff_reference": path, "untracked_files": ["new.py", "src/pkg/a.py", "src/pkg/b.py"],
              "new_file_contents": {"new.py": "<b>y</b>\n", "src/pkg/a.py": "a\n", "src/pkg/b.py": "b\n"}}
    bg.store.execute(
        "INSERT INTO agent_executions(id,project_id,task_id,agent,role,context_version,instruction,adapter,options,"
        "status,package,result,created,finished) VALUES('EXEC-changes',?,?,'codex','RD',1,'do','fake','{}',"
        "'SUCCEEDED','{}',?,?,?)", (project, task, json.dumps(result), began, (datetime.now(UTC) + timedelta(minutes=5)).isoformat()))
    # new.py was written while the step worked; app.py was not
    (env["repo"] / "new.py").write_text("<b>y</b>\n", encoding="utf-8")
    os.utime(env["repo"] / "app.py", (1_000_000_000, 1_000_000_000))
    page = open_page(env, f"#/p/{project}/tasks/{task}")
    try:
        page.wait_for("document.querySelector('[data-change-scope=\"all\"]')")
        assert page.eval("return [...document.querySelectorAll('.change-file')].map((b) => b.dataset.changeFile);") == ["new.py"]
        page.eval("document.querySelector('[data-change-scope=\"all\"]').click();")
        page.wait_for("document.querySelector('[data-change-file=\"new.py\"]')")
        assert page.eval("return [...document.querySelectorAll('.change-file .change-badge')]"
                         ".map((b) => b.textContent);") == ["M", "A", "A", "A"]
        assert page.eval("return document.querySelector('.change-lines tr.is-del td:last-child').textContent;") == "x = 1"
        page.eval("document.querySelector('[data-change-file=\"new.py\"]').click();")
        # a file's own markup is shown as text
        assert page.eval("return [...document.querySelectorAll('.change-lines tr.is-add td:last-child')]"
                         ".map((c) => c.textContent);") == ["<b>y</b>"]
        assert page.eval("return !document.querySelector('.change-lines b');")
        # by folder: each says how many files are under it, and folds away
        page.eval("document.querySelector('[data-change-mode=\"folders\"]').click();")
        assert page.eval("return document.querySelector('[data-change-folder=\"src/pkg/\"] .change-folder-count').textContent"
                         ".includes('2 個檔案');")
        page.eval("document.querySelector('[data-change-folder=\"src/pkg/\"]').click();")
        assert page.eval("return document.querySelector('[data-change-file=\"src/pkg/a.py\"]').getClientRects().length;") == 0
        page.eval("document.querySelector('[data-change-mode=\"list\"]').click();")
        assert page.eval("return document.querySelectorAll('.change-file').length;") == 4
    finally:
        page.close()
        (env["repo"] / "new.py").unlink(missing_ok=True)
        bg.cancel_task(project, task)


def test_a_saved_connection_is_filled_in_and_connects_without_typing_the_key(env, monkeypatch):
    from ccc_mcp.adapters.tunnel_client import credentials_path, save_connection_profile
    from ccc_mcp.interfaces import web

    tunnel = "tunnel_" + "a" * 32
    used = []
    monkeypatch.setattr(web, "prepare_tunnel_connection", lambda home, tunnel_id, api_key: used.append(
        (tunnel_id, api_key)) or {"client": "c", "profile": "p", "profile_dir": "d", "env": {}})

    async def started(self, *args):
        return None

    monkeypatch.setattr(web.ConnectionManager, "start", started)
    save_connection_profile(Path(env["home"]), tunnel, "rk-saved-value", "my mac")
    page = open_page(env, "#/settings")
    try:
        page.wait_for("document.getElementById('connect-tunnel-id')?.value")
        assert page.eval("return [document.getElementById('connect-name').value,"
                         " document.getElementById('connect-tunnel-id').value];") == ["my mac", tunnel]
        key = "document.getElementById('connect-api-key')"
        # not a password field, so the browser does not offer to fill it; the key itself never reaches the page
        assert page.eval(f"return [{key}.type, {key}.value, getComputedStyle({key}).webkitTextSecurity];") == [
            "text", "", "disc"]
        assert "已儲存" in page.eval(f"return {key}.placeholder;")
        assert "rk-saved-value" not in page.eval("return document.documentElement.outerHTML;")
        page.eval("document.querySelector('[data-connect-saved]').click();")
        deadline = time.monotonic() + PATIENCE
        while not used and time.monotonic() < deadline:
            time.sleep(0.1)
        assert used == [(tunnel, "rk-saved-value")]
    finally:
        page.close()
        credentials_path(Path(env["home"])).unlink(missing_ok=True)


def test_a_person_writes_a_card_of_their_own_and_it_lands_in_the_box(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    install_fake_cli(tmp_path, monkeypatch, always_revises=["REVIEW"])
    gid = bg.create_goal(project, "A problem only the person saw")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "PHASE_NEEDS_PERSON"
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-issues [data-add-issue]')")
        page.eval("document.querySelector('.goal-issues [data-add-issue]').click();")
        page.wait_for("document.querySelector('#mf-0')")
        page.eval("document.getElementById('mf-0').value = '按鈕按了沒反應'; document.getElementById('mf-1').value = '4';"
                  " document.getElementById('modal-confirm').click();")
        page.wait_for("document.querySelector('.goal-solve')?.textContent.includes('按鈕按了沒反應')", 30)
        assert page.eval("return document.querySelector('.goal-solve').textContent.includes('你開的卡');")
        shot = os.environ.get("CARD_SHOT")
        if shot:
            page.eval("document.querySelector('.goal-issues').scrollIntoView();")
            time.sleep(1)
            Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
        # taken out of the box it is a card like the others, and can be deleted
        page.eval("document.querySelector('.goal-solve [data-solve-remove]').click();")
        page.wait_for("document.querySelector('.goal-issue-list [data-remove-issue]')")
        page.eval("document.querySelector('.goal-issue-list [data-remove-issue]').click();")
        page.wait_for("document.getElementById('modal-confirm')?.textContent === '刪除'")
        page.eval("document.getElementById('modal-confirm').click();")
        page.wait_for("!document.querySelector('.goal-issues')?.textContent.includes('按鈕按了沒反應')", 30)
        assert not [i for i in bg.get_goal_run(project, run["id"])["issues"] if i["role"] == "person"]
        # sent: while it works the card is under "being worked on", with nothing to drag or press
        page.eval("document.querySelector('[data-add-issue]').click();")
        page.wait_for("document.querySelector('#mf-0')")
        page.eval("document.getElementById('mf-0').value = '路徑多了空格';"
                  " document.getElementById('modal-confirm').click();")
        page.wait_for("document.querySelector('.goal-solve [data-solve-send]:not([disabled])')", 30)
        page.eval("document.querySelector('.goal-solve [data-solve-send]').click();")
        page.wait_for("document.querySelector('.goal-inflight')?.textContent.includes('路徑多了空格')", 30)
        assert page.eval("const s = document.querySelector('.goal-inflight');"
                         " return [s.querySelectorAll('button').length, s.querySelectorAll('[draggable]').length];") == [0, 0]
        assert page.eval("return [...document.querySelectorAll('.goal-issue-list [draggable=\"true\"]')]"
                         ".every((card) => !card.textContent.includes('路徑多了空格'));")
        shot = os.environ.get("FLIGHT_SHOT")
        if shot:
            page.eval("document.querySelector('.goal-issues').scrollIntoView();")
            time.sleep(1)
            Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
    finally:
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_a_plan_that_failed_keeps_the_answer_and_sends_it_again_in_one_press(env, tmp_path, monkeypatch):
    """The person wrote a long answer, the new plan was refused, and the page showed an untouched card."""
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    install_fake_cli(tmp_path, monkeypatch, always_revises=["REVIEW"])
    gid = bg.create_goal(project, "A plan that fails")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "PHASE_NEEDS_PERSON"
    row = dict(bg.store.one("SELECT * FROM goal_runs WHERE id=?", (run["id"],)))
    [issue] = bg.get_goal_run(project, run["id"])["issues"]
    answer = "允許修正 ARTIFACT_PATH 筆誤"
    bg._event_now(row, "goal_run_revision_requested", {"goal_run_id": run["id"], "planning_run": "GRUN-bad"})
    bg._event_now(row, "goal_issues_sent", {"goal_run_id": run["id"], "sent": "plan", "answers": [], "items": [
        {**{k: issue[k] for k in ("id", "phase_id", "role", "text", "urgency", "rated", "environment")},
         "answer": answer, "target": None}]})
    bg.store.execute(
        "INSERT INTO goal_plan_runs(id,project_id,goal_id,seq,base_version,provider,adapter,settings,timeout,status,"
        "failure_kind,error,created,finished) VALUES('GRUN-bad',?,?,99,1,'codex','fake','{}',60,'FAILED',"
        "'INVALID_OUTPUT',?,?,?)",
        (project, gid, "Invalid Goal Plan: phase 2: 'bash' is a shell; give the program and its arguments directly",
         now(), now()))
    sent = []
    monkeypatch.setattr(CCCMCP, "solve_goal_issues", lambda self, p, r, answers, note="": sent.append(answers) or
                        {"sent": "plan"})
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('[data-resend-cards]')", 30)
        text = page.eval("return document.querySelector('.goal-next').textContent;")
        assert "原樣再送一次" in text and answer in text and "系統不接受" in text, text
        assert "上次送出沒成功" in page.eval("return document.querySelector('.goal-issues').textContent;")
        # into the box again, the answer comes back by itself
        page.eval("document.querySelector('.goal-issue-list [data-solve-add]').click();")
        page.wait_for("document.querySelector('[data-solve-text]')")
        assert page.eval("return document.querySelector('[data-solve-text]').value;") == answer
        shot = os.environ.get("FAILED_SHOT")
        if shot:
            page.eval("window.scrollTo(0, 150);")
            time.sleep(1)
            Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
        page.eval("document.querySelector('[data-resend-cards]').click();")
        deadline = time.monotonic() + PATIENCE
        while not sent and time.monotonic() < deadline:
            time.sleep(0.1)
        assert sent == [[{"id": issue["id"], "mode": "mine", "text": answer}]]
    finally:
        page.close()
        bg.cancel_goal_run(project, run["id"])


def test_a_test_that_fails_because_of_this_computer_can_be_skipped_from_the_card(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["fail"])
    bg.configure_test_command(project, command)
    install_fake_cli(tmp_path, monkeypatch)
    gid = bg.create_goal(project, "A missing tool")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, spawn=False)
    assert drive_goal(bg, run["id"])["can_skip_test"]
    skipped = []
    monkeypatch.setattr(CCCMCP, "skip_host_test", lambda self, p, r: skipped.append(r) or {})
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('[data-skip-test]')", 30)
        # in sight, not folded away, and never the green button
        assert page.eval("const b = document.querySelector('[data-skip-test]');"
                         "return !b.closest('details') && !b.classList.contains('primary');")
        shot = os.environ.get("SKIP_SHOT")
        if shot:
            page.eval("window.scrollTo(0, 150);")
            time.sleep(1)
            Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
        page.eval("document.querySelector('[data-skip-test]').click();")
        page.wait_for("[...document.querySelectorAll('button')].some((b) => b.textContent.trim() === '略過並繼續')")
        page.eval("[...document.querySelectorAll('button')].find((b) => b.textContent.trim() === '略過並繼續').click();")
        deadline = time.monotonic() + PATIENCE
        while not skipped and time.monotonic() < deadline:
            time.sleep(0.1)
        assert skipped == [run["id"]]
    finally:
        page.close()
        bg.cancel_goal_run(project, run["id"])


def test_an_mcp_server_is_searched_for_checked_and_installed_from_the_page(env, tmp_path, monkeypatch):
    from test_mcp_install import FAKE_SERVER, registry_answer

    from ccc_mcp.adapters import mcp_catalog

    server = tmp_path / "fake_mcp_server.py"
    server.write_text(FAKE_SERVER, encoding="utf-8")
    npx = tmp_path / "bin" / "npx"
    npx.parent.mkdir()
    npx.write_text(f"#!/bin/sh\nexec {sys.executable} {server}\n", encoding="utf-8")
    npx.chmod(0o755)
    if os.name == "nt":
        pytest.skip("the stand-in npx is a POSIX script")
    monkeypatch.setenv("PATH", f"{npx.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(mcp_catalog, "_fetch", lambda q: {"servers": [registry_answer("a/fake-mem")]})
    monkeypatch.setattr(mcp_catalog, "_fetch_stars", lambda repos: {})
    page = open_page(env, "#/skills")
    try:
        page.wait_for("document.getElementById('mcp-search-form')", 30)
        page.eval("document.getElementById('mcp-search-text').value = 'mem';"
                  "document.getElementById('mcp-search-form').requestSubmit(); return 1;")
        page.wait_for("document.querySelector('[data-mcp-found]')", 20)
        shot = os.environ.get("MCP_SHOT")
        if shot:
            page.eval("document.getElementById('mcp-search-form').scrollIntoView(); window.scrollBy(0, -120); return 1;")
            time.sleep(1)
            Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
        page.eval("document.querySelector('[data-mcp-found]').click(); return 1;")
        page.wait_for("document.querySelector('#modal-confirm')")
        assert "fake-mem 1.0.0" in page.eval("return document.querySelector('.modal .body').textContent;")
        page.eval("document.getElementById('modal-confirm').click(); return 1;")
        page.wait_for("document.querySelector('#mcp-pick-confirm')", 40)
        assert page.eval("return document.querySelectorAll('[data-tool]:checked').length;") == 0    # nothing by itself
        page.eval("document.querySelector('[data-tool]').click(); document.getElementById('mcp-pick-confirm').click(); return 1;")
        deadline = time.monotonic() + PATIENCE
        while time.monotonic() < deadline and "fake-mem" not in env["bg"].effective_mcp_servers("demo"):
            time.sleep(0.2)
        saved = env["bg"].effective_mcp_servers("demo")["fake-mem"]
        assert saved["args"] == ["-y", "fake-mem@1.0.0"] and saved["allowed_tools"] == ["list_projects"]
        assert saved["source"] == "registry:a/fake-mem"        # so the page can mark it as from the market
    finally:
        page.close()
        if "fake-mem" in env["bg"].effective_mcp_servers("demo"):
            env["bg"].remove_mcp_server("demo", "fake-mem")


def test_a_skill_of_only_writing_is_given_to_chatgpt_directly_after_saying_yes(env, tmp_path, monkeypatch):
    from ccc_mcp.adapters import skills as skill_registry

    for name, extra in (("tidy-words", None), ("deck-programs", "make.py")):
        folder = tmp_path / "global" / name
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: d\n---\nbody\n", encoding="utf-8")
        if extra:
            (folder / extra).write_text("print(1)\n", encoding="utf-8")
    monkeypatch.setattr(skill_registry, "_provider_skill_roots", lambda: [("Claude Code", tmp_path / "global")])
    shared = lambda: [s["id"] for s in skill_registry.list_skills(env["home"])]      # noqa: E731
    box = "document.querySelector('[data-share-skill=\"tidy-words\"]')"
    page = open_page(env, "#/skills")
    try:
        page.wait_for(box, 30)
        assert page.eval("return document.querySelector('[data-share-skill=\"deck-programs\"]');") is None
        assert "ChatGPT 自己做不到" in page.eval("return document.querySelector('.my-skills').textContent;")
        shot = os.environ.get("SHARE_SHOT")
        if shot:
            page.eval(f"{box}.scrollIntoView({{block: 'center'}}); return 1;")
            time.sleep(1)
            Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
        page.eval(f"{box}.click(); return 1;")
        page.wait_for("document.querySelector('#modal-confirm')")
        assert "tidy-words" not in shared(), "nothing before the dialog is confirmed"
        page.eval("document.getElementById('modal-confirm').click(); return 1;")
        page.wait_for(f"{box} && {box}.checked", 20)
        assert "tidy-words" in shared()
        page.eval(f"{box}.click(); return 1;")
        deadline = time.monotonic() + PATIENCE
        while time.monotonic() < deadline and "tidy-words" in shared():
            time.sleep(0.2)
        assert "tidy-words" not in shared()
    finally:
        page.close()


def test_skills_installed_from_the_market_are_marked_apart_from_those_already_there(env, tmp_path, monkeypatch):
    import json

    user = tmp_path / "user"
    monkeypatch.setenv("HOME", str(user))
    monkeypatch.setenv("USERPROFILE", str(user))
    for name in ("aaa-by-hand", "zzz-from-market"):
        folder = user / ".claude" / "skills" / name
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: d\n---\nbody\n", encoding="utf-8")
    record = Path(env["home"]) / "skill-installs.json"
    before = record.read_text(encoding="utf-8") if record.is_file() else None
    record.write_text(json.dumps({"zzz-from-market": {"repo": "someone/tools", "tools": ["claude-code"]}}), encoding="utf-8")
    page = open_page(env, "#/skills")
    try:
        page.wait_for("document.querySelector('[data-more=\"zzz-from-market\"]')", 30)
        rows = page.eval("return [...document.querySelectorAll('.my-skills .skill-row')]"
                         ".map((r) => [r.dataset.more, r.classList.contains('is-market'), r.querySelector('summary').textContent]);")
        mine = [row for row in rows if row[0] in ("aaa-by-hand", "zzz-from-market")]
        assert [row[:2] for row in mine] == [["zzz-from-market", True], ["aaa-by-hand", False]], rows
        assert "市集安裝" in mine[0][2] and "市集安裝" not in mine[1][2]
    finally:
        page.close()
        record.write_text(before, encoding="utf-8") if before is not None else record.unlink()


def test_the_tasks_list_stays_short_ended_work_apart_and_searchable(env):
    bg = env["bg"]
    bg.authorize_project_web("demo", "demo")
    made = []
    for n in range(14):                       # an untouched task would be reused by the next create
        made.append(bg.create_task("demo", f"short list item {n}")["id"])
        bg.store.execute("UPDATE tasks SET state='COMPLETED' WHERE project_id='demo' AND id=?", (made[-1],))
    for task in made[12:]:
        bg.store.execute("UPDATE tasks SET state='IMPLEMENTING' WHERE project_id='demo' AND id=?", (task,))
    assert len(set(made)) == 14
    page = open_page(env, "#/p/demo/tasks")
    rows = "[...document.querySelectorAll('[data-work-pane=\"{}\"] .work-single[data-key^=\"task:\"]')]"
    try:
        page.wait_for(f"document.querySelector('[data-key=\"task:{made[-1]}\"]')", 30)
        assert page.eval("return document.getElementById('work-panel').hidden;")       # the form is not in the way
        assert page.eval("return document.querySelector('[data-work-pane=\"done\"]').hidden;")
        keys = page.eval(f"return {rows.format('open')}.map((r) => r.dataset.key);")
        assert f"task:{made[-1]}" in keys and f"task:{made[0]}" not in keys
        page.eval("document.querySelector('[data-work-view=\"done\"]').click(); return 1;")
        assert page.eval("return !document.querySelector('[data-work-pane=\"done\"]').hidden;")
        before = page.eval(f"return {rows.format('done')}.length;")
        assert before <= 10 and page.eval("return !!document.querySelector('[data-work-more]');")
        page.eval("document.querySelector('[data-work-more]').click(); return 1;")
        assert page.eval(f"return {rows.format('done')}.length;") > before
        # a search finds it wherever it is
        page.eval("document.querySelector('[data-work-view=\"open\"]').click();"
                  "const box = document.getElementById('work-search'); box.value = 'short list item 3';"
                  "box.dispatchEvent(new Event('input')); return 1;")
        found = page.eval("return [...document.querySelectorAll('.work-pane:not([hidden]) .work-single')].map((r) => r.dataset.key);")
        assert found == [f"task:{made[3]}"], found
        page.eval("document.getElementById('work-new-toggle').click(); return 1;")
        assert page.eval("return !document.getElementById('work-panel').hidden && document.activeElement.id === 'work-text';")
    finally:
        page.close()
        for task in made:
            bg.store.execute("UPDATE tasks SET state='CANCELLED' WHERE project_id='demo' AND id=?", (task,))


def test_a_server_that_could_not_download_is_not_reported_as_a_lost_console(env):
    page = open_page(env, "#/p/demo/skills")
    said = page.eval("""return window.cccI18n.error('/x/bin/some-mcp is not a working stdio MCP server: it printed:\\\\n'
        + 'download failed (<urlopen error [SSL: CERTIFICATE_VERIFY_FAILED]>)', 400);""")
    assert said.startswith("some-mcp ") and "憑證" in said and "控制台" not in said
    assert "控制台" in page.eval("return window.cccI18n.error('Failed to fetch');")
    assert "控制台" in page.eval("return window.cccI18n.error('Load failed');")
    page.close()


def test_checking_a_new_server_shows_its_download_and_cancelling_stops_it(env, monkeypatch, tmp_path):
    from ccc_mcp.adapters import mcp_servers

    # a server that is still fetching its program: it says so, then holds a growing file open in a temporary folder
    server = tmp_path / "slow-mcp.py"
    server.write_text(
        "import sys, tempfile, time\n"
        "print('slow-mcp: downloading v1', file=sys.stderr, flush=True)\n"
        "with tempfile.NamedTemporaryFile() as part:\n"
        "    part.write(b'x' * 2_000_000); part.flush()\n"
        "    time.sleep(120)\n", encoding="utf-8")
    found = {"name": "slow-mcp", "client": "Claude Code", "source_file": str(server), "transport": "stdio",
             "command": sys.executable, "args": [str(server)], "has_env": False}
    monkeypatch.setattr(mcp_servers, "discover", lambda root=None: [found])
    page = open_page(env, "#/skills")
    page.wait_for("document.querySelector('[data-install]')", 30)
    page.eval("document.querySelector('[data-install]').click(); return 1;")
    page.wait_for("document.querySelector('.mcp-check-state')?.textContent.includes('1.9 MB')", 30)
    shown = page.eval("return document.getElementById('modal-overlay').innerText;")
    assert "正在下載" in shown and "slow-mcp: downloading v1" in shown and "4 分鐘" in shown
    if shot := os.environ.get("MCP_SHOT"):
        Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))

    page.eval("document.getElementById('mcp-check-cancel').click(); return 1;")
    deadline = time.time() + PATIENCE
    while mcp_servers.checking() and time.time() < deadline:
        time.sleep(0.2)
    assert mcp_servers.checking() == {}                 # the download did not carry on behind the closed dialog
    assert page.eval("return !!document.getElementById('modal-overlay');") is False
    page.close()


def test_a_server_prepared_in_the_background_offers_its_tools_when_ready(env, monkeypatch):
    from ccc_mcp.adapters import mcp_servers

    found = {"name": "away-mcp", "client": "Claude Code", "source_file": sys.executable, "transport": "stdio",
             "command": sys.executable, "args": [], "has_env": False}
    ready = threading.Event()

    def probe(command, args):
        ready.wait(PATIENCE)
        return [{"name": "look", "description": "Look", "read_only": True}]

    monkeypatch.setattr(mcp_servers, "discover", lambda root=None: [found])
    monkeypatch.setattr(mcp_servers, "probe_tools", probe)
    page = open_page(env, "#/skills")
    page.wait_for("document.querySelector('[data-install]')", 30)
    page.eval("document.querySelector('[data-install]').click(); return 1;")
    page.wait_for("document.querySelector('.mcp-check-away')")
    page.eval("document.querySelector('.mcp-check-away').click(); return 1;")
    page.wait_for("document.querySelector('.mcp-dock') && !document.getElementById('modal-overlay')")
    page.eval("location.hash = '#/tasks'; return 1;")           # the person gets on with something else
    page.wait_for("document.querySelector('.mcp-dock .load-bar')")
    if shot := os.environ.get("MCP_SHOT"):
        time.sleep(1.5)
        Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))

    ready.set()
    page.wait_for("document.querySelector('.mcp-dock').innerText.includes('準備好了')")
    page.eval("document.querySelector('.mcp-dock .btn.primary').click(); return 1;")
    page.wait_for("document.querySelector('#mcp-pick-confirm') && !document.querySelector('.mcp-dock')")
    assert "look" in page.eval("return document.querySelector('.tool-list').innerText;")
    page.close()


def test_adding_a_role_asks_only_what_the_role_is_and_leaves_the_ai_to_the_workflow(env):
    page = open_page(env, "#/p/demo/overview")
    try:
        page.wait_for("document.getElementById('team-new-role')", 30)
        page.eval("document.getElementById('team-new-role').click(); return 1;")
        page.wait_for("document.getElementById('role-name')")
        shown = page.eval("return document.getElementById('modal-overlay').innerText;")
        assert "它做哪一種工作？" in shown and "要用哪個 AI 來做，之後在工作流裡選。" in shown
        assert "Claude Code" not in shown and "Codex" not in shown and "進階" not in shown
        if shot := os.environ.get("MCP_SHOT"):
            time.sleep(1)
            Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
        page.eval("document.getElementById('modal-cancel').click(); return 1;")
    finally:
        page.close()


def test_the_project_memory_page_is_read_and_changed_in_plain_words(env):
    bg = env["bg"]
    before = bg.project_memory("demo")
    page = open_page(env, "#/p/demo/overview")
    try:
        page.wait_for("document.querySelector('.project-tabs a[href=\\'#/p/demo/memory\\']')", 30)
        page.eval("document.querySelector('.project-tabs a[href=\\'#/p/demo/memory\\']').click(); return 1;")
        page.wait_for("document.querySelector('[data-memory=add-rule]')", 30)
        shown = page.eval("return document.querySelector('#sheet .content').innerText;")
        assert "AI 一定要遵守的事" in shown and "內建，不能刪" in shown and "現在做到哪" in shown

        assert "共用上下文" in shown and "看下一個 AI 會收到什麼" in shown
        page.eval("document.querySelector('[data-handoff]').click(); return 1;")
        page.wait_for("document.getElementById('memory-document-close')", 30)
        assert "交接摘要" in page.eval("return document.querySelector('.memory-document-body').innerText;")
        page.eval("document.getElementById('memory-document-close').click(); return 1;")

        page.eval("document.querySelector('[data-memory=add-rule]').click(); return 1;")
        page.wait_for("document.querySelector('#modal-overlay textarea')")
        page.eval("document.querySelector('#modal-overlay textarea').value = '畫面文字用白話中文 <b>x</b>';"
                  "document.getElementById('modal-confirm').click(); return 1;")
        page.wait_for("document.querySelector('[data-memory=edit-rule]')", 30)
        assert "畫面文字用白話中文 <b>x</b>" in page.eval("return document.querySelector('#sheet .content').innerText;")
        assert page.eval("return !!document.querySelector('.memory-list b');") is False
        assert bg.project_memory("demo")["rules"][-1]["text"] == "畫面文字用白話中文 <b>x</b>"
        if shot := os.environ.get("MCP_SHOT"):
            time.sleep(1)
            Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))

        page.eval("document.querySelector('[data-memory=remove-rule]').click(); return 1;")
        page.wait_for("document.getElementById('modal-confirm')")
        page.eval("document.getElementById('modal-confirm').click(); return 1;")
        page.wait_for("!document.querySelector('[data-memory=edit-rule]') && document.querySelector('[data-memory=add-rule]')", 30)
        assert [r["id"] for r in bg.project_memory("demo")["rules"]] == [r["id"] for r in before["rules"]]
        if shot := os.environ.get("MEMORY_TOP_SHOT"):
            bg.create_task("demo", "Show what the roles saved")
            page.eval("location.reload(); return 1;")
            page.wait_for("document.querySelector('[data-document]')", 30)
            time.sleep(1)
            Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
    finally:
        page.close()


def test_the_console_takes_a_real_picture_of_the_page_on_screen_and_saves_it_into_the_project(env):
    bg = env["bg"]
    bg.authorize_project_web("demo", "demo")
    page = open_page(env, "#/p/demo/memory")
    saved = Path(env["repo"]) / "docs" / "assets" / "screenshots" / "from-the-button-zh.png"
    # the console under test starts the browser; a browser cannot start with the made-up user folder of these tests
    with patch.dict(os.environ, real_environment(), clear=True):
        _check_the_button(page, saved)


def _check_the_button(page, saved):
    try:
        page.wait_for("document.getElementById('take-picture')", 30)
        page.eval("document.getElementById('take-picture').click(); return 1;")
        page.wait_for("document.getElementById('modal-overlay') && document.querySelectorAll('#modal-overlay input')[0]")
        page.eval("document.querySelector('#modal-overlay input').value = 'docs/assets/screenshots/from-the-button-zh.png';"
                  "document.getElementById('modal-confirm').click(); return 1;")
        deadline = time.time() + 90
        while not saved.is_file() and time.time() < deadline:
            time.sleep(0.5)
        assert saved.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" and saved.stat().st_size > 20_000     # a real picture of a page
        page.wait_for("document.querySelector('#modal-overlay .shot-preview')", 30)           # shown at once
    finally:
        page.close()
        saved.unlink(missing_ok=True)


def test_an_english_console_with_a_chinese_writing_project_says_so_and_switches_it_in_one_press(env):
    bg = env["bg"]
    bg.configure_language("demo", "zh-TW")
    page = open_page(env, "#/p/demo/overview")
    try:
        page.wait_for("document.getElementById('ui-locale')", 30)
        page.eval("const s = document.getElementById('ui-locale'); s.value = 'en';"
                  "s.dispatchEvent(new Event('change')); return 1;")
        page.wait_for("document.getElementById('language-switch')", 30)
        said = page.eval("return document.getElementById('language-notice').innerText;")
        assert "writes in 繁體中文" in said and "Switch the AI team to English" in said
        # The notice reads the project language independently of the console preference POST.
        deadline = time.monotonic() + 30
        while bg.console_language() != "en" and time.monotonic() < deadline:
            time.sleep(0.1)
        assert bg.console_language() == "en"
        page.eval("document.getElementById('language-switch').click(); return 1;")
        deadline = time.time() + 30
        while bg.get_project_settings("demo")["language"] != "en" and time.time() < deadline:
            time.sleep(0.2)
        assert bg.get_project_settings("demo")["language"] == "en"
        page.wait_for("!document.getElementById('language-notice')", 30)
    finally:
        page.eval("const s = document.getElementById('ui-locale'); s.value = 'zh-TW';"
                  "s.dispatchEvent(new Event('change')); return 1;")
        bg.configure_language("demo", "zh-TW")
        bg.set_console_language("zh-TW")
        page.close()


def test_a_card_shows_its_plain_wording_with_the_original_under_it(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    install_fake_cli(tmp_path, monkeypatch, always_revises=["REVIEW"], also_env=True)
    gid = bg.create_goal(project, "Cards in English")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "PHASE_NEEDS_PERSON"
    language = bg.get_project_settings(project)["language"]
    # the cards are English and the project writes Chinese: each has been translated already
    cards = bg.get_goal_run(project, run["id"])["issues"]
    stored = {bg._translation_key(language, card["text"]): f"譯文：{card['text'][:20]}" for card in cards}
    path, _ = bg._translation_files(project)
    path.write_text(json.dumps(stored), encoding="utf-8")
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelectorAll('.goal-issue-list .goal-issue').length === 1")
        from ccc_mcp.core.plain import wants_plain

        wanted = sum(wants_plain(card) for card in cards)
        assert wanted >= 1
        assert page.eval("return [...document.querySelectorAll('.goal-issue-text')].filter((e) => e.textContent.startsWith('譯文：')).length;") == wanted
        page.eval("document.querySelector('.goal-issue-original').closest('details').open = true;")
        assert "AI 的原話" in page.eval("return document.querySelector('.goal-issue-original').innerText;")
    finally:
        page.close()
        path.unlink(missing_ok=True)


def test_a_running_stage_shows_its_own_steps_as_a_bar_with_the_current_one_marked(env, tmp_path, monkeypatch):
    """A long wait gave no sign of which step was running or whether anything was."""
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    install_fake_cli(tmp_path, monkeypatch)
    gid = bg.create_goal(project, "Steps")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    for name in ("spawn_goal_worker", "spawn_phase_worker", "spawn_worker"):
        monkeypatch.setattr(CCCMCP, name, lambda *args: None)
    run = bg.start_goal_run(project, gid, spawn=False)
    for _ in range(6):
        bg.step_goal_run(run["id"])
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-steps')")
        page.wait_for("document.querySelector('.goal-issues [data-add-issue]')")
        assert page.eval("""const progress = document.querySelector('.goal-next').getBoundingClientRect();
            const cards = document.querySelector('.goal-issues').getBoundingClientRect();
            return document.querySelectorAll('[data-add-issue]').length === 1 &&
                (innerWidth > 1000 ? cards.left >= progress.right : cards.top >= progress.bottom);""")
        assert page.eval("return document.querySelectorAll('.goal-steps-bar li').length;") == 4
        assert page.eval("return document.querySelectorAll('.goal-steps-bar li.is-now').length;") == 1
        assert "第 1 步（共 4 步）" in page.eval("return document.querySelector('.goal-steps-text').innerText;")
        assert page.eval("return document.querySelector('.goal-steps-bar li.is-now span').innerText;") == "系統分析師"
        page.send("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=False)
        page.eval("document.querySelector('.goal-issues').scrollIntoView({block:'center', behavior:'instant'})")
        page.wait_for("document.querySelector('.goal-issues').getBoundingClientRect().top >= "
                      "document.querySelector('.goal-next').getBoundingClientRect().bottom")
    finally:
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_the_stop_page_says_where_the_run_is_and_shows_urgency_as_a_lamp(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    install_fake_cli(tmp_path, monkeypatch, always_revises=["REVIEW"], also_env=True)
    gid = bg.create_goal(project, "Where am I")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "PHASE_NEEDS_PERSON"
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelectorAll('.goal-issue-list .goal-issue').length === 1")
        # where the run is: which stage, how many are left, how many tries before it stops
        progress = page.eval("return document.querySelector('.goal-progress').innerText;")
        assert "第 1 / 1 個階段" in progress and "已嘗試 2 次" in progress and "反覆遇到相同問題，系統會暫停" in progress
        assert page.eval("return document.querySelectorAll('.goal-progress-bar li').length;") == 1
        # urgency is a lamp of four lights that goes from orange to red, with its words
        lamps = page.eval("return [...document.querySelectorAll('.goal-issue-list .goal-lamp[data-lamp]')].map((e) => [e.dataset.lamp, e.querySelectorAll('i.on').length, e.innerText.trim()]);")
        assert lamps and all(int(level) == lit and words for level, lit, words in lamps)
        colours = page.eval("return [...document.querySelectorAll('.goal-issue-list .goal-lamp[data-lamp]')].map((e) => getComputedStyle(e).color);")
        assert len(set(colours)) == len(set(level for level, _, _ in lamps))
        # each card says in words whether it holds the stage
        kinds = page.eval("return [...document.querySelectorAll('.goal-issue-kind')].map((e) => e.innerText);")
        assert any("修好之前" in kind or "不會卡住" in kind for kind in kinds)
    finally:
        page.close()


def test_a_text_that_looks_like_a_secret_is_a_warning_that_says_where_and_the_person_sends_it_anyway(env):
    bg = env["bg"]
    key = "sk-" + "abcdefghijklmnopqrstuvwxyz123456"
    page = open_page(env, "#/p/demo/memory")
    try:
        page.wait_for("document.querySelector('[data-memory=add-rule]')", 30)
        page.eval("document.querySelector('[data-memory=add-rule]').click(); return 1;")
        page.wait_for("document.querySelector('#modal-overlay textarea')")
        page.eval(f"document.querySelector('#modal-overlay textarea').value = 'Keep the setup note short.\\nexport KEY={key} before starting.';"
                  "document.getElementById('modal-confirm').click(); return 1;")
        page.wait_for("document.getElementById('secret-send')", 30)
        shown = page.eval("return document.getElementById('secret-overlay').innerText;")
        assert "可能含有密碼或金鑰" in shown and "API 金鑰（sk-）" in shown and "export KEY=" in shown
        assert key not in shown and "仍要送出" in shown and "回去修改" in shown
        # "Go back and edit" lands on the place in the text that was being written
        assert page.eval("return document.activeElement.id === 'secret-edit';")
        page.eval("document.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape'}));")
        page.wait_for("!document.getElementById('secret-overlay')")
        selected = page.eval("const box = document.querySelector('#modal-overlay textarea');"
                             "return box.value.slice(box.selectionStart, box.selectionEnd);")
        assert selected.strip() == key                        # exactly the part to take out
        page.eval("document.getElementById('modal-confirm').click(); return 1;")
        page.wait_for("document.getElementById('secret-send')", 30)
        page.eval("document.getElementById('secret-send').click(); return 1;")
        deadline = time.time() + 30
        while not any(key in rule["text"] for rule in bg.project_memory("demo")["rules"]) and time.time() < deadline:
            time.sleep(0.2)
        assert any(key in rule["text"] for rule in bg.project_memory("demo")["rules"])
    finally:
        page.close()
        memory = bg.project_memory("demo")
        bg.save_project_memory("demo", memory["version"], {"rules": [r for r in memory["rules"] if not r["locked"] and key not in r["text"]]})



def test_the_green_button_sends_the_answer_and_the_cards_in_the_box_in_one_press(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    install_fake_cli(tmp_path, monkeypatch, always_revises=["REVIEW"], also_env=True)
    gid = bg.create_goal(project, "One press")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run(project, gid, spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "PHASE_NEEDS_PERSON"
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelectorAll('.goal-issue-list .goal-issue').length === 1")
        page.eval("document.querySelector('[data-solve-add]').click();")
        page.wait_for("document.querySelectorAll('.goal-solve .goal-issue').length === 1")
        card = page.eval("return document.querySelector('.goal-solve .goal-issue-text').textContent;")
        # this stop's green button carries the stage on by itself: the box goes with that very press
        page.eval("document.querySelector('[data-next-assume]').click();")
        deadline = time.time() + 30
        notes = []
        while not notes and time.time() < deadline:
            notes = [r["content"] for r in bg.store.all("SELECT content FROM task_interventions WHERE action='user_message'")
                     if card.split()[0] in r["content"] and "Deal with these items now" in r["content"]]
            time.sleep(0.2)
        assert notes, "the card in the box was sent by the green button"
        page.wait_for("document.querySelectorAll('.goal-solve .goal-issue').length === 0", 30)   # looked at again, not once
    finally:
        page.close()


def test_the_chat_page_shows_what_is_left_and_what_a_reply_used(env, tmp_path, monkeypatch):
    bg = env["bg"]
    bg.authorize_project_web("demo", "demo")
    folder = tmp_path / "codex" / "sessions" / "2030" / "01" / "01"
    folder.mkdir(parents=True)
    (folder / "rollout-2030-01-01T00-00-00-t1.jsonl").write_text(json.dumps({
        "timestamp": "2030-01-01T00:00:00Z", "type": "event_msg", "payload": {"type": "token_count", "info": None,
        "rate_limits": {"primary": {"used_percent": 1.0, "window_minutes": 300, "resets_at": 4_000_000_000},
                        "secondary": {"used_percent": 92.0, "window_minutes": 10080, "resets_at": 4_000_000_000}}}}) + "\n")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    chat = bg.create_chat("demo", "codex")["id"]
    with bg.store.transaction() as conn:
        bg._chat_event(conn, "demo", chat, "turn-1", "usage", json.dumps({
            "tool": "codex", "turn": {"input": 303954, "cached": 261632, "output": 1313},
            "context": {"used": 54700, "window": 475000}, "quota": None}))
    page = open_page(env, f"#/p/demo/chat/{chat}")
    try:
        page.wait_for("document.querySelector('.chat-quota') && document.querySelector('.chat-item.is-usage')")
        quota = page.eval("return document.querySelector('.chat-quota').textContent;")
        assert "5 小時額度" in quota and "剩 99%" in quota and "每週額度" in quota and "剩 8%" in quota, quota
        assert "重置" in quota and "沒有剩餘 token 數" in quota, quota
        assert page.eval("return document.querySelectorAll('.chat-quota-bar.is-low').length;") == 1
        line = page.eval("return document.querySelector('.chat-item.is-usage').textContent;")
        meter = page.eval("return document.querySelector('#agent-meter summary').textContent;")
        assert "99%" in meter and "420.3k" in meter
        assert "本輪用量 305.3k Token" in meter  # cached reads are already part of input
        page.eval("document.querySelector('#agent-meter summary').click();")
        page.wait_for("document.querySelector('#agent-meter .meter-panel').textContent.includes('8%')")
        page.eval("window.cccMeter.context('claude',JSON.stringify({tool:'codex',context:{used:2,window:400}}));")
        assert "398" not in page.eval("return document.querySelector('#agent-meter summary').textContent;")
        page.eval("location.hash='#/tasks';")
        page.wait_for("!document.querySelector('#agent-meter summary').textContent.includes('420.3k')")
        assert "304.0k" in line and "1.3k" in line and "475.0k" in line and "12%" in line, line
        assert not page.eval("return !!document.querySelector('.chat-item.is-error');")
    finally:
        page.close()


def test_chat_credit_precision_and_missing_usage_survive_model_switch(env):
    bg = env["bg"]
    bg.authorize_project_web("demo", "demo")
    chat = bg.create_chat("demo", "codex")["id"]
    # A transcript can contain replies from multiple providers and older SDKs.
    reports = [
        {"copilot": {"provider": "github", "nano_aiu": 1250000000}},
        {"copilot": {"provider": "github", "nano_aiu": 0}},
        {"copilot": {"provider": "github", "nano_aiu": 1, "partial": True}},
        {"copilot": {"provider": "github"}},
        {"copilot": {"provider": "vscode"}},
        {"turn": {"input": 0, "cached": 0, "output": 0}},
        {"turn": {"input": 1200, "cached": 0, "output": 43}},
    ]
    with bg.store.transaction() as conn:
        for index, report in enumerate(reports):
            bg._chat_event(conn, "demo", chat, f"turn-{index}", "usage", json.dumps(report))
    page = open_page(env, f"#/p/demo/chat/{chat}")
    try:
        selector = "document.querySelectorAll('.chat-item.is-usage')"
        page.wait_for(f"{selector}.length === {len(reports)}")
        lines = page.eval(f"return Array.from({selector}, item => item.textContent);")
        assert "1.25 AI 點數" in lines[0] and "0 AI 點數" in lines[1]
        assert "部分" in lines[2] and "0.000000001" in lines[2]
        assert "GitHub Copilot" in lines[3] and "VS Code" in lines[4]
        assert all("0" not in line for line in lines[3:6])
        assert "1.2k" in lines[6] and "43" in lines[6]
    finally:
        page.close()


def test_the_goal_page_shows_what_is_left_and_what_the_goal_used(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "demo"
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["fail"])
    bg.configure_test_command(project, command)
    gid = bg.create_goal(project, "How much did it take")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_plain_worker", lambda *args: None)
    folder = tmp_path / "codex" / "sessions" / "2030" / "01" / "01"
    folder.mkdir(parents=True)
    (folder / "rollout-2030-01-01T00-00-00-t1.jsonl").write_text(json.dumps({
        "timestamp": "2030-01-01T00:00:00Z", "type": "event_msg", "payload": {"type": "token_count", "info": None,
        "rate_limits": {"primary": {"used_percent": 40.0, "window_minutes": 300, "resets_at": 4_000_000_000}}}}) + "\n")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    run = bg.start_goal_run(project, gid, adapter="fake", pm_scenario="needs_human", spawn=False)
    drive_goal(bg, run["id"])
    task = bg.store.one("SELECT task_id FROM goal_phase_runs WHERE goal_id=?", (gid,))["task_id"]
    bg.store.execute("UPDATE agent_executions SET result=? WHERE task_id=?", (json.dumps({"invocation": {"usage": {
        "canonical": {"fields": {"input_uncached": 1_000_000, "cache_read": 0, "output_visible": 2000}}}}}), task))
    page = open_page(env, f"#/p/{project}/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-usage .chat-quota')", 20)
        shown = page.eval("return document.querySelector('.goal-usage').textContent;")
        assert "剩 60%" in shown and "這個目標累計" in shown and "M" in shown, shown
        # a background update of the page does not wipe it
        page.eval("location.hash = location.hash; return 1;")
        time.sleep(3)
        assert "這個目標累計" in page.eval("return document.querySelector('.goal-usage').textContent;")
    finally:
        bg.cancel_goal_run(project, run["id"])
        page.close()


def test_create_project_from_a_folder_and_reopen_at_its_siblings(env, tmp_path):
    root = tmp_path.resolve()
    parent = root / "projects here"
    parent.mkdir()
    (root / ".hidden").mkdir()
    bg = env["bg"]
    bg.store.execute("INSERT OR REPLACE INTO operator_settings VALUES ('last_project_parent',?)", (str(root),))
    page = open_page(env, "#/")

    def click(selector):
        page.eval("document.querySelector(%r).click()" % selector)

    try:
        page.wait_for("document.querySelector('#btn-create-project')")
        click("#btn-create-project")
        page.wait_for("document.querySelector('[data-dir=\"projects here\"]')")
        assert not page.eval("return !!document.querySelector('[data-dir=\".hidden\"]')")
        page.eval("const id=document.querySelector('#mf-0'); id.value='我的網站'; id.dispatchEvent(new Event('input'))")
        assert page.eval("return document.querySelector('#modal-confirm').disabled && "
                         "document.querySelector('#mf-0').getAttribute('aria-invalid') === 'true'")
        assert page.eval("return document.querySelector('#mf-2').checked")
        page.eval("const id=document.querySelector('#mf-0'); id.value='picked-project'; id.dispatchEvent(new Event('input'))")
        click('[data-dir="projects here"]')
        page.wait_for("document.querySelector('#mf-1').value === %s" % json.dumps(str(parent / "picked-project")))
        click("#modal-confirm")
        page.wait_for("location.hash.includes('picked-project')", 20)
        assert (parent / "picked-project" / ".git").is_dir()
        assert bg.get_project_access("picked-project")["mode"] == "read-write"
        page.eval("location.hash='#/'")
        page.wait_for("document.querySelector('#btn-add-project')")
        for button in ("#btn-add-project", "#btn-create-project"):
            click(button)
            page.wait_for("document.querySelector('[data-dir=\"picked-project\"]')")
            assert page.eval("return document.querySelector('#folder-path').value") == str(parent)
            click("#modal-cancel")
    finally:
        page.close()
        bg.store.execute("DELETE FROM operator_settings WHERE key='last_project_parent'")


def test_first_task_stops_before_dispatch_and_keeps_the_request(env, tmp_path, monkeypatch):
    bg = env["bg"]
    project = "first-disabled"
    bg.create_project(project, str(tmp_path / project), profile="chatgpt-only")
    page = open_page(env, f"#/p/{project}/tasks")
    try:
        page.wait_for("document.querySelector('#work-route')")
        page.eval("""
            const input = document.querySelector('#work-text');
            input.value = 'Fix one typo';
            input.dispatchEvent(new Event('input'));
            const route = document.querySelector('#work-route');
            route.value = 'task';
            route.dispatchEvent(new Event('change'));
            document.querySelector('#work-start').click();
        """)
        page.wait_for("document.querySelector('#work-authorize')")
        page.eval("document.querySelector('#work-authorize').click()")
        page.wait_for("document.querySelector('.permission-details')")
        page.eval(f"document.querySelector('#mf-0').value='{project}';document.querySelector('#modal-confirm').click()")
        page.wait_for("!document.querySelector('#modal-overlay')")
        assert page.eval("return document.querySelector('#work-text').value") == "Fix one typo"
        page.eval("document.querySelector('#work-start').click()")
        page.wait_for("""document.querySelector('#work-error a[href="#/settings/chatgpt"]')""")
        assert not bg.list_tasks(project)
        assert page.eval("return !document.querySelector('#work-start.primary') && !!document.querySelector('#work-error .primary')")
        monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda name: name == "codex"))
        monkeypatch.setattr("ccc_mcp.interfaces.web.provider_login_status", lambda: {
            "codex": {"installed": True, "logged_in": False}
        })
        page.eval(f"location.hash='#/p/{project}/chat'")
        page.wait_for("document.querySelector('#chat-send:disabled') && document.querySelector('.chat-blocker a')")
        assert page.eval("return document.querySelector('.chat-blocker a').hash") == "#/settings/cli-codex"
        assert not bg.list_chats(project)
    finally:
        page.close()


def test_unavailable_provider_links_to_its_login_and_switches_without_starting_work(env, tmp_path, monkeypatch):
    bg, project = env["bg"], "new-role"
    bg.create_project(project, str(tmp_path / project), profile="chatgpt-only")
    bg.authorize_project_web(project, project)
    bg.configure_workflow(project, "standard")
    bg.configure_workflow_selection(project, "fixed")
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda t: t in ("codex", "claude")))
    tools = {t: {"installed": True, "logged_in": False, "hint": None} for t in ("codex", "claude")}
    monkeypatch.setattr("ccc_mcp.interfaces.web.provider_login_status", lambda: tools)
    chat = bg.create_chat(project, "codex")["id"]
    page = open_page(env, f"#/p/{project}/chat/{chat}")
    try:
        page.wait_for("document.querySelector('.chat-blocker .primary')")
        assert page.eval("return document.querySelectorAll('.chat-intro dt').length") == 3
        page.eval("document.querySelector('.chat-blocker details').open=true;"
                  "document.querySelector('.chat-blocker a[href$=cli-claude]').click()")
        page.wait_for("document.activeElement.closest('#provider-login-claude') && !document.querySelector('#set-cli').hidden")
        tools["claude"]["logged_in"] = True
        page.eval(f"location.hash='#/p/{project}/chat/{chat}'")
        page.wait_for("document.querySelector('.chat-blocker button[data-use-ai=claude]')")
        page.eval("document.querySelector('.chat-blocker button[data-use-ai=claude]').click()")
        page.wait_for("!document.querySelector('.chat-blocker') && document.querySelector('#chat-send:enabled')")
        assert bg.get_chat(project, chat)["tool"] == "claude"
        page.eval(f"location.hash='#/p/{project}/tasks'")
        page.wait_for("document.querySelector('#work-start')")
        page.eval("document.querySelector('#work-route').value='task';"
                  "document.querySelector('#work-text').value='Fix typo';document.querySelector('#work-start').click()")
        page.wait_for("document.querySelector('#work-error button[data-use-ai=claude]')")
        assert page.eval("return document.querySelectorAll('#work-error .primary').length") == 1
        page.eval("document.querySelector('#work-error button[data-use-ai=claude]').click()")
        page.wait_for("document.querySelector('#work-error').textContent===''")
        assert bg.get_project_settings(project)["roles"]["SA"]["provider"] == "claude"
        assert page.eval("return document.querySelector('#work-text').value") == "Fix typo"
        assert not bg.list_tasks(project)
    finally:
        page.close()


def test_settings_switches_sections_without_losing_drafts_or_mixing_chat_with_cli(env):
    page = open_page(env, "#/settings")
    try:
        page.wait_for("document.querySelector('#connect-name')")
        page.eval("document.querySelector('#connect-name').value='Draft';"
                  "document.querySelector('.settings-nav [data-jump=set-cli]').click()")
        assert page.eval("return location.hash") == "#/settings/cli"
        assert page.eval("return [...document.querySelectorAll('.settings-section')].filter("
                         "p => p.getClientRects().length).map(p => p.id)") == ["set-cli"]
        page.eval("document.querySelector('#set-cli [data-jump=set-chat]').click()")
        assert page.eval("return document.querySelector('#remote-chat').open && !document.querySelector('#set-chat').hidden")
        page.eval("document.querySelector('.settings-nav [data-jump=set-chatgpt]').click()")
        assert page.eval("return document.querySelector('#connect-name').value") == "Draft"
        page.eval("document.querySelector('.settings-nav [data-jump=set-assistant]').click()")
        page.wait_for("document.querySelector('.assistant-stepbtn')")
        page.eval("document.querySelector('[data-jump=agent-step-permissions]').click()")
        assert page.eval("return document.querySelector('#agent-step-model').hidden && "
                         "document.querySelector('#agent-step-permissions').getClientRects().length > 0")
    finally:
        page.close()


def test_meter_discards_expired_percentages_and_accepts_new_claude_reports(env, monkeypatch):
    old = {"kind": "weekly", "used_percent": 91, "resets_at": 100, "captured_at": 80}
    monkeypatch.setattr(env["app"].state.bridge, "agent_usage", lambda: {"claude": {"windows": [old]}})
    page = open_page(env, "#/settings")
    try:
        page.wait_for("document.querySelector('#agent-meter summary')?.textContent.includes('尚未回報') && "
                      "document.querySelector('#agent-meter summary').textContent.includes('已重設')")
        page.eval("document.querySelector('#agent-meter summary').click()")
        page.wait_for("document.querySelector('.meter-panel').textContent.includes('尚無新回報')")
        assert "9%" not in page.eval("return document.querySelector('#agent-meter').textContent")
        page.eval("window.cccMeter.context('claude',JSON.stringify({tool:'claude',"
                  "turn:{input:191311,cached:188642,output:1971},context:{used:65140,window:1000000}}),"
                  "{claude:{windows:[{kind:'five_hour',status:'allowed'}]}})")
        assert page.eval("return !document.querySelector('#agent-meter .meter-track')")
        meter = page.eval("return document.querySelector('#agent-meter summary').textContent")
        assert "未回報比例" in meter and "本輪用量 193.3k Token" in meter and "對話空間剩 934.9k Token" in meter
        assert "/usage" in page.eval("return document.querySelector('.meter-panel').textContent")
        page.eval("window.cccMeter.context('claude',JSON.stringify({tool:'claude',turn:{input:0,output:0}}))")
        assert page.eval("return document.querySelector('.meter-chat strong').textContent") == "本輪用量 0 Token"
        page.eval("window.cccMeter.context(null,null,{claude:{windows:[{kind:'five_hour',used_percent:13}]}})")
        assert "87%" in page.eval("return document.querySelector('#agent-meter summary').textContent")
        assert not page.eval("return !!document.querySelector('.meter-chat')")
    finally:
        page.close()


def test_claude_plan_arriving_after_chat_options_updates_the_meter_and_open_dialog(env, monkeypatch):
    bridge = env["app"].state.bridge
    plan = bridge.claude_plan
    ready = threading.Event()
    latest = time.time()
    status = {"kind": "five_hour", "status": "allowed", "captured_at": latest - 20}
    monkeypatch.setattr(bridge, "_cli_quota", lambda tool: {"windows": [status]} if tool == "claude" else None)
    monkeypatch.setattr(plan, "_windows", {})

    def refresh():
        if ready.wait(20):
            plan._windows = {
                name: dict(kind=name, used_percent=used, resets_at=latest + 600, captured_at=latest)
                for name, used in [("five_hour", 2), ("weekly", 27)]
            }

    monkeypatch.setattr(plan, "refresh", refresh)
    chat = env["bg"].create_chat("demo", "claude")["id"]
    page = open_page(env, f"#/p/demo/chat/{chat}")
    try:
        page.wait_for("document.querySelector('#chat-claude-quota') && "
                      "document.querySelector('#agent-meter summary').textContent.includes('未回報比例')")
        page.eval("document.querySelector('#chat-settings-toggle').click()")
        ready.set()
        page.wait_for("document.querySelector('#agent-meter summary').textContent.includes('98%') && "
                      "document.querySelector('#chat-claude-quota').textContent.includes('73%')")
        assert page.eval("return document.querySelector('#chat-options').matches(':modal')")
        page.eval("document.querySelector('#chat-options-close').click();document.querySelector('#agent-meter summary').click()")
        page.wait_for("document.querySelector('.meter-panel').textContent.includes('73%')")
    finally:
        ready.set()
        page.close()


def test_version_card_updates_the_active_cli_and_refreshes_the_model_picker(env, monkeypatch):
    from ccc_mcp.adapters import cli_updates, model_catalog

    providers = {"claude": {"installed": True, "logged_in": True}, "codex": {"installed": False}}
    monkeypatch.setattr("ccc_mcp.interfaces.web.provider_login_status", lambda: providers)
    info = {"installed": True, "current": "1.0.0", "latest": "1.1.0", "newer": True, "kind": "native",
            "checked_at": "2026-12-12T12:30:00Z", "file_time": "2026-12-10T01:00:00Z"}
    monkeypatch.setattr(cli_updates, "status", lambda *args: info)
    refreshed = []

    def catalog(refresh):
        refreshed.append(refresh)
        return {p: model_catalog._fallback(p, "") for p in providers}

    def upgrade(*args):
        info.update(current="1.1.0", newer=False)
        return {"result": "updated", "info": info}

    monkeypatch.setattr("ccc_mcp.interfaces.web.provider_models", catalog)
    monkeypatch.setattr(cli_updates, "update", upgrade)
    page = open_page(env, "#/settings/cli")
    try:
        page.wait_for("document.querySelector('[data-cli-update]')")
        assert page.eval("return document.querySelectorAll('[data-cli-times] time').length") == 2
        page.eval("document.querySelector('[data-cli-update]').click()")
        page.wait_for("document.querySelector('[data-cli-version]')?.dataset.version === '1.1.0'")
        page.wait_for("performance.getEntriesByType('resource').some(e => e.name.includes('provider-models?refresh'))")
        assert True in refreshed
        page.eval("location.hash='#/p/demo/overview'")
        page.wait_for("document.querySelector('.team-step [data-field=provider]')")
        page.eval("const p=document.querySelector('.team-step [data-field=provider]'); p.value='claude';"
                  "p.dispatchEvent(new Event('change',{bubbles:true}))")
        page.wait_for("document.querySelector('.team-step option[value=haiku]')")
        assert page.eval("return !!document.querySelector('.team-step option[value=claude-haiku-5-5]')")
    finally:
        page.close()


def test_cli_updates_queue_both_cards_even_when_the_first_fails(env, monkeypatch):
    from ccc_mcp.adapters import cli_updates

    providers = {p: {"installed": True, "logged_in": True} for p in ("codex", "claude")}
    monkeypatch.setattr("ccc_mcp.interfaces.web.provider_login_status", lambda: providers)
    info = {p: {"installed": True, "current": "1.0.0", "latest": "1.1.0", "newer": True,
                "kind": "native"} for p in providers}
    monkeypatch.setattr(cli_updates, "status", lambda bridge, provider, refresh=False: info[provider])
    first = threading.Event()
    release = threading.Event()
    calls = []

    def upgrade(bridge, managers, provider):
        calls.append(provider)
        if provider == "codex":
            first.set()
            assert release.wait(20)
            return {"result": "failed"}
        info[provider].update(current="1.1.0", newer=False)
        return {"result": "updated", "info": info[provider]}

    monkeypatch.setattr(cli_updates, "update", upgrade)
    page = open_page(env, "#/settings/cli")
    try:
        page.wait_for("document.querySelectorAll('[data-cli-update]').length === 2")
        page.eval("document.querySelector('#provider-login-codex [data-cli-update]').click()")
        assert first.wait(10)
        page.eval("document.querySelector('#provider-login-claude [data-cli-update]').click()")
        page.wait_for("document.querySelector('#provider-login-claude [data-cli-version]').textContent"
                      ".match(/Queued|已排入/)")
        assert calls == ["codex"]
        release.set()
        page.wait_for("document.querySelector('#provider-login-claude [data-cli-version]').dataset.version === '1.1.0'")
        page.wait_for("document.querySelector('#provider-login-codex [data-cli-update]:enabled')")
        assert calls == ["codex", "claude"]
    finally:
        release.set()
        page.close()


def test_goal_delivery_settings_persist_only_for_this_goal(env):
    bg = env["bg"]
    goal = bg.create_goal("demo", "Prepare an archive for a trusted project")
    page = open_page(env, "#/p/demo/tasks/%s" % goal["id"])
    try:
        page.wait_for("document.querySelector('#goal-delivery:enabled')")
        page.eval("const e=document.querySelector('#goal-delivery'); e.value='smart'; "
                  "e.dispatchEvent(new Event('change'))")
        page.wait_for("document.querySelector('#goal-delivery:enabled')?.value === 'smart'")
        page.eval("document.querySelector('#goal-local-tools').click()")
        page.wait_for("document.querySelector('#goal-local-tools:enabled')?.checked")
        current = bg.get_goal("demo", goal["id"])
        assert bg.goal_role_settings("demo", current)["local_tools"]
        other = bg.create_goal("demo", "Another goal with independent settings")
        assert not bg.goal_role_settings("demo", bg.get_goal("demo", other["id"]))["local_tools"]
    finally:
        page.close()


@pytest.fixture
def isolated_model_settings(env):
    """Remove test endpoints before another chat inherits one as its default."""
    from ccc_mcp.adapters.runtime_profiles import Profiles

    profiles = Profiles(env["home"])
    original = {p["id"] for p in profiles.state()["profiles"]}
    yield
    added = [p for p in profiles.state()["profiles"] if p["id"] not in original]
    # Imported models reference a network, so remove them first.
    for profile in sorted(added, key=lambda p: p["kind"] != "model"):
        profiles.remove(profile["id"])


@pytest.mark.usefixtures("isolated_model_settings")
def test_builtin_model_can_be_saved_from_the_console(env):
    page = open_page(env, "#/settings/assistant")
    page.wait_for("document.querySelector('.assistant-stepbtn[data-jump=agent-step-model]')")
    page.eval("document.querySelector('.assistant-stepbtn[data-jump=agent-step-model]').click()")
    page.wait_for("document.querySelector('#runtime-settings [data-op=model]')?.getClientRects().length")
    page.eval("""document.querySelector('#runtime-settings [data-op=model]').click();
        const f = document.querySelector('#agent-edit form');
        f.elements.name.value='Test endpoint';
        f.elements.url.value='http://example.invalid/v1';
        f.elements.model.value='local-test';
        f.requestSubmit();""")
    page.wait_for("document.querySelector('#runtime-settings [data-op=edit]')")
    assert env["bg"].builtin_models()[0]["label"] == "Test endpoint"
    page.close()


def test_saved_report_can_be_checked_without_dispatching_or_restarting(env, tmp_path, monkeypatch):
    from ccc_mcp.worker import run_execution

    bg = env["bg"]
    bg.authorize_project_web("demo", "demo")
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command("demo", command)
    gid = bg.create_goal("demo", "Saved handoff")["id"]
    bg.import_goal_plan("demo", gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal("demo", gid)["plan"]
    bg.approve_goal_web("demo", gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    for name in ("spawn_goal_worker", "spawn_phase_worker", "spawn_worker"):
        monkeypatch.setattr(CCCMCP, name, lambda *args: None)
    monkeypatch.setattr(CCCMCP, "goal_stall_seconds", -1)
    run = bg.start_goal_run("demo", gid, adapter="fake", spawn=False)
    bg.step_goal_run(run["id"])
    phase = bg.store.one("SELECT * FROM goal_phase_runs WHERE goal_run_id=?", (run["id"],))
    task = phase["task_id"]
    for _ in range(15):
        row = bg.store.one("SELECT id,role FROM agent_executions WHERE task_id=? AND status='QUEUED'", (task,))
        if row:
            run_execution(bg, row["id"])
            if row["role"] == "RD":
                break
        bg.step_phase_run(phase["id"])
    assert bg.get_goal_run("demo", run["id"])["current"]["handoff"]["next_role"] == "REVIEW"
    wakes = []
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda self, key: wakes.append(key))
    page = open_page(env, f"#/p/demo/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-next-actions .btn.primary')?.innerText.includes('只查看狀態')")
        assert "程式碼審查員尚未開始" in page.eval("return document.querySelector('.goal-next').innerText")
        page.eval("document.querySelector('.goal-next-actions .btn.primary').click()")
        page.wait_for("document.body.innerText.includes('這次查詢沒有啟動')")
        assert not wakes
        page.eval("document.querySelector('.goal-next-actions [data-next-click*=recover]').click()")
        page.wait_for("document.body.innerText.includes('已檢查') || document.body.innerText.includes('檢查完')")
        assert wakes == [phase["id"]]
        assert bg.store.one("SELECT count(*) n FROM agent_executions WHERE task_id=? AND role='RD'", (task,))["n"] == 1
    finally:
        page.close()

    bg.store.execute(
        "INSERT INTO pending_dispatch(project_id,task_id,source_execution_id,role,context_version,adapter,"
        "fake_scenario,committed_json,created) VALUES('demo',?,?,'RD',1,'fake','success','{}',?)",
        (task, row["id"], now()))
    bg.store.execute("INSERT INTO task_controls(project_id,task_id,host_test_running) VALUES('demo',?,1) "
                     "ON CONFLICT(project_id,task_id) DO UPDATE SET host_test_running=1", (task,))
    page = open_page(env, f"#/p/demo/tasks/{task}")
    try:
        page.wait_for("document.querySelector('[data-key=host-test-active]')")
        assert not page.eval("return !!document.querySelector('#task-resume-dispatch')")
        assert "交給下一步的動作被中斷" not in page.eval("return document.body.innerText")
        assert "測試通過後會自動啟動程式碼審查員" in page.eval("return document.body.innerText")
        assert bg.task_handoff("demo", task)["waiting_on"] == "HOST_TEST_RUNNING"
        with pytest.raises(BridgeError, match="Host tests are running"):
            bg.resume_pending_dispatch("demo", task)
    finally:
        bg.store.execute("DELETE FROM pending_dispatch WHERE task_id=?", (task,))
        bg.store.execute("UPDATE task_controls SET host_test_running=0 WHERE task_id=?", (task,))
        page.close()


@pytest.mark.usefixtures("isolated_model_settings")
def test_import_copilot_model_and_edit_reasoning_level(env):
    page = open_page(env, "#/settings/assistant")
    try:
        page.wait_for("document.querySelector('#import-models')")
        page.eval("document.querySelector('.assistant-stepbtn[data-jump=agent-step-model]').click();"
                  "document.querySelector('details[data-keep=import]').open=true;")
        page.eval("""const f = document.querySelector('#import-models').form;
            f.elements.models.value=JSON.stringify({vendor:'customendpoint',models:[
              {id:'mini',url:'http://example.invalid/v1/chat/completions',supportsReasoningEffort:['low','high']}],
              settings:{mini:{reasoningEffort:'low'}}});
            f.elements.settings.value='{"http.proxy":"http://proxy.invalid:80",}';
            f.requestSubmit();""")
        item = "[...document.querySelectorAll('#agent-step-model .assistant-item')].find(e=>e.querySelector('strong')?.textContent==='mini')"
        page.wait_for(item)
        page.eval(f"""{item}.querySelector('[data-op=edit]').click();""")
        assert page.eval("return document.querySelector('#ae-effort').value;") == "low"
        assert page.eval("return document.querySelector('#ae-url').value;") == "http://example.invalid/v1"
        assert page.eval("return !!document.querySelector('#ae-network').value;")
        page.eval("""const f=document.querySelector('#agent-edit form');
            f.elements.effort.value='high'; f.requestSubmit();""")
        page.wait_for("!document.querySelector('#agent-edit form')")
        assert next(m for m in env["bg"].builtin_models() if m["label"] == "mini")["default_effort"] == "high"
    finally:
        page.close()


def test_mcp_failed_install_preserves_selection_and_allows_retry(env):
    page = open_page(env, "#/skills")
    try:
        page.wait_for("document.querySelector('#mcp-install-by-name')")
        page.eval("""
          const original = window.fetch;
          window.attempts = 0;
          window.fetch = async (url, opts) => {
            if (url.endsWith('/mcp/probe-by-name'))
              return Response.json({name:'demo', tools:[{name:'read'}]});
            if (url.endsWith('/mcp/install-by-name')) {
              window.attempts++;
              throw new TypeError('offline');
            }
            return original(url, opts);
          };
          document.getElementById('mcp-install-by-name').click();
          const name = document.getElementById('mcp-name-input');
          name.value = 'demo';
          name.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', isComposing:true}));
        """)
        assert page.eval("return !document.getElementById('mcp-name-check').disabled;")
        page.eval("document.getElementById('mcp-name-check').click();")
        page.wait_for("document.getElementById('mcp-name-confirm')")
        assert page.eval("return document.activeElement.getAttribute('aria-labelledby') === document.querySelector('#modal-overlay h2').id;")
        page.eval("document.querySelector('#modal-overlay [data-tool]').click();")
        for attempt in (1, 2):
            page.eval("document.getElementById('mcp-name-confirm').click();")
            page.wait_for(f"window.attempts === {attempt} && !document.getElementById('mcp-name-confirm').disabled")
            assert page.eval("return document.querySelector('#modal-overlay [data-tool]').checked;")
    finally:
        page.close()


def test_save_goal_with_a_cap_and_no_planning_from_browser(env, monkeypatch):
    # The app shares a project with installation tests. Supply a known empty inventory.
    monkeypatch.setattr(env["app"].state.bridge, "effective_mcp_servers", lambda project: {})
    bg = env["bg"]
    page = open_page(env, "#/p/demo/tasks")
    try:
        page.wait_for("document.querySelector('#work-mode')")
        assert page.eval("return document.querySelector('#work-mode').value;") == "standard"
        page.eval("if (document.querySelector('#work-panel').hidden) document.querySelector('#work-new-toggle').click();"
                  "document.querySelector('#work-save').click();")
        assert page.eval("return document.activeElement.id === 'work-text' && !!document.querySelector('#work-text-error').textContent;")
        page.eval("document.querySelector('#work-goal-settings > summary').click();")
        page.wait_for("document.querySelector('#work-required > summary').getClientRects().length")
        page.eval("document.querySelector('#work-required > summary').click();")
        page.wait_for("document.querySelector('#work-tools-status').textContent.includes('MCP 伺服器。')")
        page.eval("const mcp = document.querySelector('#work-mcp'); mcp.disabled = false;"
                  "mcp.add(new Option('demo', 'demo', true, true));"
                  "document.querySelector('#work-text').value = 'Keep this draft';"
                  "document.querySelector('#work-mode').value = 'custom';"
                  "document.querySelector('#work-save').click();")
        assert page.eval("return document.activeElement.id === 'work-mode' && document.querySelector('#work-conflict').textContent.includes('自主')"
                         " && document.querySelector('#work-mcp').value === 'demo' && document.querySelector('#work-text').value === 'Keep this draft';")
        page.eval("document.querySelector('#work-mcp').value = '';"
                  "document.querySelector('#work-mode').value = 'auto';"
                  "document.querySelector('#work-limit').value = '4321';"
                  "document.querySelector('#work-text').value = 'Correct a typo in the welcome guide';"
                  "document.querySelector('#work-save').click();")
        page.wait_for("location.hash.startsWith('#/p/demo/tasks/GOAL-')")
        page.wait_for("document.querySelector('[data-key=goal-safety]')?.textContent.includes('4321')")
        page.wait_for("document.querySelector('[data-key=plan-usage]')?.textContent.includes('4321')")
        goal = bg.get_goal("demo", page.eval("return location.hash.split('/').pop();"))
        assert goal["run_policy"]["mode"] == "quick"
        assert goal["run_policy"]["token_limit"] == 4321
        assert goal["state"] == "DRAFT" and not goal["runs"]
    finally:
        page.close()


def test_goal_cost_panel_compares_locally_and_warns_about_similar_calls(env, monkeypatch):
    monkeypatch.setattr(env["bg"], "effective_mcp_servers", lambda project: {"sample-server": {}})
    goal = env["bg"].create_goal("demo", "Check the local comparison calculator", mode="standard",
                                 token_limit=1000, required={"mcp": "sample-server"})
    # Feed recorded figures to the shared usage panel without starting a provider.
    monkeypatch.setattr(env["app"].state.bridge, "goal_planning_usage", lambda *_: {
        "started": "2026-01-01T00:00:00Z", "finished": "2026-01-01T00:02:00Z",
        "lineage": {"used": 1500, "current": 900, "missing": 0, "restarts": 1, "continuations": 0},
        "reference": {"median": 400, "samples": 3, "role": "RD", "agent": "codex", "model": "sample"},
        "token_limit": {"used": 900, "left": 100, "max": 1000, "missing": 0},
        "index": {"indexed_at": "2026-01-01T00:00:00Z", "recheck_from_source": ["old.py"]},
    })
    page = open_page(env, "#/p/demo/tasks/" + goal["id"])
    try:
        page.wait_for("document.querySelector('[data-key=goal-index]')?.textContent.includes('old.py')")
        assert page.eval("return document.querySelector('[data-key=goal-required]').innerText.includes('MCP / sample-server')"
                         " && document.querySelector('.goal-usage').innerText.includes('尚無法確認是否使用');")
        page.wait_for("document.querySelector('.goal-usage [role=status]')?.textContent.includes('400')")
        assert page.eval("""const panel = document.querySelector('[data-key=compare-direct]');
            panel.open = true;
            const [tokens, seconds] = panel.querySelectorAll('input');
            tokens.value = '2000'; seconds.value = '100';
            seconds.dispatchEvent(new Event('input', {bubbles:true}));
            const output = panel.querySelector('output');
            const result = output.textContent;
            tokens.value = '0'; tokens.dispatchEvent(new Event('input', {bubbles:true}));
            return result.includes('-25.0%') && result.includes('+20.0%') && output.textContent === '';""")
    finally:
        page.close()


def test_new_goal_saves_the_repository_selected_in_the_console(env, tmp_path, _template_repository):
    bg = env["bg"]
    parent = tmp_path / "outer"
    parent.mkdir()
    child = shutil.copytree(_template_repository, parent / "child")
    bg.register_project(parent, "nested-picker")
    page = open_page(env, "#/p/nested-picker/tasks")
    try:
        page.wait_for("document.querySelector('#work-repository option[value=child]')")
        page.eval("document.querySelector('#work-repository').value = 'child';"
                  "document.querySelector('#work-text').value = 'Check the release';"
                  "document.querySelector('#work-save').click();")
        page.wait_for("location.hash.startsWith('#/p/nested-picker/tasks/GOAL-') && "
                      "document.querySelector('.title-row code')?.textContent === 'child'")
        gid = page.eval("return location.hash.split('/').pop()")
        assert bg.goal_root("nested-picker", gid) == child.resolve()
        assert not bg.get_goal("nested-picker", gid)["runs"]
    finally:
        page.close()


@pytest.mark.parametrize("phases, unlimited", [(1, False), (2, False), (2, True)])
def test_manual_evidence_only_needs_time_grant_for_more_development(env, tmp_path, monkeypatch, phases, unlimited):
    bg = env["bg"]
    bg.authorize_project_web("demo", "demo")
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command("demo", command)
    plan = plan_dict(command, phases=phases, budget={"max_wall_clock_minutes": 30})
    plan["phases"][0].update(title="Windows manual acceptance", acceptance=[
        {"id": "M1", "statement": "Check Windows", "verify": {"kind": "manual", "description": "Attach logs"}}])
    gid = bg.create_goal("demo", "Verify on Windows")["id"]
    bg.import_goal_plan("demo", gid, plan, 0)
    saved = bg.get_goal("demo", gid)["plan"]
    bg.approve_goal_web("demo", gid, 1, saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    run = bg.start_goal_run("demo", gid, adapter="fake", spawn=False)
    bg.store.execute("UPDATE goal_runs SET active_seconds=1900 WHERE id=?", (run["id"],))
    assert drive_goal(bg, run["id"])["reason"] == "MANUAL_CHECK"
    page = open_page(env, f"#/p/demo/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-next h2')?.textContent.includes('驗收結果')")
        page.eval("document.querySelector('.goal-next .btn.primary').click();")
        page.wait_for("document.getElementById('mf-1')")
        page.eval(f"document.getElementById('mf-0').value = 'ACCEPT {gid} P1';"
                  "document.getElementById('mf-1').value = 'Windows, passed. Log 123';"
                  "document.getElementById('modal-confirm').click();")
        page.wait_for("!document.getElementById('modal-overlay')")
        done = drive_goal(bg, run["id"])
        assert done["budget"]["dispatches"]["used"] == 0
        if phases == 2:
            assert done["reason"] == "TIME_BUDGET"
            page.wait_for("document.getElementById('goal-extend-time')")
            if unlimited:
                page.eval("document.getElementById('goal-unlimit-time').click()")
                page.wait_for("!document.getElementById('goal-unlimit-time')")
                assert bg.get_goal_run("demo", run["id"])["budget"]["minutes"]["unlimited"]
            else:
                page.eval("document.getElementById('goal-extend-time').click();"
                          f"document.getElementById('mf-0').value = 'EXTEND {gid} 30';"
                          "document.getElementById('modal-confirm').click();")
                page.wait_for("!document.getElementById('modal-overlay')")
                # The dialog can close before the resumed run has been rendered.
                page.wait_for("document.querySelector('.goal-next') && !document.getElementById('goal-extend-time')")
            done = drive_goal(bg, run["id"])
        assert done["status"] == "PASSED", done["detail"]
    finally:
        page.close()


def test_security_selection_scores_remaining_deductions_even_below_zero(env, tmp_path, monkeypatch):
    from test_goal_security import reviewer_says

    bg = env["bg"]
    bg.authorize_project_web("demo", "demo")
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command("demo", command)
    gid = bg.create_goal("demo", "Score combined fixes")["id"]
    bg.import_goal_plan("demo", gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal("demo", gid)["plan"]
    bg.approve_goal_web("demo", gid, 1, saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    levels = ["high"] * 2 + ["medium"] * 4 + ["low"] * 5
    reviewer_says(monkeypatch, [f"[{level}] Issue {i} | file: app.py:{i}" for i, level in enumerate(levels)])
    run = bg.start_goal_run("demo", gid, adapter="fake", security_review=True, spawn=False)
    assert drive_goal(bg, run["id"])["security"]["score"] == 0
    page = open_page(env, f"#/p/demo/tasks/{gid}")
    try:
        page.wait_for("document.querySelectorAll('[data-sec-pick]').length === 11")
        assert page.eval("return document.querySelectorAll('.goal-sec-gain')[10].textContent") == "扣 3 分"
        for index, score in [(10, 0), (9, 1), (0, 26), (9, 23)]:
            page.eval(f"document.querySelectorAll('[data-sec-pick]')[{index}].click();")
            page.wait_for(f"document.querySelector('[data-sec-fix]').textContent.includes(' {score}/100')")
        page.eval("document.querySelector('[data-sec-except]').click()")
        page.wait_for("document.getElementById('mf-0')")
        page.eval("document.getElementById('mf-0').value='rule'; document.getElementById('modal-confirm').click()")
        page.wait_for("document.querySelector('[data-sec-remove]')")
        assert bg.get_goal_run("demo", run["id"])["security"]["score"] == 20
        page.eval("document.querySelector('[data-sec-remove]').click()")
        page.wait_for("!document.querySelector('[data-sec-remove]')")
        assert bg.get_goal_run("demo", run["id"])["security"]["score"] == 0
    finally:
        page.close()


def test_final_host_test_shows_live_output_then_failures_without_a_replan_prompt(env, tmp_path, monkeypatch):
    from test_goal_security import reviewer_says

    bg = env["bg"]
    bg.authorize_project_web("demo", "demo")
    script = tmp_path / "tests.py"
    finish = tmp_path / "finish"
    script.write_text(
        "import pathlib, time\n"
        "flag = pathlib.Path(__file__).with_suffix('.ran')\n"
        "if not flag.exists():\n"
        "    flag.touch()\n"
        "    print('1 passed in 0.01s')\n"
        "    raise SystemExit(0)\n"
        "print('... [ 75%]', flush=True)\n"
        "print('test_slug.py::test_value ', end='', flush=True)\n"
        "deadline = time.monotonic() + 60\n"
        "while not flag.with_name('finish').exists() and time.monotonic() < deadline: time.sleep(.1)\n"
        "print('\\nFAILED test_slug.py::test_value')\n"
        "print('1 failed, 3 passed in 3.1s')\n"
        "raise SystemExit(1)\n", encoding="utf-8")
    command = [sys.executable, str(script)]
    bg.configure_test_command("demo", command)
    gid = bg.create_goal("demo", "Show final test output")["id"]
    bg.import_goal_plan("demo", gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal("demo", gid)["plan"]
    bg.approve_goal_web("demo", gid, 1, saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    monkeypatch.setattr("ccc_mcp.core.goal_verify.MAX_INTEGRATION_RUNS", 0)
    seen = reviewer_says(monkeypatch, ["[low] Example | file: app.py:1"])
    run = bg.start_goal_run("demo", gid, adapter="fake", security_review=True, spawn=False)
    page = open_page(env, f"#/p/demo/tasks/{gid}")
    worker = threading.Thread(target=drive_goal, args=(bg, run["id"]))
    worker.start()
    try:
        # Wait for the phase's first test run separately. The live progress
        # bar belongs to the second run, during final verification.
        phase_test = script.with_suffix(".ran")
        deadline = time.monotonic() + PATIENCE
        while not phase_test.exists() and worker.is_alive() and time.monotonic() < deadline:
            time.sleep(.1)
        assert phase_test.exists()
        page.wait_for("document.querySelector('.goal-next .test-live-bar')?.getAttribute('aria-valuenow') === '75'")
        page.wait_for("document.querySelector('.goal-next h2')?.textContent.includes('測試程式正在執行')")
        page.wait_for("document.querySelector('.goal-next time[data-since]')?.textContent.length")
        assert page.eval("return document.querySelector('.test-live').textContent.includes('test_slug.py::test_value')")
        assert page.eval("return document.querySelector('.test-live').textContent.includes('3 個通過、0 個失敗')")
        finish.touch()
        page.wait_for("document.querySelector('.goal-next h2')?.textContent.includes('全案測試未通過')")
        assert page.eval("return document.querySelector('.goal-next').textContent.includes('test_slug.py')")
        page.eval("document.querySelector('#goal-next-failed').click()")
        page.wait_for("document.getElementById('mf-0')")
        page.eval("document.getElementById('modal-confirm').click()")
        page.wait_for("document.querySelector('[data-key=final-failures]').open")
        assert len(seen) == 1
        assert len(bg._verification_rows(run["id"])) == 1
        from ccc_mcp.core.goal_exceptions import record
        from ccc_mcp.infra.errors import BridgeError

        result = bg.get_goal_run("demo", run["id"])
        last = result["verifications"][-1]
        ids = [result["security"]["items"][0]["id"]]
        with pytest.raises(BridgeError, match="No exception was recorded"):
            record(bg, "demo", run["id"], last["id"], "app.py", ["test_bad.py::test_bad"], ids)
        record(bg, "demo", run["id"], last["id"], "app.py", ["test_slug.py::test_value"], ids, ["F"])
        page.wait_for("document.querySelector('.goal-next .btn.primary')?.textContent.includes('剩餘驗收')")
        page.eval("document.querySelector('.goal-next .btn.primary').click()")
        page.wait_for("document.getElementById('mf-0')")
        assert bg._verification_rows(run["id"])[-1]["status"] == "FAILED"
    finally:
        finish.touch()
        worker.join(30)
        page.close()


def test_storage_previews_all_selected_and_newest_then_clears_and_restores(env):
    bg = env["bg"]
    root = env["repos"] / "storage-test"
    root.mkdir()
    bg.register_project(root, "storage-test")
    for message in ("old one", "new one"):
        task = bg.create_task("storage-test", message)["id"]
        bg.cancel_task("storage-test", task)
    page = open_page(env, "#/p/storage-test/overview")
    page.wait_for("document.querySelectorAll('[data-record]').length === 2")
    page.eval("document.querySelector('#project-storage details').open = true;")
    page.eval("const r=document.querySelector('#cleanup-range');r.value='all';r.onchange()")
    assert page.eval("return document.querySelectorAll('[data-record]:checked').length") == 2
    page.eval("const r=document.querySelector('#cleanup-range');r.value='keep';r.onchange();"
              "const k=document.querySelector('#cleanup-keep');k.value='1';k.oninput()")
    assert page.eval("return document.querySelector('[data-record]:checked').getAttribute('aria-label')") == "TASK-0001"
    page.eval("document.querySelector('#cleanup-review').click()")
    page.wait_for("document.querySelector('#modal-confirm')")
    page.eval("document.querySelector('#modal-confirm').click()")
    page.wait_for("document.querySelector('#restore-copies') && !document.querySelector('#modal-confirm')")
    page.eval("document.querySelector('#restore-copies').click()")
    page.wait_for("!document.querySelector('#restore-copies') && document.querySelector('#cleanup-mode')")
    page.eval("const m=document.querySelector('#cleanup-mode');m.value='permanent';m.onchange();"
              "document.querySelector('[data-record]').click();document.querySelector('#cleanup-review').click()")
    page.wait_for("document.querySelector('#mf-0')")
    assert "TASK-0002" in page.eval("return document.querySelector('.modal .body').textContent")
    page.eval("document.querySelector('#modal-cancel').click()")
    assert len(bg.list_tasks("storage-test")) == 2


def test_smart_delivery_explains_order_and_keeps_review_for_visual_work(env):
    bg = env["bg"]
    plan = good_plan(2)
    plan["phases"][1].update(title="Design the dashboard", scope="Improve the dashboard layout")
    goal = bg.start_goal_work("demo", "Improve the dashboard layout and add tests", title="Dashboard", plan=plan)
    page = open_page(env, "#/p/demo/tasks/%s" % goal["id"])
    try:
        page.wait_for("document.querySelector('#goal-delivery:enabled')")
        page.eval("const e=document.querySelector('#goal-delivery'); e.value='smart'; "
                  "e.dispatchEvent(new Event('change')); return 1;")
        page.wait_for("document.querySelector('[data-smart-refresh]')")
        assert page.eval("return !document.querySelector('[data-smart-refresh]').closest('details').open")
        page.eval("document.querySelector('.smart-tools summary').click(); return 1;")
        page.wait_for("document.querySelector('[data-smart-refresh]').offsetWidth > 0")
        assert page.eval("return Array.from(document.querySelectorAll('.goal-phase-order'), e=>e.children.length)") == [1, 2]
        page.eval("document.querySelector('.phase-reason summary').click(); return 1;")
        page.wait_for("document.querySelector('.phase-reason[open] li')")
        for width in (1320, 390):
            page.send("Emulation.setDeviceMetricsOverride", width=width, height=844, mobile=False, deviceScaleFactor=1)
            page.eval("document.querySelector('.phase-reason').scrollIntoView({block:'center'});return 1;")
            assert page.eval("return document.documentElement.scrollWidth <= innerWidth")
    finally:
        page.close()


def test_interrupted_final_test_resumes_from_the_progress_card(env, monkeypatch):
    from ccc_mcp.infra.errors import AgentCancelled

    bg = env["bg"]
    bg.authorize_project_web("demo", "demo")
    command = [sys.executable, "-c", "print('1 passed')"]
    bg.configure_test_command("demo", command)
    gid = bg.create_goal("demo", "Resume final tests")["id"]
    bg.import_goal_plan("demo", gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal("demo", gid)["plan"]
    bg.approve_goal_web("demo", gid, 1, saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    calls = []

    def observe(argv, cwd, limit, runtime):
        calls.append(argv)
        if len(calls) == 2:
            raise AgentCancelled("interrupted")
        return "1 passed", ""

    monkeypatch.setattr("ccc_mcp.adapters.test_runner._observed_test", observe)
    run = bg.start_goal_run("demo", gid, adapter="fake", spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "HOST_TEST_INTERRUPTED"
    page = open_page(env, f"#/p/demo/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-next h2')?.textContent.includes('全案測試中斷')")
        assert page.eval("return document.querySelector('.goal-next').textContent.includes('必要時才重跑全案測試')")
        page.eval("document.querySelector('.goal-next .btn.primary').click()")
        page.wait_for("document.getElementById('modal-confirm')")
        page.eval("document.getElementById('modal-confirm').click()")
        page.wait_for("!document.getElementById('modal-overlay') && "
                      "!document.querySelector('.goal-next h2')?.textContent.includes('全案測試中斷')")
        assert drive_goal(bg, run["id"])["status"] == "PASSED"
        assert len(calls) == 3
    finally:
        page.close()


def test_reused_final_suite_names_the_source_on_the_progress_card(env, monkeypatch):
    bg = env["bg"]
    bg.authorize_project_web("demo", "demo")
    command = [sys.executable, "-m", "pytest", "-q"]
    bg.configure_test_command("demo", command)
    gid = bg.create_goal("demo", "Check the previous suite")["id"]
    bg.import_goal_plan("demo", gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal("demo", gid)["plan"]
    bg.approve_goal_web("demo", gid, 1, saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    # drive_goal processes the queued roles in this test, without a competing process.
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    calls = []

    def observe(argv, cwd, limit, runtime):
        calls.append(argv)
        return "3 passed", ""

    monkeypatch.setattr("ccc_mcp.adapters.test_runner._observed_test", observe)
    run = bg.start_goal_run("demo", gid, adapter="fake", spawn=False)
    assert drive_goal(bg, run["id"])["status"] == "PASSED"
    assert len(calls) == 1
    page = open_page(env, f"#/p/demo/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-next')?.textContent.includes('沒有重跑全案測試')")
        assert page.eval(f"return document.querySelector('.goal-next').textContent.includes('{gid}-P1')")
    finally:
        page.close()


def test_unseen_ui_is_identified_before_manual_acceptance(env, tmp_path, monkeypatch):
    bg = env["bg"]
    bg.authorize_project_web("demo", "demo")
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command("demo", command)
    gid = bg.create_goal("demo", "Redesign the dashboard")["id"]
    bg.import_goal_plan("demo", gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal("demo", gid)["plan"]
    bg.approve_goal_web("demo", gid, 1, saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    # drive_goal processes the queued roles in this test, without a competing process.
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    run = bg.start_goal_run("demo", gid, adapter="fake", spawn=False)
    assert drive_goal(bg, run["id"])["reason"] == "VERIFICATION_NEEDS_PERSON"
    page = open_page(env, f"#/p/demo/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-next h2')?.textContent.includes('尚未檢查完畢')")
        assert page.eval("return document.querySelector('.goal-next').textContent.includes('預覽檢查紀錄')")
        page.eval("document.querySelector('.goal-next .btn.primary').click()")
        page.wait_for("document.getElementById('modal-confirm')")
        assert bg.get_goal_run("demo", run["id"])["status"] == "WAITING_USER"
    finally:
        page.close()


def test_unified_intake_suggests_without_dispatch_and_respects_manual_choice(env, monkeypatch, tmp_path):
    from test_chat import install_chat_cli

    install_chat_cli(tmp_path, monkeypatch)
    bg = env["bg"]
    bg.authorize_project_web("demo", "demo")
    before = len(bg.list_goals("demo")), len(bg.list_tasks("demo")), len(bg.list_chats("demo"))
    page = open_page(env, "#/p/demo/tasks")
    try:
        page.wait_for("document.getElementById('work-route')")
        page.eval("if (document.querySelector('#work-panel').hidden) document.querySelector('#work-new-toggle').click();")
        assert page.eval("return document.getElementById('work-route').value") == "auto"

        def choose(text, mode="auto"):
            return page.eval(f"""
                const input = document.querySelector('#work-text');
                input.value = {json.dumps(text)};
                input.dispatchEvent(new Event('input'));
                const select = document.querySelector('#work-route');
                select.value = {json.dumps(mode)};
                select.dispatchEvent(new Event('change'));
                return [document.querySelector('#work-suggestion').textContent,
                        document.querySelector('#work-reason').textContent, input.value];
            """)

        for text, label in [
            ("如何安排資料庫遷移？只討論，不要動手", "專案對話"),
            ("下一步要寫網頁文案，先停在這裡，現在先不要寫。", "專案對話"),
            ("報表標題用灰色好嗎？一句話回答。", "專案對話"),
            ("Explain how to split this into phases", "專案對話"),
            ("這個程式為什麼變慢了？先幫我分析原因。", "專案對話"),
            ("這個程式為什麼變慢了？分析後直接修好。", "單次任務"),
            ("匯入模組的日期格式要保留 YYYY-MM-DD。先別改檔。", "專案對話"),
            ("幫我解決這段 log\nPayment: authentication failed", "專案對話"),
            ("幫我修好這個錯誤\n[ERROR] production payments failed", "單次任務"),
            ("RuntimeError: production deployment failed\n幫我分析原因", "專案對話"),
            ("幫我分階段修復身分驗證\nTypeError: invalid value", "分階段任務（GOAL）"),
            ("幫我製作一份週報簡報", "單次任務"),
            ("幫我改成深色，不要修改其他檔案", "單次任務"),
            ("修正錯字，不需要分階段", "單次任務"),
            ("分析報表並匯出試算表", "單次任務"),
            ("完成前端與後端整合", "分階段任務（GOAL）"),
            ("Can you fix the search button?", "單次任務"),
            ("先建立資料模型，通過後再新增通知服務", "分階段任務（GOAL）"),
            ("跨模組重構並分階段驗收", "分階段任務（GOAL）"),
            ("Migrate production data", "分階段任務（GOAL）"),
        ]:
            suggestion, reason, original = choose(text)
            assert label in suggestion and original == text and reason, (suggestion, reason)
        assert "為什麼" in choose("搜尋為什麼變慢了？先幫我分析原因。")[1]
        assert "跨模組" in choose("跨模組整合")[1]
        assert "GOAL" in choose("為什麼慢？", "goal")[0]
        assert "單次任務" in choose("為什麼慢？", "task")[0]
        assert page.eval("return document.getElementById('work-local-tools').checked")
        page.eval("document.getElementById('work-security').click()")
        suggestion, reason, _ = choose("修正錯字")
        assert "GOAL" in suggestion and "資安審查" in reason
        page.eval("document.getElementById('work-security').click()")
        assert "單次任務" in choose("修正錯字")[0]
        assert before == (len(bg.list_goals("demo")), len(bg.list_tasks("demo")), len(bg.list_chats("demo")))
        choose("幫我做一份週末市集招商簡報，讓店家一眼看懂費用和報名流程。")
        if folder := os.environ.get("INTAKE_SHOTS"):
            for width, height in [(1440, 900), (390, 844)]:
                page.send("Emulation.setDeviceMetricsOverride", width=width, height=height,
                          deviceScaleFactor=1, mobile=width < 500)
                page.eval("window.scrollTo(0,0);")
                Path(folder, f"{width}.png").write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
        assert "專案對話" in choose("Explain why this page is slow")[0]
        page.eval("document.getElementById('work-start').click();document.getElementById('work-start').click()")
        page.wait_for("location.hash.startsWith('#/p/demo/chat/CHAT-') && document.querySelector('.chat-answer')", 25)
        assert page.eval("return document.querySelector('.chat-bubble').textContent") == "Explain why this page is slow"
        assert len(bg.list_chats("demo")) == before[2] + 1
        assert page.eval("return !Object.keys(localStorage).some(k => k.startsWith('ccc-work-draft:') && k.includes('demo'))")
        assert (len(bg.list_goals("demo")), len(bg.list_tasks("demo"))) == before[:2]
    finally:
        page.close()


def test_unified_intake_starts_one_task_not_a_goal(env, monkeypatch):
    _signed_in_tools(monkeypatch)
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: True))
    bg = env["bg"]
    bg.authorize_project_web("demo", "demo")
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    before = len(bg.list_tasks("demo")), len(bg.list_goals("demo"))
    page = open_page(env, "#/p/demo/tasks")
    try:
        page.wait_for("document.getElementById('work-route')")
        page.eval("""
            if (document.querySelector('#work-panel').hidden) document.querySelector('#work-new-toggle').click();
            const input = document.getElementById('work-text');
            input.value = 'Create a report about the library';
            input.dispatchEvent(new Event('input'));
            document.getElementById('work-start').click();
            document.getElementById('work-start').click();
        """)
        page.wait_for("location.hash.startsWith('#/p/demo/tasks/TASK-')")
        task = page.eval("return location.hash.split('/').pop()")
        assert bg.task("demo", task)["requirement"] == "Create a report about the library"
        assert page.eval("return !Object.keys(localStorage).some(k => k.startsWith('ccc-work-draft:') && k.includes('demo'))")
        assert (len(bg.list_tasks("demo")), len(bg.list_goals("demo"))) == (before[0] + 1, before[1])
    finally:
        page.close()


def test_browser_draft_survives_navigation_and_failure_without_creating_work(env, tmp_path, _template_repository):
    bg = env["bg"]
    for name in ("draft-first", "draft-second"):
        bg.register_project(shutil.copytree(_template_repository, tmp_path / name), name)
    page = open_page(env, "#/p/draft-first/tasks")
    try:
        page.wait_for("document.querySelector('#work-text')")
        page.eval("""
            const input = document.querySelector('#work-text');
            input.value = '修正首頁錯字';
            input.dispatchEvent(new Event('input'));
            const route = document.getElementById('work-route');
            route.value = 'task';
            route.dispatchEvent(new Event('change'));
            document.getElementById('work-local-tools').click();
        """)
        assert page.eval("return document.getElementById('work-draft-status').innerText.includes('自動保存')")
        assert page.eval("return document.getElementById('work-local-note').hidden")
        page.eval("location.hash = '#/p/draft-second/tasks';")
        page.wait_for("document.getElementById('project-picker')?.value === 'draft-second'")
        assert page.eval("return document.getElementById('work-text').value === '' && !document.getElementById('work-local-note').hidden")
        page.eval("location.hash = '#/p/draft-first/tasks';")
        page.wait_for("document.getElementById('work-text')?.value === '修正首頁錯字'")
        assert page.eval("return document.getElementById('work-route').value === 'task' && !document.getElementById('work-local-tools').checked")
        page.eval("document.getElementById('work-start').click();")
        page.wait_for("document.getElementById('work-error')?.textContent")
        page.eval("location.hash = '#/p/draft-second/tasks';")
        page.wait_for("document.getElementById('project-picker')?.value === 'draft-second'")
        page.eval("location.hash = '#/p/draft-first/tasks';")
        page.wait_for("document.getElementById('work-text')?.value === '修正首頁錯字'")
        assert not bg.list_tasks("draft-first") and not bg.list_goals("draft-first") and not bg.list_chats("draft-first")
        page.eval("""
            const input = document.querySelector('#work-text');
            input.value = '';
            input.dispatchEvent(new Event('input'));
        """)
        assert page.eval("return !Object.keys(localStorage).some(k => k.startsWith('ccc-work-draft:') && k.includes('draft-first'))")
    finally:
        page.close()


def test_chat_keeps_the_selected_mode_in_that_chat_only(env, tmp_path, monkeypatch, _template_repository):
    project = "chat-mode"
    bg = env["bg"]
    bg.register_project(shutil.copytree(_template_repository, tmp_path / project), project)
    bg.authorize_project_web(project, project)
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: provider == "codex"))
    _signed_in_tools(monkeypatch)
    monkeypatch.setattr(CCCMCP, "spawn_chat_worker", lambda *args: None)
    page = open_page(env, f"#/p/{project}/chat")
    mode = "document.querySelector('#chat-route')?.value"

    def choose(value):
        page.eval(f"const s=document.querySelector('#chat-route'); s.value={value!r};"
                  "s.dispatchEvent(new Event('change'))")

    def type_text(text):
        page.eval(f"const s=document.querySelector('#chat-text'); s.value={text!r};"
                  "s.dispatchEvent(new Event('input'))")

    try:
        page.wait_for(f"{mode} === 'chat'")
        for message in ["修正匯出按鈕", "接著整合前後端，分階段驗收"]:
            type_text(message)
            assert page.eval(f"return {mode}") == "chat"
            page.eval("document.querySelector('#chat-send').click()")
            page.wait_for("document.querySelector('#chat-stop')")
            chat = bg.list_chats(project)[0]["id"]
            saved = bg.get_chat(project, chat)
            assert saved["events"][-1]["text"] == message
            bg._finish_chat_turn(project, chat, saved["turns"][-1]["id"], "DONE")
            page.wait_for("document.querySelector('#chat-send:not(:disabled)')")
            assert page.eval(f"return {mode}") == "chat"
            page.reload()
            page.wait_for(f"{mode} === 'chat'")
        assert not bg.list_tasks(project) and not bg.list_goals(project)
        page.eval("document.querySelector('.chat-top a').click()")
        page.wait_for(f"!document.querySelector('#chat-title') && {mode} === 'chat'")
        page.eval("document.querySelector('.chat-row a').click()")
        page.wait_for(f"document.querySelector('#chat-title') && {mode} === 'chat'")
        choose("goal")
        type_text("/skill")
        assert page.eval(f"return {mode}") == "chat"
        type_text("")
        assert page.eval(f"return {mode}") == "goal"
        page.reload()
        page.wait_for(f"{mode} === 'goal'")
        choose("auto")
        page.reload()
        page.wait_for(f"{mode} === 'auto'")
        queued = []
        monkeypatch.setattr(env["app"].state.bridge, "planning_adapter_default", "fake")
        monkeypatch.setattr(CCCMCP, "spawn_planning_worker", lambda self, key: queued.append(key))
        type_text("用分階段任務（GOAL） 整合前後端，分階段逐項驗收")
        page.wait_for("document.querySelector('#chat-advice').innerText.includes('分階段任務（GOAL）')")
        page.eval("document.querySelector('#chat-send').click()")
        page.wait_for("document.querySelector('.chat-work strong')?.innerText.endsWith('· 規劃')")
        assert len(queued) == 1 and not bg.list_tasks(project)
        goal, = bg.list_goals(project)
        saved = bg.get_goal(project, goal["id"])
        assert saved["state"] == "PLANNING" and "修正匯出按鈕" in saved["requirement"]
        bg.execute_planning_run(queued[0])
        page.wait_for("document.querySelector('.chat-work strong')?.innerText.includes('等你核准')", 20)
        assert page.eval(f"return {mode}") == "auto"
    finally:
        page.close()


def test_chat_resumes_an_interrupted_handoff_without_repeating_analysis(env, tmp_path, monkeypatch, _template_repository):
    from test_task_handoff import report

    project = "chat-handoff"
    bg = env["bg"]
    bg.register_project(shutil.copytree(_template_repository, tmp_path / project), project)
    bg.authorize_project_web(project, project)
    bg.configure_workflow(project, "full")
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: True))
    _signed_in_tools(monkeypatch)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    chat = bg.create_chat(project, "codex")["id"]
    page = open_page(env, f"#/p/{project}/chat/{chat}")
    try:
        page.wait_for("document.querySelector('#chat-text')")
        page.eval("const m=document.querySelector('#chat-route');m.value='auto';m.onchange()")
        page.eval("const s=document.querySelector('#chat-text');s.value='新增下載按鈕';"
                  "s.dispatchEvent(new Event('input'));document.querySelector('#chat-send').click()")
        page.wait_for("document.querySelector('.chat-work')")
        task = bg.list_tasks(project)[0]["id"]
        args = (project, task)
        first = bg.store.one("SELECT id FROM agent_executions WHERE project_id=? AND task_id=?", args)["id"]
        bg.finish_execution(first, report=report(document="Add a download link"))
        # Make a browser read land between saving the result and recording the next dispatch.
        page.wait_for("document.querySelector('.chat-work')?.innerText.includes('已保留分析結果')", 20)
        with patch.object(bg, "_flow_dispatch", side_effect=BridgeError("Interrupted")):
            with pytest.raises(BridgeError, match="Interrupted"):
                bg.auto_advance_low_risk(first)
        page.wait_for("document.querySelector('[data-chat-resume]:not(:disabled)')", 20)
        assert "下一步尚未啟動" in page.eval("return document.querySelector('.chat-work').innerText")
        if shot := os.environ.get("CHAT_HANDOFF_SHOT"):
            Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
        page.eval("document.querySelector('[data-chat-resume]').click()")
        page.wait_for("document.querySelector('#modal-confirm')")
        page.eval("document.querySelector('#modal-confirm').click()")
        page.wait_for("document.querySelector('.chat-work') && !document.querySelector('[data-chat-resume]')")
        rows = bg.store.all("SELECT role,status FROM agent_executions WHERE project_id=? AND task_id=? "
                            "ORDER BY created", args)
        assert [(r["role"], r["status"]) for r in rows] == [("SA", "SUCCEEDED"), ("SD", "QUEUED")]
        assert not bg._pending_dispatch_row(*args)
    finally:
        page.close()


def test_chat_suggests_from_context_and_tracks_work_in_place(env, tmp_path, monkeypatch, _template_repository):
    from test_chat import install_chat_cli

    install_chat_cli(tmp_path, monkeypatch)
    bg = env["bg"]
    project = "chat-intake"
    bg.register_project(shutil.copytree(_template_repository, tmp_path / project), project)
    bg.authorize_project_web(project, project)
    bg.save_workflow(project, ["RD"], name="One", select=True)
    monkeypatch.setattr(CCCMCP, "_flow_start", lambda *args: None)
    page = open_page(env, f"#/p/{project}/chat")
    try:
        page.wait_for("document.getElementById('chat-route')")
        assert page.eval("return document.getElementById('chat-route').value") == "chat"
        page.eval("const m=document.getElementById('chat-route'); m.value='auto'; m.onchange()")

        def type_request(text):
            return page.eval(f"""
                const input = document.getElementById('chat-text');
                input.value = {json.dumps(text)};
                input.dispatchEvent(new Event('input'));
                return document.getElementById('chat-advice').textContent;
            """)

        assert "專案對話" in type_request("如何整合前後端並保留舊資料？")
        page.eval("document.getElementById('chat-send').click()")
        # The answer can render while chat-options still reports the previous turn as busy.
        page.wait_for("document.querySelector('.chat-answer') && document.querySelector('#chat-send:not(:disabled)')", 25)
        advice = type_request("那就照你說的改好")
        assert "分階段任務（GOAL）" in advice and "Token" in advice
        page.eval("const mode = document.getElementById('chat-route'); mode.value = 'task'; mode.onchange()")
        assert "單次任務" in type_request("照上面的決定先修正匯出按鈕")
        assert page.eval("return !document.querySelector('#chat-use-roles').checked")
        page.eval("document.querySelector('#chat-use-roles').click()")
        page.wait_for("document.querySelector('#chat-role-summary').textContent.includes('ChatGPT')")
        page.eval("document.querySelector('#chat-use-roles').click()")
        assert not bg.list_tasks(project) and not bg.list_goals(project)
        page.eval("document.getElementById('chat-send').click();document.getElementById('chat-send').click()")
        page.wait_for("document.querySelector('.chat-work')", 15)
        assert len(bg.list_tasks(project)) == 1
        assert "保留舊資料" in bg.task(project, bg.list_tasks(project)[0]["id"])["requirement"]
        assert page.eval("return location.hash.includes('/chat/') && document.getElementById('chat-route').value === 'task'")
        with monkeypatch.context() as pending:
            pending.setattr(env["app"].state.bridge, "pending_flow_decision",
                                lambda *_: {"findings": [{"text": "確認匯出的欄位"}]})
            page.wait_for("document.querySelector('.chat-todo')?.textContent.includes('確認匯出的欄位')", 20)
        page.eval("document.querySelector('.chat-work a').click()")
        page.wait_for("document.querySelector('#task-change-tool')")
        page.eval("document.querySelector('#task-change-tool').click()")
        page.wait_for("document.querySelector('#mf-1 option')")
        assert page.eval("return !document.querySelector('#mf-1 option[value=chatgpt]')")
    finally:
        page.close()


def test_chat_continue_uses_the_waiting_task_and_never_replays_a_closed_task(env, monkeypatch, tmp_path,
                                                                           _template_repository):
    # Reproduce pre-upgrade rows created without a local team binding.
    original = CCCMCP.start_project_request
    monkeypatch.setattr(CCCMCP, "start_project_request",
                        lambda self, *a, **kw: original(self, *a, **{**kw, "chat_team": None}))
    project = "chat-resume"
    bg = env["bg"]
    bg.register_project(shutil.copytree(_template_repository, tmp_path / project), project)
    bg.authorize_project_web(project, project)
    bg.configure_workflow(project, "standard")
    bg.configure_role(project, "SA", "chatgpt")
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: True))
    _signed_in_tools(monkeypatch)
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *args: None)
    chat = bg.create_chat(project, "codex")["id"]
    page = open_page(env, f"#/p/{project}/chat/{chat}")

    def type_request(text):
        page.eval(f"const s=document.querySelector('#chat-text');s.value={json.dumps(text)};"
                  "s.dispatchEvent(new Event('input'));")

    try:
        page.wait_for("document.querySelector('#chat-route')")
        page.eval("const s=document.querySelector('#chat-route');s.value='task';s.onchange()")
        type_request("新增匯出按鈕")
        page.eval("document.querySelector('#chat-send').click()")
        page.wait_for("document.querySelector('.chat-work')?.innerText.includes('等待 ChatGPT 接手')")
        task = bg.list_tasks(project)[0]["id"]
        type_request("繼續")
        page.wait_for("document.querySelector('#chat-send').textContent.includes('接續任務')")
        page.eval("document.querySelector('#chat-send').click()")
        page.wait_for("document.querySelector('.chat-work')?.innerText.includes('Codex')")
        assert len(bg.list_tasks(project)) == 1
        assert not bg.store.one("SELECT 1 FROM chat_turns WHERE project_id=? AND status='RUNNING'", (project,))
        page.eval("document.querySelector('.chat-top a').click()")
        page.wait_for(f"document.querySelector('.chat-blocker a[href$=\"/{task}\"]') && "
                      f"document.querySelector('.chat-row a[href$=\"/{chat}\"] .chat-running')")
        page.eval("document.querySelector('.chat-blocker a').click()")
        page.wait_for("document.querySelector('.task-identifiers')")
        page.eval("document.querySelector('[data-nav=chat]').click()")
        page.wait_for("document.querySelector('#chat-route') && !document.querySelector('#chat-title')")
        page.eval(f"document.querySelector('.chat-row a[href$=\"/{chat}\"]').click()")
        page.wait_for("document.querySelector('.chat-work')")
        bg.store.execute("UPDATE agent_executions SET status='CANCELLED' WHERE project_id=?", (project,))
        bg.close_task_by_user(project, task, "已採用對話成果，保留實機驗證")
        page.wait_for("document.querySelector('.chat-work')?.innerText.includes('保留實機驗證')")
        type_request("continue")
        page.wait_for("document.querySelector('#chat-send').textContent.includes('查看進度')")
        page.eval("document.querySelector('#chat-send').click()")
        page.wait_for("document.querySelector('.task-identifiers .pill')?.textContent.includes('已由你結案')")
        assert len(bg.get_task_status(project, task)["executions"]) == 2
    finally:
        page.close()


def test_chat_sidebar_tracks_the_running_turn_after_switching_chats(env, monkeypatch, tmp_path, _template_repository):
    project = "chat-indicator"
    bg = env["bg"]
    bg.register_project(shutil.copytree(_template_repository, tmp_path / project), project)
    bg.authorize_project_web(project, project)
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: True))
    _signed_in_tools(monkeypatch)
    monkeypatch.setattr(CCCMCP, "spawn_chat_worker", lambda *args: None)
    other = bg.create_chat(project, "claude")["id"]
    current = bg.create_chat(project, "codex")["id"]
    page = open_page(env, f"#/p/{project}/chat/{current}")
    try:
        page.wait_for("document.querySelector('#chat-text')")
        page.eval("const s=document.querySelector('#chat-text');s.value='說明這份文件';"
                  "s.dispatchEvent(new Event('input'));document.querySelector('#chat-send').click()")
        page.wait_for("document.querySelector('.chat-row .is-current .chat-running')")
        page.eval(f"document.querySelector('.chat-row a[href$=\"/{other}\"]').click()")
        page.wait_for(f"document.querySelector('.is-current[href$=\"/{other}\"]')")
        assert page.eval("return document.querySelectorAll('.chat-running').length === 1"
                         " && !document.querySelector('.is-current .chat-running')")
        assert page.eval(f"return !!document.querySelector('.chat-blocker a[href$=\"/{current}\"]')")
        page.wait_for("document.querySelector('#chat-send:enabled')?.textContent === '只提問'")
        page.eval("const s=document.querySelector('#chat-text');s.value='這個專案的入口在哪？';"
                  "s.dispatchEvent(new Event('input'))")
        if folder := os.environ.get("CCC_CHAT_PAUSE_EVIDENCE"):
            Path(folder, "parallel.png").write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
        page.eval("document.querySelector('#chat-send').click()")
        page.wait_for("document.querySelectorAll('.chat-running').length === 2")
        reader = bg.get_chat(project, other)["turns"][-1]
        assert not reader["network_access"]
        assert bg.store.one("SELECT discussion FROM chat_turns WHERE id=?", (reader["id"],))["discussion"] == "parallel"
        bg._finish_chat_turn(project, other, reader["id"], "DONE")
        turn = bg.get_chat(project, current)["turns"][-1]
        assert turn["network_access"] == "enabled"
        bg._finish_chat_turn(project, current, turn["id"], "DONE")
        page.wait_for("!document.querySelector('.chat-running') && !document.querySelector('#chat-send').disabled")
    finally:
        page.close()


def test_chat_docker_continuation_takes_one_click_and_preserves_draft(env, monkeypatch, tmp_path, _template_repository):
    project = "chat-docker"
    bg = env["bg"]
    bg.register_project(shutil.copytree(_template_repository, tmp_path / project), project)
    bg.authorize_project_web(project, project)
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: True))
    _signed_in_tools(monkeypatch)
    monkeypatch.setattr(CCCMCP, "spawn_chat_worker", lambda *args: None)
    chat = bg.create_chat(project, "codex")["id"]
    turn = bg.send_chat_message(project, chat, "Check Docker", spawn=False, network=False)["turns"][-1]["id"]
    bg._add_chat_event(project, chat, turn, "command",
                       "$ /bin/zsh -lc 'docker version 2>&1 | head; curl https://example.org; ls'")
    bg._add_chat_event(project, chat, turn, "output",
                       "dial unix /var/run/docker.sock: connect: operation not permitted\n"
                       "curl: (6) Could not resolve host: example.org\nold.tar\n(exit 0)")
    bg._add_chat_event(project, chat, turn, "command", "$ ls")
    bg._add_chat_event(project, chat, turn, "output", "old.tar\n(exit 0)")
    bg._finish_chat_turn(project, chat, turn, "DONE")
    assert bg.get_chat(project, chat)["network_block"] == "docker"
    page = open_page(env, f"#/p/{project}/chat/{chat}")
    try:
        page.wait_for("document.querySelector('#chat-recover')")
        assert page.eval("return !document.querySelector('#chat-network') && "
                         "document.querySelector('.chat-access').textContent.includes('Docker')")
        page.eval("const s=document.querySelector('#chat-text');s.value='draft';"
                  "s.dispatchEvent(new Event('input'));document.querySelector('#chat-recover').click()")
        page.wait_for("document.querySelector('.chat-running') && !document.querySelector('#chat-recover')")
        assert page.eval("return document.querySelector('#chat-text').value") == "draft"
        turns = bg.get_chat(project, chat)["turns"]
        assert len(turns) == 2 and turns[-1]["network_access"] == "continue"
        bg._finish_chat_turn(project, chat, turns[-1]["id"], "DONE")
    finally:
        page.close()


def test_edit_chat_removes_later_turns_and_keeps_the_unsent_draft(env, monkeypatch, tmp_path, _template_repository):
    project = "edit-chat"
    bg = env["bg"]
    bg.register_project(shutil.copytree(_template_repository, tmp_path / project), project)
    bg.authorize_project_web(project, project)
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: True))
    _signed_in_tools(monkeypatch)
    monkeypatch.setattr(CCCMCP, "spawn_chat_worker", lambda *args: None)
    chat = bg.create_chat(project, "codex")["id"]
    for msg in ["第一則", "第二則"]:
        turn = bg.send_chat_message(project, chat, msg, spawn=False)["turns"][-1]["id"]
        bg._add_chat_event(project, chat, turn, "text", "原本的回覆")
        bg._finish_chat_turn(project, chat, turn, "DONE")
    page = open_page(env, f"#/p/{project}/chat/{chat}")
    try:
        page.wait_for("document.querySelectorAll('[data-chat-edit]').length===2")
        page.eval("const s=document.querySelector('#chat-text');s.value='draft';"
                  "s.dispatchEvent(new Event('input'));document.querySelector('[data-chat-edit]').click()")
        page.wait_for("document.querySelector('#mf-0')?.value==='第一則'")
        assert page.eval("return !document.querySelector('#mf-1')")
        assert page.eval("return document.querySelector('#modal-description').innerText.includes('2 輪')")
        page.eval("document.querySelector('#modal-cancel').click()")
        assert len(bg.get_chat(project, chat)["turns"]) == 2
        page.eval("document.querySelector('[data-chat-edit]').click();document.querySelector('#mf-0').value='修改後';"
                  "document.querySelector('#modal-confirm').click()")
        page.wait_for("document.querySelector('.chat-running') && !document.querySelector('[data-chat-edit]')")
        assert page.eval("return document.querySelector('#chat-text').value") == "draft"
        assert page.eval("return document.querySelector('.chat-row .is-current').innerText.includes('修改後')")
        assert page.eval("return !/第一則|第二則|原本的回覆/.test(document.querySelector('#chat-log').innerText)")
        turns = bg.get_chat(project, chat)["turns"]
        assert len(turns) == 1 and turns[0]["network_access"] == "enabled"
        bg._finish_chat_turn(project, chat, turns[0]["id"], "DONE")
        page.wait_for("document.querySelector('[data-chat-edit]')")
    finally:
        page.close()


def test_rename_chat_from_history_and_focused_header(env, tmp_path, _template_repository):
    project = "chat-title"
    bg = env["bg"]
    bg.register_project(shutil.copytree(_template_repository, tmp_path / project), project)
    bg.authorize_project_web(project, project)
    chat = bg.create_chat(project, "codex")["id"]
    page = open_page(env, f"#/p/{project}/chat/{chat}")
    try:
        page.wait_for("document.querySelector('.chat-row [data-chat-rename]')")
        page.eval("document.querySelector('.chat-row [data-chat-rename]').click()")
        page.wait_for("document.querySelector('#mf-0')")
        page.eval("const s=document.querySelector('#mf-0');s.value='銷售報表';"
                  "s.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter'}))")
        page.wait_for("document.querySelector('#chat-title').textContent.includes('銷售報表')"
                      " && document.querySelector('.chat-row .is-current').textContent.includes('銷售報表')")
        page.eval("document.querySelector('#chat-focus').click();document.querySelector('#chat-title').click()")
        page.wait_for("document.querySelector('#mf-0')?.value==='銷售報表'")
        page.eval("document.querySelector('#mf-0').value='每週報表';document.querySelector('#modal-confirm').click()")
        page.wait_for("document.querySelector('#chat-title').textContent.includes('每週報表')")
        assert bg.get_chat(project, chat)["title"] == "每週報表"
        assert not bg.get_chat(project, chat)["turns"]
    finally:
        page.close()


def test_chat_links_download_a_real_file_and_reveal_it_without_running_it(env, monkeypatch, tmp_path, _template_repository):
    project = "chat-file"
    bg = env["bg"]
    root = shutil.copytree(_template_repository, tmp_path / project)
    bg.register_project(root, project)
    bg.authorize_project_web(project, project)
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: True))
    _signed_in_tools(monkeypatch)
    shown = []
    monkeypatch.setattr("ccc_mcp.interfaces.screenshots.reveal", shown.append)
    chat = bg.create_chat(project, "codex")["id"]
    turn = bg.send_chat_message(project, chat, "Make a report", spawn=False)["turns"][-1]["id"]
    target = root / "bundle" / "report.tar"
    target.parent.mkdir()
    target.write_bytes(b"verified" * 160000)
    guide = root / "model-listing" / "references" / "Guide-1.5.pdf"
    guide.parent.mkdir(parents=True)
    guide.write_bytes(b"guide")
    bg._add_chat_event(project, chat, turn, "text", (
        "- [Report](./bundle/report.tar)（1.2 MB）\n- [校驗檔](./bundle/report.tar.sha256)\n"
        "- `./bundle/report.tar`\n- ./bundle/report.tar\n"
        "**佐證 PDF**（`model-listing/references/`）\n- `Guide-1.5.pdf`\n"
        "- `example.azurecr.io`、`private.example.com`、`example.azurecr.io/images/image.tar`\n"
        "- https://example.org/doc?a=1&b=2。\n- [bad](javascript:alert(1))\n"
        "```sh\ncurl https://example.org -o ./bundle/report.tar\n```"))
    bg._finish_chat_turn(project, chat, turn, "DONE", files=["bundle/report.tar"])
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    page = open_page(env, f"#/p/{project}/chat/{chat}")
    try:
        page.send("Page.setDownloadBehavior", behavior="allow", downloadPath=str(downloads))
        page.wait_for("document.querySelector('.chat-download')")
        labels = page.eval("return [...document.querySelectorAll('.chat-answer .chat-download')].map(b=>b.textContent.trim())")
        assert labels == ["Report", "校驗檔", "./bundle/report.tar", "./bundle/report.tar", guide.name]
        assert page.eval("return [...document.querySelectorAll('.chat-answer a')].map(a=>a.href)") == [
            "https://example.org/doc?a=1&b=2"]
        page.eval("document.querySelector('.chat-reveal').click()")
        end = time.monotonic() + 15
        while not shown and time.monotonic() < end:
            time.sleep(.1)
        assert shown == [target]
        page.eval("document.querySelector('.chat-download').click()")
        saved = downloads / target.name
        end = time.monotonic() + 20
        while not saved.is_file() and time.monotonic() < end:
            time.sleep(.1)
        assert saved.read_bytes() == target.read_bytes()
        page.eval("document.querySelectorAll('.chat-answer .chat-reveal')[4].click()")
        page.eval("document.querySelectorAll('.chat-answer .chat-download')[4].click()")
        saved = downloads / guide.name
        end = time.monotonic() + 20
        while (len(shown) < 2 or not saved.is_file()) and time.monotonic() < end:
            time.sleep(.1)
        assert shown == [target, guide]
        assert saved.read_bytes() == guide.read_bytes()
        assert page.eval("return !!document.querySelector('.chat-changed .chat-download')")
    finally:
        page.close()


def test_chat_model_panel_links_an_existing_goal_without_moving_the_chat(env, tmp_path, _template_repository,
                                                                        monkeypatch):
    project = "chat-settings"
    bg = env["bg"]
    bg.register_project(shutil.copytree(_template_repository, tmp_path / project), project)
    bg.authorize_project_web(project, project)
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: True))
    _signed_in_tools(monkeypatch)
    chat = bg.create_chat(project, "codex")["id"]
    route = f"#/p/{project}/chat/{chat}"
    page = open_page(env, route)
    try:
        page.wait_for("document.querySelector('#chat-settings-toggle')")
        page.eval("document.querySelector('#chat-settings-toggle').click()")
        assert page.eval("return document.querySelector('#chat-options').matches(':modal') && "
                         "!document.querySelector('#chat-goal')")
    finally:
        page.close()

    goal = bg.create_goal(project, "Review the export")["id"]
    page = open_page(env, route)
    try:
        page.wait_for("document.querySelector('#chat-goal')")
        height = page.eval("return document.querySelector('#chat-log').clientHeight")
        page.eval("const draft=document.querySelector('#chat-text');draft.value='keep this';"
                  "draft.dispatchEvent(new Event('input'));document.querySelector('#chat-settings-toggle').click()")
        assert page.eval("return document.querySelector('#chat-log').clientHeight") == height
        assert page.eval("return [...document.querySelector('#chat-goal').options].map(o=>o.value)") == ["", goal]
        page.eval("const sel=document.querySelector('#chat-goal');sel.selectedIndex=1;"
                  "sel.dispatchEvent(new Event('change'))")
        page.wait_for("document.querySelector('#chat-options').matches(':modal') && "
                      "!document.querySelector('#chat-goal').disabled && document.querySelector('.chat-work')")
        assert bg.get_chat(project, chat)["goal_id"] == goal
        page.eval("document.querySelector('#chat-options-close').click()")
        assert page.eval("return document.querySelector('#chat-text').value") == "keep this"
    finally:
        page.close()

    page = open_page(env, route)
    try:
        page.wait_for("document.querySelector('#chat-goal')")
        page.eval("document.querySelector('#chat-settings-toggle').click()")
        assert page.eval("return document.querySelector('#chat-goal').value") == goal
        page.eval("const sel=document.querySelector('#chat-goal');sel.selectedIndex=0;"
                  "sel.dispatchEvent(new Event('change'))")
        page.wait_for("!document.querySelector('#chat-goal').disabled && !document.querySelector('.chat-work')")
        assert bg.get_chat(project, chat)["goal_id"] is None
    finally:
        page.close()


def test_new_chat_remembers_only_deliberate_model_choices_in_that_project(env, tmp_path, _template_repository,
                                                                          monkeypatch):
    bg = env["bg"]
    project, other = "chat-prefs", "chat-other"
    for key in (project, other):
        bg.register_project(shutil.copytree(_template_repository, tmp_path / key), key)
        bg.authorize_project_web(key, key)
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: provider in ("codex", "claude")))
    _signed_in_tools(monkeypatch)
    monkeypatch.setattr("ccc_mcp.interfaces.web.provider_models", lambda refresh=False: {
        "claude": {"efforts": ["low", "high"], "models": [{"id": "sonnet", "label": "Sonnet"}]},
        "codex": {"efforts": ["medium"], "models": []}})
    old = bg.create_chat(project, "codex")["id"]
    bg.create_goal(project, "Do not link this to new chats")
    route = f"#/p/{project}/chat"
    page = open_page(env, route)
    try:
        page.wait_for("document.querySelector('#chat-goal option:nth-child(2)')")
        page.eval("document.querySelector('#chat-settings-toggle').click();"
                  "const t=document.querySelector('#chat-tool');t.value='claude';t.dispatchEvent(new Event('change'))")
        page.wait_for("document.querySelector('#chat-model option[value=sonnet]')")
        page.eval("for(const [id,v] of [['chat-model','sonnet'],['chat-effort','high'],['chat-goal','GOAL-0001']]){"
                  "const s=document.getElementById(id);s.value=v;s.dispatchEvent(new Event('change'))}")
        page.eval("document.querySelector('#chat-options-close').click()")
    finally:
        page.close()
    for path, expected in [(route + "/" + old, ["codex", "", "", ""]),
                           (f"#/p/{other}/chat", ["codex", "", "", ""]),
                           (route, ["claude", "sonnet", "high", ""])]:
        page = open_page(env, path)
        try:
            page.wait_for("document.querySelector('#chat-tool')")
            if expected[0] == "claude":
                page.wait_for("document.querySelector('#chat-effort option[value=high]')")
            assert page.eval("return ['tool','model','effort','goal'].map(k=>document.getElementById('chat-'+k)?.value"
                             " || '')") == expected
        finally:
            page.close()


def test_smart_chat_creates_and_finishes_one_task_in_the_browser(env, tmp_path, monkeypatch, _template_repository):
    from phase_support import FIXED, cli_calls, make_slug_project
    from test_chat import install_chat_cli
    from test_workflow_engine import FULL

    project = "smart-task"
    bg = env["bg"]
    shutil.copytree(_template_repository, tmp_path / "repository")
    repo = make_slug_project(bg, tmp_path)
    bg.register_project(repo, project)
    bg.authorize_project_web(project, project)
    bg.configure_workflow(project, "full")
    bg.configure_workflow_selection(project, "auto")
    bg.configure_test_command(project, [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_app.py"])
    install_chat_cli(tmp_path, monkeypatch)
    page = open_page(env, f"#/p/{project}/chat")
    try:
        page.wait_for("document.querySelector('#chat-route')")
        page.eval("const s=document.querySelector('#chat-route'); s.value='chat'; s.onchange();"
                  "document.querySelector('#chat-text').focus()")
        page.key("How should slugify handle spaces?")
        page.eval("document.querySelector('#chat-send').click()")
        page.wait_for("document.querySelector('.chat-answer') && document.querySelector('#chat-send:not(:disabled)')")
        assert page.eval("return document.querySelector('#chat-route').value") == "chat"
        assert not bg.list_tasks(project)
        _, log = install_fake_cli(tmp_path, monkeypatch, initial=[{"file": "app.py", "content": FIXED}])
        page.eval("const s=document.querySelector('#chat-route'); s.value='auto'; s.onchange();"
                  "document.querySelector('#chat-text').focus()")
        page.key("Implement the slugify function in app.py and pass test_app.py")
        page.wait_for("document.querySelector('#chat-advice').innerText.includes('單次任務')")
        page.eval("document.querySelector('#chat-send').click()")
        page.wait_for("document.querySelector('.chat-work')")
        task = bg.list_tasks(project)[0]["id"]
        page.wait_for("document.querySelector('.chat-work strong')?.innerText.includes('已完成')", 180)
        assert len(bg.list_tasks(project)) == 1 and not bg.list_goals(project)
        assert "handle spaces" in bg.task(project, task)["requirement"]
        assert bg.task(project, task)["state"] == "COMPLETED"
        assert [call["role"] for call in cli_calls(log)] == FULL
        # COMPLETED is visible before the worker clears the last handoff.
        deadline = time.monotonic() + PATIENCE
        while bg._pending_dispatch_row(project, task) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert not bg._pending_dispatch_row(project, task)
        tests = bg._latest_test_result(project, task)
        assert tests["executed_by_host"] and tests["passed"]
        assert "主機測試通過" in page.eval("return document.querySelector('.chat-work').innerText")
        assert page.eval("return document.querySelector('#chat-route').value") == "auto"
        page.eval("document.querySelector('.chat-work a').click()")
        page.wait_for("document.body.innerText.includes('主機測試通過') && "
                      "document.body.innerText.includes('已完成')")
        assert "Prior discussion for reference only" not in page.eval("return document.querySelector('.conversation-feed').innerText")
        page.eval("document.querySelector('[data-nav=chat]').click()")
        page.wait_for("document.querySelector('.chat-work strong')?.innerText.includes('已完成')")
    finally:
        page.close()


def test_long_paste_is_a_text_card_and_keeps_the_full_message_and_mode(env, monkeypatch, tmp_path, _template_repository):
    project = "paste-log"
    bg = env["bg"]
    bg.register_project(shutil.copytree(_template_repository, tmp_path / project), project)
    bg.authorize_project_web(project, project)
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: True))
    _signed_in_tools(monkeypatch)
    monkeypatch.setattr(CCCMCP, "spawn_chat_worker", lambda *args: None)
    page = open_page(env, f"#/p/{project}/chat")
    question = "幫我看一下哪一步出錯了？"
    log = "\n".join(f"{i:03}  build  |  step {i}  |  {'failed' if i == 32 else 'ok'}" for i in range(1, 33))

    def paste(value):
        return page.eval(f"""const data = new DataTransfer();
            data.setData("text/plain", {json.dumps(value)});
            return document.querySelector("#chat-text").dispatchEvent(
              new ClipboardEvent("paste", {{clipboardData:data, bubbles:true, cancelable:true}}));""")

    def capture(name):
        if folder := os.environ.get("CHAT_PASTE_SHOTS"):
            page.eval("return Promise.all(document.getAnimations().filter(a => "
                      "a.effect.getTiming().iterations === 1).map(a => a.finished.catch(()=>{}))).then(()=>true)")
            Path(folder, name + ".png").write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))

    try:
        page.wait_for("document.querySelector('#chat-route')")
        assert paste("a short line")
        assert not paste("report export error\n" * 40)
        page.wait_for("document.querySelector('#chat-send').textContent === '送出'")
        assert not paste("second report\n" * 20)
        assert page.eval("return document.querySelectorAll('[data-remove-text]').length") == 2
        page.eval("document.querySelector('[data-remove-text]').click()")
        assert page.eval("return document.querySelector('.chat-clipping').innerText.includes('21 行')")
        page.eval("document.querySelector('[data-remove-text]').click()")
        page.eval("const s=document.querySelector('#chat-route');s.value='task';s.onchange()")
        assert not paste("x" * 1000)
        assert page.eval("return document.querySelector('#chat-route').value === 'task' && "
                         "!document.querySelector('#chat-route').disabled")
        page.eval("document.querySelector('[data-remove-text]').click()")
        assert not page.eval("return !!document.querySelector('[data-preview-text]')")
        page.eval(f"const s=document.querySelector('#chat-route');s.value='chat';s.onchange();"
                  f"const t=document.querySelector('#chat-text');t.value={json.dumps(question)};t.oninput()")
        assert not paste(log)
        assert page.eval("return document.querySelector('#chat-text').value") == question
        assert page.eval("return document.querySelector('.chat-clipping').innerText.includes('32 行')")
        capture("draft")
        page.eval("document.querySelector('[data-preview-text]').click()")
        assert page.eval("return document.querySelector('#mf-0').value") == log
        page.eval("document.querySelector('#mf-0').value+='!';document.querySelector('#modal-confirm').click()")
        page.wait_for("!document.querySelector('#modal-overlay')")
        page.eval("document.querySelector('#chat-send').click()")
        page.wait_for("document.querySelector('#chat-log [data-preview-text]') && !document.querySelector('[data-remove-text]')")
        chat = bg.list_chats(project)[0]["id"]
        saved = bg.get_chat(project, chat)
        full = question + "\n\n" + log + "!"
        assert [(e["kind"], e["text"]) for e in saved["events"]] == [("user", full)]
        bg._finish_chat_turn(project, chat, saved["turns"][0]["id"], "DONE")
        page.reload()
        page.wait_for("document.querySelector('[data-chat-edit]')")
        assert page.eval("return document.querySelector('.chat-bubble').innerText") == question
        assert "step 32" not in page.eval("return document.querySelector('#chat-log').innerText")
        capture("sent")
        assert page.eval("navigator.clipboard.writeText=async text=>{window.copied=text};"
                         "document.querySelector('.is-user [data-chat-copy]').click();return window.copied") == full
        page.eval("document.querySelector('[data-preview-text]').click()")
        assert page.eval("return document.querySelector('#mf-0').value") == log + "!"
        assert page.eval("return document.querySelector('#mf-0').readOnly")
        capture("preview")
        page.eval("HTMLAnchorElement.prototype.click=function(){window.downloaded=[this.download,this.href]};"
                  "document.querySelector('#modal-confirm').click()")
        page.wait_for("!document.querySelector('#modal-overlay')")
        assert page.eval("return window.downloaded[0]") == "貼上的文字.txt"
        assert page.eval("return fetch(window.downloaded[1]).then(r=>r.text())") == log + "!"
        page.eval("document.querySelector('[data-chat-edit]').click()")
        assert page.eval("return document.querySelector('#mf-0').value") == full
        page.eval("document.querySelector('#modal-cancel').click()")
        page.send("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=False)
        page.wait_for("document.querySelector('.chat-clipping').getBoundingClientRect().right <= innerWidth")
        capture("mobile")
        assert not paste(log)
        page.eval("const s=document.querySelector('#chat-route');s.value='auto';s.onchange();"
                  "const t=document.querySelector('#chat-text');t.value='請修正匯出按鈕的錯誤';t.oninput()")
        page.wait_for("document.querySelector('#chat-advice').innerText.includes('單次任務')")
        capture("narrow-task")
        assert page.eval("return document.querySelector('#chat-send').getBoundingClientRect().bottom <= "
                         "document.querySelector('#agent-meter').getBoundingClientRect().top")
    finally:
        page.close()


@pytest.mark.parametrize("stage", ["start", "finish"])
def test_stop_during_chat_scan_and_final_file_check(env, tmp_path, monkeypatch, _template_repository, stage):
    project = f"scan-{stage}"
    bg = env["bg"]
    bg.register_project(shutil.copytree(_template_repository, tmp_path / project), project)
    bg.authorize_project_web(project, project)
    scanning, resume = threading.Event(), threading.Event()
    calls, workers = [], []
    snapshot = CCCMCP._chat_snapshot

    def delayed(root, check, before=None, *, encodings=None, scanned_revision=None):
        if (before is None) == (stage == "start"):
            scanning.set()
            resume.wait(PATIENCE)
        return snapshot(root, check, before, encodings=encodings, scanned_revision=scanned_revision)

    def respond(self, chat, turn, root):
        calls.append(turn["id"])
        self._add_chat_event(project, chat["id"], turn["id"], "text", "這段程式設定預設值。")
        return "DONE", None, "這段程式設定預設值。"

    def spawn(self, turn):
        workers.append(threading.Thread(target=self.run_chat_turn, args=(turn,), daemon=True))
        workers[-1].start()

    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda *_: True))
    _signed_in_tools(monkeypatch)
    monkeypatch.setattr(CCCMCP, "spawn_chat_worker", spawn)
    monkeypatch.setattr(CCCMCP, "_chat_snapshot", staticmethod(delayed))
    monkeypatch.setattr(CCCMCP, "_run_chat_cli", respond)
    chat = bg.create_chat(project, "codex")["id"]
    page = open_page(env, f"#/p/{project}/chat/{chat}")
    try:
        page.wait_for("document.querySelector('#chat-text')")
        page.eval("const s=document.querySelector('#chat-text');s.value='說明一下這段程式';s.oninput();"
                  "document.querySelector('#chat-send').click()")
        assert scanning.wait(PATIENCE)
        page.wait_for("document.querySelector('#chat-stop')")
        if stage == "finish":
            page.wait_for("document.querySelector('.is-working')?.innerText.includes('回覆已完成') && "
                          "document.querySelector('.chat-answer')?.innerText.includes('設定預設值')")
            if shot := os.environ.get("CHAT_FINISH_SHOT"):
                Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
            resume.set()
            page.wait_for("document.querySelector('#chat-send:not(:disabled)') && !document.querySelector('.is-working')")
            assert bg.get_chat(project, chat)["turns"][-1]["status"] == "DONE"
            assert len(calls) == 1
            return
        page.wait_for("document.querySelector('.is-working')?.innerText.includes('尚未送給 AI')")
        page.eval("document.querySelector('#chat-stop').click()")
        page.wait_for("document.querySelector('#chat-stop:disabled') && "
                      "document.querySelector('.is-working')?.innerText.includes('正在停止')")
        if shot := os.environ.get("CHAT_STOP_SHOT"):
            Path(shot).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
        resume.set()
        page.wait_for("document.querySelector('#chat-send:not(:disabled)') && "
                      "document.querySelector('#chat-log').innerText.includes('已停止')")
        assert bg.get_chat(project, chat)["turns"][-1]["status"] == "STOPPED"
        assert not calls
    finally:
        resume.set()
        for worker in workers:
            worker.join(PATIENCE)
        page.close()


def test_github_browser_setup_callback_and_device_fallback(env, tmp_path, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    import httpx

    from ccc_mcp.adapters import mcp_servers, runtime_profiles
    from ccc_mcp.interfaces import runtime

    storage = {}
    managed = runtime.manage
    user = tmp_path / "User"
    user.mkdir()
    (user / "settings.json").write_text('{"http.proxy":"http://proxy.invalid:80"}', encoding="utf-8")
    monkeypatch.setattr(mcp_servers, "_app_support", lambda app: tmp_path)
    monkeypatch.setattr(runtime_profiles, "sdk_version", lambda: runtime_profiles.SDK)

    def secret(self, key, value=None):
        if value is not None:
            storage[key] = value
        return storage.get(key, "")

    def connect(profile, settings, address):
        assert settings["HTTPS_PROXY"] == "http://proxy.invalid:80"

        def reply(request):
            if request.url.host == "github.com":
                return httpx.Response(200, json={"access_token": "mock-token"})
            return httpx.Response(200, json={"login": "demo"})

        return httpx.AsyncClient(transport=httpx.MockTransport(reply), trust_env=False)

    async def isolated(home, body):
        if body.get("action") == "models":
            return {"models": [{"id": "demo-model", "vision": False}]}
        if body.get("action") == "login" and body.get("method") == "device":
            return {"key": "ticket", "code": "DEMO-CODE", "interval": 10}
        return await managed(tmp_path, body)

    monkeypatch.setattr(runtime_profiles.Profiles, "secret", secret)
    monkeypatch.setattr(runtime, "connection", connect)
    monkeypatch.setattr(runtime, "manage", isolated)
    page = open_page(env, "#/settings/assistant")

    def capture(name):
        if folder := os.environ.get("CCC_OAUTH_EVIDENCE"):
            Path(folder, name).write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))

    try:
        page.wait_for("document.querySelector('[data-op=use_editor_proxy]')?.getClientRects().length")
        page.eval("document.querySelector('[data-op=use_editor_proxy]').click()")
        page.wait_for("!document.querySelector('[data-op=use_editor_proxy]')")
        page.eval("window.open = () => ({location:{replace(url){ window.authUrl = url; }},close(){}});"
                  "document.querySelector('[data-op=browser_login]').click()")
        page.wait_for("document.querySelector('#ae-browserClient')?.getClientRects().length")
        page.eval("document.querySelector('[data-keep=account]').scrollIntoView({block:'center',behavior:'instant'})")
        capture("setup.png")
        page.eval("document.querySelector('#ae-browserClient').value='test-application';"
                  "document.querySelector('#ae-browserSecret').value='mock-secret';"
                  "document.querySelector('[data-op=oauth_setup]').click()")
        page.wait_for("window.authUrl && document.querySelector('#agent-device a')")
        url = urlsplit(page.eval("return window.authUrl"))
        assert url.hostname == "github.com" and url.path == "/login/oauth/authorize"
        params = parse_qs(url.query)
        assert "mock-secret" not in url.query and page.eval("return !document.querySelector('#ae-browserSecret').value")
        with httpx.Client(trust_env=False) as client:
            assert client.get(params["redirect_uri"][0], params={"code": "demo", "state": params["state"][0]}).is_success
        page.wait_for("document.querySelector('#ae-model')?.value === 'demo-model'")
        assert storage["github"] == "mock-token"
        page.eval("document.querySelector('[data-op=logout]').click()")
        page.wait_for("document.querySelector('[data-op=browser_login]')")
        page.eval("window.open = () => null; document.querySelector('[data-op=browser_login]').click()")
        page.wait_for("document.querySelector('#agent-device a')?.href.includes('/login/oauth/authorize?')")
        page.eval("document.querySelector('[data-op=cancel_login]').click()")
        page.wait_for("document.querySelector('[data-op=login]:enabled') && !document.querySelector('#agent-device a')")
        page.eval("document.querySelector('[data-keep=account]').scrollIntoView({block:'center',behavior:'instant'})")
        capture("login.png")
        page.eval("document.querySelector('[data-op=login]').click()")
        page.wait_for("document.querySelector('#agent-device code')?.textContent === 'DEMO-CODE'")
        page.eval("document.querySelector('[data-op=cancel_login]').click()")
        page.wait_for("!document.querySelector('#agent-device code')")
    finally:
        page.close()


def test_github_sign_in_can_cancel_and_pick_a_model_without_an_oauth_app(env, monkeypatch):
    from ccc_mcp.interfaces import runtime

    requests = []
    signed_in = False

    async def fake(home, body):
        nonlocal signed_in
        action = body.get("action", "state")
        if action == "login":
            requests.append(body)
            return {"key": "ticket", "code": "TEST-CODE", "interval": 0.1}
        if action == "poll":
            if len(requests) == 1:
                return {"interval": 0.1}
            signed_in = True
            return {"account": "demo"}
        if action == "cancel_login":
            return {}
        if action == "models":
            assert body["id"] == "github-account"
            return {"models": [{"id": "demo-model", "vision": False}]}
        if action == "save":
            requests.append(body)
            return {"id": "saved"}
        return {"profiles": [], "prefs": {"account": "demo"} if signed_in else {},
                "pending": [], "sdk": "1.0.35", "supported": "1.0.35"}

    monkeypatch.setattr(runtime, "manage", fake)
    page = open_page(env, "#/settings/assistant")
    try:
        button = "document.querySelector('[data-op=login]')"
        page.wait_for(button + "?.getClientRects().length")
        assert not page.eval("return document.querySelector('details[data-keep=custom-oauth]').open")
        page.eval(button + ".click()")
        page.wait_for("document.querySelector('#agent-device code')?.textContent === 'TEST-CODE'")
        assert page.eval("return document.querySelector('#agent-device a').href") == "https://github.com/login/device"
        page.eval("document.querySelector('[data-op=cancel_login]').click()")
        page.wait_for("!document.querySelector('#agent-device code') && !" + button + ".disabled")
        page.eval(button + ".click()")
        page.wait_for("document.querySelector('#ae-model')?.value === 'demo-model'")
        assert requests == [{"action": "login"}] * 2
        page.eval("document.querySelector('#ae-model').form.requestSubmit()")
        page.wait_for("!document.querySelector('#ae-model')")
        assert requests[-1]["data"] == {"provider": "github", "auth": "github",
                                        "model": "demo-model", "name": "Copilot · demo-model"}
        assert requests[-1]["default"]
    finally:
        page.close()


def test_startup_hook_explicit_trust_dry_run_and_disable(env, tmp_path, monkeypatch):
    from test_session_hook import hook_files

    from ccc_mcp.adapters.runtime_profiles import Profiles

    bg = env["bg"]
    bg.authorize_project_web("demo", "demo")
    profiles = Profiles(bg.home)
    key = profiles.save("model", "", dict(name="Hook test", model="demo", provider="compatible",
                                           url="http://local.invalid/v1"))
    script = hook_files(tmp_path, monkeypatch)
    page = open_page(env, "#/p/demo?hook")
    try:
        page.wait_for("document.querySelector('#hook-enable')")
        page.eval(f"""const s = document.querySelector('#hook-model');
            s.value = '{key}'; s.onchange(); document.querySelector('#hook-enable').click()""")
        page.wait_for("document.querySelector('#hook-test')")
        assert not page.eval("return document.querySelector('#hook-enable').getClientRects().length")
        assert not script.with_suffix(".count").exists()
        page.eval("document.querySelector('#hook-test').click()")
        page.wait_for("document.querySelector('.hook-box [role=status]').textContent.includes('16')")
        assert script.with_suffix(".count").read_text() == "x"
        assert "sample knowledge" not in page.eval("return document.querySelector('.hook-box').textContent")
        page.eval("document.querySelector('#hook-disable').click()")
        page.wait_for("!document.querySelector('#hook-test')")
    finally:
        page.close()
        profiles.remove(key)


def test_copilot_quota_survives_chat_refresh_and_clears_on_logout(env, monkeypatch):
    plan = env["app"].state.copilot_plan
    data = dict(status="ready", captured_at=int(time.time()), windows=[
        dict(kind="premium_interactions", used_percent=24, used=72, total=300),
        dict(kind="chat", unlimited=True, used_percent=None)])

    async def quota():
        return data

    monkeypatch.setattr(plan, "refresh", quota)
    page = open_page(env, "#/p/demo/chat")
    try:
        page.wait_for("document.querySelector('#agent-meter summary')?.textContent.includes('76%')")
        page.eval("window.cccMeter.context(null, null, {claude:null}); document.querySelector('#agent-meter summary').click()")
        page.wait_for("document.querySelector('.meter-panel')?.textContent.includes('300')")
        assert "76%" in page.eval("return document.querySelector('#agent-meter summary').textContent")
        data = {"status": "signed_out"}
        page.eval("window.cccMeter.refreshCopilot()")
        page.wait_for("document.querySelector('.meter-panel a[href=\"#/settings/assistant\"]')")
        assert "76%" not in page.eval("return document.querySelector('#agent-meter').textContent")
        data = {"status": "signed_out", "editor": dict(status="ready", captured_at=int(time.time()), windows=[
            dict(kind="premium_interactions", used_percent=24, used=72, total=300),
            dict(kind="chat", unlimited=True, used_percent=None)])}
        page.eval("window.cccMeter.refreshCopilot()")
        page.wait_for("document.querySelector('#agent-meter summary').textContent.includes('VS Code')")
        assert "76%" in page.eval("return document.querySelector('#agent-meter summary').textContent")
        assert page.eval("return document.querySelector('.meter-tool .copilot-icon').getBoundingClientRect().width > 0")
        assert "300" in page.eval("return document.querySelector('.meter-panel').textContent")
        if folder := os.environ.get("CCC_OAUTH_EVIDENCE"):
            Path(folder, "quota.png").write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
        # The original VSIX returned three anonymous credits in a fixed order.
        data["editor"]["windows"] = [dict(kind="ai_credits", used_percent=p) for p in (100, 0, 1.8)]
        page.eval("window.cccMeter.refreshCopilot()")
        page.wait_for("document.querySelector('.copilot-quota')?.textContent.includes('98.2%')")
        assert "100%" in page.eval("return document.querySelector('.meter-tool.copilot').textContent")
        labels = page.eval("return [...document.querySelectorAll('.copilot-quota li strong')].map(n=>n.textContent)")
        assert len(set(labels)) == 3
        data["editor"]["windows"] = [dict(kind="ai_credits", category="completions", used_percent=90),
                                     dict(kind="ai_credits", category="chat", used_percent=41)]
        page.eval("window.cccMeter.refreshCopilot()")
        page.wait_for("document.querySelector('.meter-tool.copilot').textContent.includes('59%')")
        assert page.eval("return document.querySelector('.copilot-quota li strong').textContent") == labels[2]
        data["editor"] = {"status": "unauthorized"}
        page.eval("window.cccMeter.refreshCopilot()")
        page.wait_for("!document.querySelector('#agent-meter').textContent.includes('59%')")
    finally:
        page.close()


@pytest.mark.parametrize("workflow", ["classic", "standard"])
def test_waiting_chatgpt_task_can_change_one_turn_and_only_then_accept_corrections(
    env, tmp_path, monkeypatch, workflow
):
    from test_task_handoff import report

    bg, project = env["bg"], f"takeover-{workflow}"
    bg.create_project(project, str(tmp_path / project), profile="chatgpt-only")
    bg.authorize_project_web(project, project)
    bg.configure_workflow(project, workflow)
    bg.configure_workflow_selection(project, "fixed")
    calls = []
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda self, key: calls.append(key))
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda name: name == "codex"))
    tools = {"codex": {"installed": True, "logged_in": False}}
    monkeypatch.setattr("ccc_mcp.interfaces.web.provider_login_status", lambda: tools)
    task = bg.start_project_request(project, "Build a portfolio", new_stream=True)["workstream"]["id"]
    original = bg.get_task_status(project, task)["executions"][0]["id"]
    page = open_page(env, f"#/p/{project}/tasks/{task}")
    try:
        page.wait_for("document.querySelector('.task-next .primary')?.hash === '#/settings/cli-codex'")
        assert page.eval("return document.querySelector('#task-message-form').hidden")
        assert page.eval("return document.querySelector('.task-next details a').hash") == "#/settings/chatgpt"
        tools["codex"]["logged_in"] = True
        page.eval("location.reload()")
        page.wait_for("document.querySelector('.task-next button[data-use-ai=codex]')")
        page.eval("const b = document.querySelector('.task-next button[data-use-ai=codex]'); b.click(); b.click()")
        page.wait_for("document.querySelector('.task-next.running')")
        assert page.eval("return document.querySelector('#task-message-form').hidden")
        assert len(calls) == 1
        with pytest.raises(BridgeError, match="step has changed"):
            bg.take_over_handoff(project, task, original, "codex")
        assert len(calls) == 1
        assert bg.get_project_settings(project)["roles"]["SA"]["provider"] == "chatgpt"
        bg.finish_execution(calls[0], report=report(document="Use a gallery"))
        page.wait_for("!document.querySelector('#task-message-form').hidden")
        assert page.eval("return !!document.querySelector('#task-message-send:enabled')")
    finally:
        page.close()


def test_experience_file_choices_unlock_recheck_from_console(env, tmp_path, monkeypatch, human):
    from ccc_mcp.core import experience
    from ccc_mcp.infra.security import digest

    project, root, bg = "file-decisions", tmp_path / "site", env["bg"]
    jobs = []
    monkeypatch.setattr(experience, "spawn", lambda home, run: jobs.append(run))
    bg.create_project(project, str(root), profile="chatgpt-only")
    bg.authorize_project_web(project, project)
    task = bg.create_task(project, "做一個菜單頁", new_stream=True)["id"]
    bg.store.execute("UPDATE tasks SET state='AWAITING_PM_REVIEW' WHERE project_id=? AND id=?", (project, task))
    bg.accept_local(project, task)
    changes = []
    for name in ("about.html", "menu.html", "style.css"):
        (root / name).write_bytes(b"before")
        bg.write_authorized_project_file(project, name, "changed", digest(b"before"))
        changes.append({"path": name, "before": digest(b"before"), "after": digest(b"changed")})
    (root / "about.html").write_bytes(b"personal")
    (root / "menu.html").write_bytes(b"later")
    experience.finish_run(bg, jobs[0], "incomplete", {"pending": changes, "reason": "restore", "issues": []})
    page = open_page(env, f"#/p/{project}/tasks/{task}")
    try:
        page.wait_for("document.querySelector('[data-xp=retry]:disabled')")
        page.eval("document.querySelector('[data-xp=restore]').click()")
        page.wait_for("document.querySelector('.xp').innerText.includes('style.css · 已還原')")
        assert (root / "style.css").read_bytes() == b"before"
        page.eval("document.querySelector('.xp [data-file]').previousElementSibling.querySelector('summary').click()")
        page.wait_for("document.querySelector('.xp details[open]')")
        comparison = page.eval("return document.querySelector('.xp details[open]').innerText")
        assert "-before" in comparison and "+personal" in comparison and "+changed" not in comparison
        page.eval("document.querySelector('.xp details[open] details summary').click()")
        assert "+changed" in page.eval("return document.querySelector('.xp details[open]').innerText")
        page.eval("document.querySelector('[data-xp=keep]').click()")
        page.wait_for("document.querySelectorAll('[data-xp=replace]').length === 1")
        # The resolved about.html comparison can legitimately remain open.
        menu = """document.querySelector('.xp [data-file="menu.html"]').previousElementSibling"""
        page.eval(f"{menu}.querySelector('summary').click()")
        page.wait_for(f"{menu}.open")
        comparison = page.eval(f"return {menu}.innerText")
        assert "-before" in comparison and "+later" in comparison
        page.eval("document.querySelector('[data-xp=replace]').click()")
        page.wait_for("document.querySelector('#modal-confirm')")
        assert (root / "menu.html").read_bytes() == b"later"
        page.eval("document.querySelector('#modal-confirm').click()")
        page.wait_for("document.querySelector('[data-xp=retry]:enabled')")
        assert (root / "menu.html").read_bytes() == b"before"
        assert (root / "about.html").read_bytes() == b"personal"
        page.eval("document.querySelector('[data-xp=retry]').click()")
        page.wait_for("document.querySelector('[data-xp=stop]')")
        assert len(jobs) == 2
    finally:
        page.close()
        experience.finish_run(bg, jobs[-1], "done", {"issues": []})


def test_experience_stop_rechecks_until_settled_even_when_timeline_fails(env, tmp_path, monkeypatch, human):
    from ccc_mcp.core import experience

    project, bg = "stop-refresh", env["bg"]
    jobs = []
    monkeypatch.setattr(experience, "spawn", lambda home, run: jobs.append(run))
    bg.create_project(project, str(tmp_path / "site"), profile="chatgpt-only")
    bg.authorize_project_web(project, project)
    task = bg.create_task(project, "做一個登入頁", new_stream=True)["id"]
    bg.store.execute("UPDATE tasks SET state='AWAITING_PM_REVIEW' WHERE project_id=? AND id=?", (project, task))
    bg.accept_local(project, task)
    page = open_page(env, f"#/p/{project}/tasks/{task}")
    try:
        page.wait_for("document.querySelector('[data-xp=stop]')")
        page.eval("window.originalStop = document.querySelector('[data-xp=stop]')")
        bg.store.execute("UPDATE experience_runs SET report=json_set(report,'$.stage','reading') WHERE id=?", (jobs[0],))
        page.eval("""document.dispatchEvent(new CustomEvent("xp-refresh",
            {detail:{run:document.querySelector('.xp').dataset.run, action:"retry"}}))""")
        page.wait_for("document.querySelector('.xp').textContent.includes('讀者')")
        assert page.eval("return window.originalStop === document.querySelector('[data-xp=stop]')")
        # Force the first status read to catch the worker still shutting down.
        # A broken timeline prevents the ordinary task poll from helping.
        page.eval("""const fetch = window.fetch.bind(window);
            window.stops = window.reads = 0;
            window.fetch = async (path, opts) => {
              if (path.endsWith('/timeline')) return new Response('{}', {status:503});
              if (path.endsWith('/action/stop')) window.stops++;
              const response = await fetch(path, opts);
              if (path.endsWith('/tasks/TASK-0001') && (await response.clone().json()).experience?.stopping)
                window.reads++;
              return response;
            };
            document.querySelector('[data-xp=stop]').click();""")
        page.wait_for("window.reads && document.querySelector('[data-xp=stop]:disabled')")
        experience.interrupted(bg, jobs[0], "stopped")
        page.wait_for("document.querySelector('.xp').innerText.includes('檢查已停止')")
        assert not page.eval("return document.body.innerText.includes('正在停止')")
        assert page.eval("return window.stops") == 1
        assert len(jobs) == 1
    finally:
        page.close()
        experience.interrupted(bg, jobs[0], "stopped")


def test_readonly_document_handoff_queues_exactly_one_plan_after_confirmation(env, tmp_path, monkeypatch, human):
    from ccc_mcp.core import experience, reader

    project, bg = "book-review", env["bg"]
    jobs, plans = [], []
    monkeypatch.setattr(experience, "spawn", lambda home, run: jobs.append(run))
    monkeypatch.setattr(CCCMCP, "spawn_planning_worker", lambda self, run: plans.append(run))
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda name: name == "codex"))
    monkeypatch.setattr("ccc_mcp.core.goals.native_executable", lambda name: "stand-in")
    monkeypatch.setattr("ccc_mcp.interfaces.web.provider_login_status",
                        lambda: {"codex": {"installed": True, "logged_in": True}})
    bg.create_project(project, str(tmp_path / "site"), profile="chatgpt-only")
    bg.authorize_project_web(project, project)
    task = bg.create_task(project, "做一個登入頁", new_stream=True)["id"]
    bg.store.execute("UPDATE tasks SET state='AWAITING_PM_REVIEW' WHERE project_id=? AND id=?", (project, task))
    bg.accept_local(project, task)
    data = dict(issues=[], shots=[], documents=["guide.pdf"], web=False)
    reader.issue(data, dict(document="guide.pdf", name=None, flow="第 3 頁"), "下方", "缺少說明", "看不懂")
    experience.finish_run(bg, jobs[0], "done", data)
    bg.revoke_project_local(project)
    goal = bg.experience_action(project, jobs[0], "solve")["goal_id"]
    page = open_page(env, f"#/p/{project}/tasks/{goal}")
    try:
        page.wait_for("document.querySelector('#xp-plan-local')")
        page.eval("document.querySelector('#xp-plan-local').click()")
        page.wait_for("document.querySelector('#mf-0')")
        assert not plans and bg.get_project_access(project)["mode"] == "read-only"
        page.eval("document.querySelector('#mf-0').value='book-review'; document.querySelector('#modal-confirm').click()")
        page.wait_for("document.querySelector('#goal-stop-plan')")
        assert len(plans) == 1
        assert bg.get_project_access(project)["mode"] == "read-write"
        assert bg.store.one("select provider from goal_plan_runs where id=?", (plans[0],))["provider"] == "codex"
    finally:
        page.close()


def test_reconnected_console_clears_expired_banner_and_route_closes_confirmation(env):
    page = env["browser"].page("about:blank")
    try:
        page.goto(f"{env['base']}/#token=wrong-key")
        page.wait_for("document.querySelector('#session-expired')")
        page.eval(f"location.hash='#/p/demo/tasks?token={TOKEN}'")
        page.wait_for("document.querySelector('#work-start') && !document.querySelector('#session-expired')")
        assert not page.eval("return document.body.classList.contains('session-unavailable')")
        page.eval("location.hash='#/'")
        page.wait_for("document.querySelector('#btn-create-project')")
        page.eval("document.querySelector('#btn-create-project').click()")
        page.wait_for("document.querySelector('#modal-overlay')")
        page.eval("location.hash='#/p/demo/tasks'")
        page.wait_for("document.querySelector('#work-start') && !document.querySelector('#modal-overlay')")
    finally:
        page.close()


def test_goal_must_cards_take_precedence_and_create_one_correction(env, tmp_path, monkeypatch):
    from ccc_mcp.core import experience_store

    bg = env["bg"]
    bg.authorize_project_web("demo", "demo")
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command("demo", command)
    gid = bg.create_goal("demo", "Make a three-page guide")["id"]
    bg.import_goal_plan("demo", gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal("demo", gid)["plan"]
    bg.approve_goal_web("demo", gid, 1, saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "spawn_goal_worker", lambda *args: None)
    monkeypatch.setattr(CCCMCP, "spawn_phase_worker", lambda *args: None)
    run = bg.start_goal_run("demo", gid, adapter="fake", spawn=False)
    drive_goal(bg, run["id"])
    ident = "f" * 32
    photo = experience_store.save(bg.home, "demo", ident, 1, b"\x89PNG\r\n\x1a\npage")
    report = dict(documents=["test.pptx"], web=False, steps=[],
                  shots=[dict(name="01.png",sha256=photo["sha256"],page=5,document="test.pptx",flow="第 5 頁")],
                  issues=[dict(document="test.pptx", flow="第 5 頁", type="外觀瑕疵", severity="must",
                               steps="第 5 頁", observed=text, expected="清楚", shot="01.png", position=pos)
                          for text,pos in (("字看不清楚","左側"),("標題重疊","右側"))])
    bg.store.execute("INSERT INTO experience_runs VALUES (?,?,?,?,?,?,?,?)",
                     (ident,"demo","goal",gid,run["id"],time.time(),"done",json.dumps(report)))
    page = open_page(env, f"#/p/demo/tasks/{gid}")
    try:
        page.wait_for("document.querySelector('.goal-next h2')?.textContent.includes('第 5 頁有 2 個問題要修')")
        assert page.eval("return !document.querySelector('.goal-issues').textContent.includes('目前沒有待修正')")
        assert page.eval("return document.querySelector('.goalrun-verification').textContent.includes('要修')")
        page.eval("document.querySelector('.goal-next .btn.primary').click()")
        page.wait_for("document.querySelector('#xp-handoff')?.textContent.includes('標題重疊')")
        assert page.eval("return document.querySelector('#xp-handoff').textContent.includes('字看不清楚')")
    finally:
        page.close()


def test_chat_confirmation_uses_saved_route_once_after_reopening(env, tmp_path, monkeypatch, _template_repository):
    bg = env["bg"]
    monkeypatch.setattr("ccc_mcp.interfaces.web.provider_login_status",
                        lambda: {"claude": {"installed": True, "logged_in": True}})
    project = "saved-mode"
    bg.register_project(shutil.copytree(_template_repository, tmp_path / project), project)
    bg.authorize_project_web(project, project)
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda tool: True))
    chat = bg.create_chat(project, "claude", "claude-haiku-5-5", "low")["id"]
    for request, answer in [("先規劃部署", "請確認地端設定。"), ("地端也一樣", "會先檢查部署。")]:
        turn = bg.send_chat_message(project, chat, request, spawn=False)["turns"][-1]["id"]
        bg._add_chat_event(project, chat, turn, "text", answer + ("\n[[ccc:goal-ready]]" if request == "地端也一樣" else "\n[[ccc:goal]]"))
        bg._finish_chat_turn(project, chat, turn, "DONE")
    bridge = env["app"].state.bridge
    original = bridge.start_goal_work

    def without_planner(*args, **kwargs):
        assert kwargs["auto_plan"]
        return original(*args, **{**kwargs, "auto_plan": False})

    monkeypatch.setattr(bridge, "start_goal_work", without_planner)
    page = open_page(env, f"#/p/{project}/chat/{chat}")
    try:
        page.wait_for("document.querySelector('#chat-text')")
        assert not page.eval("return document.body.innerText.includes('[[ccc:')")

        def advice(text):
            return page.eval(f"""
              const field = document.querySelector('#chat-text');
              field.value = {json.dumps(text)};
              field.dispatchEvent(new Event('input'));
              return document.querySelector('#chat-advice').innerText;
            """)

        page.wait_for("document.querySelector('#modal-confirm')")
        assert "會先檢查部署" in page.eval("return document.querySelector('#modal-overlay').textContent")
        assert "同意並開始規劃" in page.eval("return document.querySelector('#modal-confirm').textContent")
        page.eval("document.querySelector('#modal-cancel').click()")
        assert not bg.list_goals(project)
        assert "專案對話" in advice("好，先不要開始")
        assert "分階段任務" in advice("")
        page.eval("document.querySelector('#chat-send').click()")
        page.wait_for("document.querySelector('#modal-confirm')")
        assert not bg.list_goals(project)
        page.eval("const b=document.querySelector('#modal-confirm'); b.click(); b.click()")
        page.wait_for("document.querySelector('.chat-work')", 15)
        goal, = bg.list_goals(project)
        record = bg.get_goal(project, goal["id"])["requirement"]
        assert "先規劃部署" in record and "地端也一樣" in record and "[[ccc:" not in record
        assert not bg.get_chat(project, chat)["suggestion"]
        assert goal["id"] in advice("好，開始")
        assert not bg.list_tasks(project)
    finally:
        page.close()


def test_chat_review_is_opt_in_and_compares_saved_versions(env, monkeypatch, tmp_path, _template_repository):
    from ccc_mcp.core import chat_review as review
    from ccc_mcp.core import visual_review

    project = "chat-radar"
    bg = env["bg"]
    root = shutil.copytree(_template_repository, tmp_path / project)
    bg.register_project(root, project)
    bg.authorize_project_web(project, project)
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: True))
    _signed_in_tools(monkeypatch)
    chat = bg.create_chat(project, "claude")["id"]
    turn = bg.send_chat_message(project, chat, "Make a website index.html", spawn=False)["turns"][-1]["id"]
    page_file = root / "index.html"
    page_file.write_bytes(b"<p>v1</p>")
    (root / "main.js").write_bytes(b"void 0;")
    bg._add_chat_event(project, chat, turn, "text", "[Site](./index.html) and `main.js`")
    bg._finish_chat_turn(project, chat, turn, "DONE", files=["index.html", "main.js"])
    calls = []

    def rate(tool, model, prompt, images, timeout, cancelled):
        calls.append(model)
        marks = {key: [1, "Clear page title", 5 + len(calls)] for key in visual_review.AXES}
        return json.dumps({"visual": marks}), {"reported_models": [model]}

    monkeypatch.setattr(review.walk, "find_chrome", find_chrome)
    monkeypatch.setattr(review.experience_ai, "ask", rate)
    monkeypatch.setattr(review, "render", lambda root, path, cancelled: ({1280: path.read_bytes(), 375: b"phone"}, 2))
    page = open_page(env, f"#/p/{project}/chat/{chat}")
    try:
        page.wait_for("document.querySelector('#chat-log .vr-start')")
        assert page.eval("return document.querySelectorAll('#chat-log .vr-start').length") == 1
        assert not calls
        page.eval("document.querySelector('#chat-log .vr-start').click()")
        page.wait_for("document.querySelector('.vr-total')?.textContent==='60'")
        page.eval("document.querySelector('.vr-dialog header button').click()")
        page.wait_for("!document.querySelector('.vr-dialog')")
        page_file.write_bytes(b"<p>v2</p>")
        page.eval("document.querySelector('#chat-log .vr-start').click()")
        page.wait_for("document.querySelector('.vr-old polygon') && document.querySelector('.vr-total').textContent==='70'")
        assert "+10" in page.eval("return document.querySelector('.vr-delta').textContent")
        page.eval("const s=document.querySelector('#vr-compare'); s.value=''; s.dispatchEvent(new Event('change'))")
        page.wait_for("!document.querySelector('.vr-old') && document.querySelector('.vr-main polygon')")
        assert calls == ["claude-haiku-5-5"] * 2
    finally:
        page.close()


def test_old_success_cannot_clear_a_new_session_warning(env):
    page = open_page(env, "#/p/demo/overview")
    try:
        page.wait_for("document.querySelector('#sheet .content h1, #sheet .content h2')")
        page.eval("""
          const send = window.fetch.bind(window);
          const pending = new Promise(resolve => { window.releaseEarlier = resolve; });
          window.fetch = async (url, options) => {
            if (url === "/api/projects") {
              const response = await send(url, options);
              window.earlierReady = response.ok;
              await pending;
              const body = await response.text();
              const late = new Response(body);
              late.text = async () => {
                requestAnimationFrame(() => { window.earlierReturned = true; });
                return body;
              };
              return late;
            }
            return new Response("{}", {status:401});
          };
          location.hash = '#/';
        """)
        page.wait_for("window.earlierReady && document.querySelector('#session-expired')")
        page.eval("window.releaseEarlier()")
        page.wait_for("window.earlierReturned")
        assert page.eval("return !!document.querySelector('.session-unavailable #session-expired')")
    finally:
        page.close()


def test_required_task_skill_survives_navigation_and_reaches_the_saved_task(env, tmp_path, monkeypatch):
    from test_visual_routing import guide

    hub, project = env["bg"], "single-skill"
    hub.create_project(project, str(tmp_path / project), profile="chatgpt-only")
    hub.authorize_project_web(project, project)
    hub.configure_workflow(project, "standard")
    hub.configure_workflow_selection(project, "fixed")
    for role in ("SA", "SD", "RD", "REVIEW"):
        hub.configure_role(project, role, "codex")
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda tool: tool == "codex"))
    monkeypatch.setattr("ccc_mcp.interfaces.web.provider_login_status", lambda: {
        "codex": {"installed": True, "logged_in": True}
    })
    monkeypatch.setattr(CCCMCP, "spawn_worker", lambda *_: None)
    path = guide(hub.home / "skills", "studio-guide")
    page = open_page(env, f"#/p/{project}/tasks")
    try:
        page.wait_for("document.querySelector('#work-text')")
        page.eval("""
            if (document.querySelector('#work-panel').hidden) document.querySelector('#work-new-toggle').click();
            const input = document.querySelector('#work-text');
            input.value = '製作一頁可用鍵盤操作的工作坊報名網頁';
            input.dispatchEvent(new Event('input'));
            const route = document.querySelector('#work-route');
            route.value = 'task';
            route.dispatchEvent(new Event('change'));
            document.querySelector('#single-required').open = true;
        """)
        page.wait_for("document.querySelector('#single-skill option[value=studio-guide]')")
        page.eval("const s=document.querySelector('#single-skill'); s.value='studio-guide';"
                  "s.dispatchEvent(new Event('change'));")
        page.eval(f"location.hash='#/p/{project}/chat'")
        page.wait_for("document.querySelector('#chat-route')")
        page.eval("const r=document.querySelector('#chat-route'); r.value='task'; r.onchange()")
        page.wait_for("document.querySelector('#chat-task-guide:not([hidden]) #chat-task-skill option[value=studio-guide]')")
        assert page.eval("return document.querySelector('#chat-task-skill').value") == ""
        page.eval(f"location.hash='#/p/{project}/tasks'")
        page.wait_for("document.querySelector('#single-skill')?.value === 'studio-guide'")
        page.eval("document.querySelector('#work-start').click()")
        page.wait_for("document.querySelector('.task-workflow')?.textContent.includes('studio-guide')")
        task = hub.list_tasks(project)[0]["id"]
        assert hub._task_flow(project, task)["required_skill"] == "studio-guide"
    finally:
        page.close()
        path.unlink()
        path.parent.rmdir()


def test_editor_sources_multiple_selection_and_live_catalog(env, tmp_path, monkeypatch):
    from test_session_hook import editor_files

    from ccc_mcp.adapters.runtime_profiles import Profiles

    bg = env["bg"]
    project = "editor-demo"
    repo = editor_files(tmp_path / "project")
    bg.register_project(repo, project, "Editor settings")
    bg.authorize_project_web(project, project)
    profiles = Profiles(bg.home)
    monkeypatch.setenv("COPILOT_HOME", str(tmp_path / "profile"))
    key = profiles.save("model", "", dict(name="Local demo", model="demo", provider="compatible",
                                        url="http://local.invalid/v1"))
    page = open_page(env, "#/p/editor-demo?hook")
    try:
        page.wait_for("document.querySelectorAll('.hook-source input').length === 5")
        assert page.eval("return document.querySelector('#hook-enable').disabled")
        page.eval(f"""const s = document.querySelector('#hook-model');
            s.value = '{key}'; s.onchange();
            document.querySelectorAll('.hook-source input').forEach(x=>x.click());
            document.querySelector('#hook-enable').click()""")
        page.wait_for("document.querySelector('#hook-test')")
        page.eval("document.querySelector('#hook-test').click()")
        page.wait_for("document.querySelector('.hook-box [role=status]').textContent.includes('1718')", timeout=40)
        assert "example_private_value" not in page.eval("return document.querySelector('.hook-box').innerHTML")
        if target := os.environ.get("EDITOR_SHOTS"):
            page.eval("localStorage.setItem('ccc_ui_locale','zh-TW')")
            page.reload()
            page.wait_for("document.querySelector('#hook-test')")
            page.eval("document.querySelector('#hook-test').click()")
            page.wait_for("document.querySelector('.hook-box [role=status]').textContent.includes('1718')", timeout=40)
            for width in (1280, 375):
                page.send("Emulation.setDeviceMetricsOverride", width=width, height=960, deviceScaleFactor=1, mobile=False)
                for theme in ("light", "dark"):
                    page.eval(f"""document.documentElement.dataset.theme = '{theme}';
                        document.querySelector('.hook-box').closest("details").scrollIntoView({{block:"start"}});
                        await document.fonts.ready;
                        await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));
                        await Promise.allSettled(document.getAnimations().filter(a=>a.playState==="running"
                            && a.effect.getTiming().iterations!==Infinity).map(a=>a.finished));""")
                    page.wait_for("document.querySelector('.hook-box').getBoundingClientRect().top < 330")
                    data = page.send("Page.captureScreenshot", format="png")["data"]
                    (Path(target) / f"{width}-{theme}.png").write_bytes(base64.b64decode(data))
        page.eval("document.querySelector('#hook-disable').click()")
        page.wait_for("!document.querySelector('#hook-test')")
    finally:
        page.eval("localStorage.removeItem('ccc_ui_locale')")
        page.close()
        profiles.remove(key)


def test_sidebar_locale_options_have_readable_opaque_colors_in_both_themes(env):
    page = open_page(env, "#/")
    try:
        page.wait_for("document.querySelector('#ui-locale')")
        for theme in ("light", "dark"):
            contrast = page.eval(f"""document.documentElement.dataset.theme = '{theme}';
                const select = document.querySelector('#ui-locale');
                function luminance(color) {{
                    if (!color.startsWith('rgb(')) return NaN;
                    const [r, g, b] = color.match(/[0-9]+/g).map(n => n / 255)
                        .map(x => x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4);
                    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
                }}
                return [select, ...select.options].map(el => {{
                    const style = getComputedStyle(el);
                    if (style.colorScheme !== 'dark') return 0;
                    return (luminance(style.color) + 0.05) / (luminance(style.backgroundColor) + 0.05);
                }});""")
            assert len(contrast) >= 3 and all(ratio and ratio >= 4.5 for ratio in contrast)
    finally:
        page.close()


def test_chat_pauses_the_project_goal_and_preserves_the_draft(env, tmp_path, monkeypatch, _template_repository):
    project = "chat-pause"
    bg = env["bg"]
    bg.register_project(shutil.copytree(_template_repository, tmp_path / project), project)
    bg.authorize_project_web(project, project)
    command = scripted_test(tmp_path, ["pass"])
    bg.configure_test_command(project, command)
    gid = bg.create_goal(project, "檢查訂票流程")["id"]
    bg.import_goal_plan(project, gid, plan_dict(command, phases=1), 0)
    saved = bg.get_goal(project, gid)["plan"]
    bg.approve_goal_web(project, gid, saved["version"], saved["sha256"], f"APPROVE {gid} v1")
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: True))
    _signed_in_tools(monkeypatch)
    for method in ("spawn_goal_worker", "spawn_phase_worker", "spawn_worker"):
        monkeypatch.setattr(CCCMCP, method, lambda *args: None)
    run = bg.start_goal_run(project, gid, adapter="fake", spawn=False)
    page = open_page(env, f"#/p/{project}/chat")
    try:
        page.wait_for("document.querySelector('#chat-pause-goal')")
        assert page.eval("return document.querySelector('#chat-route').value") == "chat"
        page.eval("const box=document.querySelector('#chat-text');box.value='訂票紀錄在哪？';"
                  "box.dispatchEvent(new Event('input'))")
        if folder := os.environ.get("CCC_CHAT_PAUSE_EVIDENCE"):
            Path(folder, "pause.png").write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
        page.eval("document.querySelector('#chat-pause-goal').click()")
        page.wait_for("!document.querySelector('#chat-pause-goal')")
        assert bg.get_goal_run(project, run["id"])["status"] == "PAUSED"
        assert page.eval("return document.querySelector('#chat-text').value") == "訂票紀錄在哪？"
    finally:
        page.close()


def test_vscode_copilot_choose_save_and_reconnect(env, tmp_path, monkeypatch):
    from ccc_mcp.adapters import runtime_profiles, vscode_copilot
    from ccc_mcp.interfaces import runtime

    manage = runtime.manage
    connected = False

    async def catalog():
        if not connected:
            raise BridgeError(vscode_copilot.DISCONNECTED)
        return [{"id": "demo", "name": "Demo Copilot"}, {"id": "second", "name": "Demo 2"}]

    async def isolated(home, body):
        assert body.get("action") not in ("login", "poll")
        return await manage(tmp_path, body)

    monkeypatch.setattr(runtime_profiles, "sdk_version", lambda: runtime_profiles.SDK)
    monkeypatch.setattr(vscode_copilot, "catalog", catalog)
    monkeypatch.setattr(runtime, "manage", isolated)
    page = open_page(env, "#/settings/assistant")
    try:
        page.wait_for("document.querySelector('[data-op=vscode_models]')?.getClientRects().length")
        page.eval("document.querySelector('[data-op=vscode_models]').click()")
        page.wait_for("document.querySelector('[data-say=vscode]')?.textContent.includes('Connect Copilot')")
        connected = True
        page.eval("document.querySelector('[data-op=vscode_models]').click()")
        page.wait_for("document.querySelector('#ae-model')?.value === 'demo'")
        page.eval("document.querySelector('[data-keep=vscode]').scrollIntoView({block:'center',behavior:'instant'})")
        if folder := os.environ.get("CCC_OAUTH_EVIDENCE"):
            Path(folder, "editor.png").write_bytes(base64.b64decode(page.send("Page.captureScreenshot")["data"]))
        page.eval("document.querySelector('#agent-edit form').requestSubmit()")
        page.wait_for("document.querySelector('.assistant-item [data-op=vscode_models]')")
        page.eval("document.querySelector('.assistant-item [data-op=vscode_models]').click()")
        page.wait_for("document.querySelector('#ae-model')?.value === 'demo'")
        page.eval("document.querySelector('#ae-model').value='second';document.querySelector('#agent-edit form').requestSubmit()")
        page.wait_for("!document.querySelector('#agent-edit form')")
        state = runtime_profiles.Profiles(tmp_path).state()
        model, = state["profiles"]
        assert model["provider"] == "vscode" and model["model"] == "second"
        assert model["id"] == state["prefs"]["default_model"] and not state["prefs"].get("account")
    finally:
        page.close()


def test_chat_lists_all_editor_models_and_remembers_effort(env, tmp_path, monkeypatch):
    from ccc_mcp.adapters import runtime_profiles, vscode_copilot

    monkeypatch.setattr(runtime_profiles, "sdk_version", lambda: runtime_profiles.SDK)
    store = runtime_profiles.Profiles(tmp_path)
    monkeypatch.setattr(runtime_profiles, "Profiles", lambda _: store)
    store.cache_editor([dict(id="first", label="First", efforts=["medium"]),
                        dict(id="second", label="Second", efforts=["low", "medium", "high"])])
    monkeypatch.setattr(vscode_copilot, "Profiles", lambda _: store)
    page = open_page(env, "#/p/demo/chat")
    try:
        page.wait_for("document.querySelector('#chat-tool option[value=copilot]')")
        page.eval("""const tool=document.querySelector('#chat-tool'); tool.value='copilot';
            tool.dispatchEvent(new Event('change'));""")
        page.wait_for("document.querySelector('#chat-model')?.textContent.includes('Second')")
        page.eval("""document.querySelector('#chat-settings-toggle').click();
            const model=document.querySelector('#chat-model');
            model.value=[...model.options].find(o=>o.textContent.includes('Second')).value;
            model.dispatchEvent(new Event('change'));""")
        page.wait_for("document.querySelector('#chat-effort option[value=high]')")
        page.eval("""const effort=document.querySelector('#chat-effort');effort.value='high';
            effort.dispatchEvent(new Event('change'));""")
        page.wait_for("document.querySelector('#chat-effort').value==='high'")
        page.eval("location.reload()")
        page.wait_for("document.querySelector('.chat-settings strong')?.textContent.includes('Second')")
        assert page.eval("return document.querySelector('#chat-effort').value") == "high"
        assert store.state()["profiles"] == []
    finally:
        page.eval("localStorage.removeItem('ccc_chat_model_v1:demo')")
        page.close()


def test_chat_cache_read_breakdown_opens_with_metered_calls(env):
    from ccc_mcp.adapters.usage import ClaudeUsage

    bg = env["bg"]
    bg.authorize_project_web("demo", "demo")
    chat = bg.create_chat("demo", "claude")["id"]
    meter = ClaudeUsage()
    for index, read in enumerate((9100, 8900, 1200, 8300)):
        meter.feed({"type": "assistant", "message": {"id": str(index), "usage": {
            "input_tokens": 10000 - read, "cache_read_input_tokens": read}}})
    meter.feed({"type": "result", "usage": {"input_tokens": 12500, "cache_read_input_tokens": 27500, "output_tokens": 500}})
    bg._record_chat_usage(bg._chat("demo", chat), "turn-1", meter, 0, .1)
    page = open_page(env, f"#/p/demo/chat/{chat}")
    try:
        page.wait_for("document.querySelector('.is-usage .cache-trace summary')")
        lines = page.eval("""const block=document.querySelector('.is-usage .cache-trace');
            block.querySelector('summary').click();
            return block.open && [...block.querySelectorAll('li')].map(li=>li.innerText);""")
        assert len(lines) == 4 and "91%" in lines[0]
        assert "下降" in lines[2] and "12%" in lines[2] and "89%" in lines[2]
        assert "回穩" in lines[3] and "83%" in lines[3]
    finally:
        page.close()
