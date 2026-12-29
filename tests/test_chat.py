"""The chat page: one message is one turn of the person's CLI, which works in the project right away. What it
changed is written back to ccc-mcp's records. The CLIs here are scripts that print the JSON streams the real
ones print and edit a file in the folder they run in."""

import json
import os
import stat
import subprocess
import sys
import time

import pytest
from starlette.testclient import TestClient

from ccc_mcp.core.chat import parse_event
from ccc_mcp.interfaces.web import create_app
from ccc_mcp.service import CCCMCP

TOKEN = "chat-token"

CHAT_CLI = r'''#!{python}
import json, os, sys, time
argv = sys.argv[1:]
if argv[:2] in (["login", "status"], ["auth", "status"]):
    sys.exit(0)
if "--version" in argv:
    print("fake 1.0"); sys.exit(0)
if "--help" in argv:
    print("--json"); sys.exit(0)
prompt = sys.stdin.read()
if "--input-format" in argv and json.loads(prompt).get("type") == "control_request":
    print(json.dumps(dict(type="control_response", response=dict(subtype="success", response=dict(models=[])))))
    sys.exit(0)
said = prompt.split("The person says:\n")[-1].strip()
with open(os.environ["CHAT_LOG"], "a") as log:
    log.write(json.dumps({{"tool": os.path.basename(sys.argv[0]), "argv": argv, "prompt": prompt, "cwd": os.getcwd()}}) + "\n")
def say(item): print(json.dumps(item), flush=True)
if said.startswith("slow"):
    time.sleep(30)
if "write" in said:
    open("made_by_chat.py", "w").write("VALUE = 1\n")
if "rewrite" in said:
    open("made_by_chat.py", "w").write("VALUE = 2\n")
if os.path.basename(sys.argv[0]) == "gemini":
    cfg=json.load(open(os.path.join(os.environ["GEMINI_CLI_HOME"],".gemini","settings.json")))
    assert "mcp_ccc-mcp_mark_deferred_solved" in cfg["tools"]["core"]
    assert "mcp_ccc-mcp_dispatch_agent" not in cfg["tools"]["core"]
    assert "mark_deferred_solved" in cfg["mcpServers"]["ccc-mcp"]["includeTools"]
    assert "dispatch_agent" not in cfg["mcpServers"]["ccc-mcp"]["includeTools"]
    say(dict(type="init",session_id="gemini-9"))
    say(dict(type="tool_use",tool_name="run_shell_command",parameters=dict(command="ls")))
    say(dict(type="message",role="assistant",content="Gemini did: "+said,delta=True))
    say(dict(type="result",status="success",stats=dict(input_tokens=51,output_tokens=5,cached=7,total_tokens=56)))
elif os.path.basename(sys.argv[0]) == "codex":
    if said.startswith("helper") and any(a.startswith("mcp_servers.broken.") for a in argv):
        print("Error: required MCP servers failed to initialize: broken: connection closed", file=sys.stderr)
        sys.exit(1)
    say({{"type": "thread.started", "thread_id": "thread-1"}})
    if said.startswith("fail"):
        say({{"type": "turn.failed", "error": {{"message": "You've hit your usage limit."}}}}); sys.exit(1)
    say({{"type": "item.started", "item": {{"type": "command_execution", "command": "ls"}}}})
    say({{"type": "item.completed", "item": {{"type": "command_execution", "aggregated_output": "app.py", "exit_code": 0}}}})
    say({{"type": "item.completed", "item": {{"type": "agent_message", "text": "Done: " + said}}}})
    usage = {{"input_tokens": 31, "cached_input_tokens": 10, "output_tokens": 2}} if said.startswith("Create a slide deck") else {{}}
    say({{"type": "turn.completed", "usage": usage}})
else:
    say({{"type": "system", "subtype": "init", "session_id": "session-9"}})
    say({{"type": "assistant", "message": {{"content": [{{"type": "tool_use", "name": "Bash", "input": {{"command": "ls"}}}}]}}}})
    say({{"type": "user", "message": {{"content": [{{"type": "tool_result", "content": "app.py"}}]}}}})
    say({{"type": "assistant", "message": {{"content": [{{"type": "text", "text": "Claude did: " + said}}]}}}})
    if said.startswith("limits"):
        say({{"type": "rate_limit_event", "rate_limit_info": {{"status": "allowed", "resetsAt": 4000000000, "rateLimitType": "five_hour"}}}})
    say({{"type": "result", "subtype": "success", "result": "Claude did: " + said, "session_id": "session-9"}})
'''


def install_chat_cli(tmp_path, monkeypatch, *, gemini=False):
    if os.name == "nt":
        pytest.skip("the scripted CLIs are POSIX scripts")
    folder = tmp_path / "chat-bin"
    folder.mkdir()
    for name in (("gemini",) if gemini else ("codex", "claude")):
        script = folder / name
        script.write_text(CHAT_CLI.format(python=sys.executable), encoding="utf-8")
        script.chmod(script.stat().st_mode | stat.S_IXUSR)
    log = tmp_path / "chat.log"
    log.write_text("")
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("CHAT_LOG", str(log))
    return lambda: [json.loads(line) for line in log.read_text().splitlines() if line.strip()]


def git_repo(path):
    path.mkdir()
    (path / "app.py").write_text("VALUE = 0\n", encoding="utf-8")
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=T", "-c", "user.email=t@example.invalid",
                                                  "commit", "-q", "-m", "init"]):
        subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)


@pytest.fixture
def client(tmp_path, human):
    app = create_app(tmp_path / "home", token=TOKEN)
    git_repo(tmp_path / "repo")
    test_client = TestClient(app, headers={"X-CCC-UI-Token": TOKEN})
    assert test_client.post("/api/projects/add", json={"path": str(tmp_path / "repo"), "id": "demo"}).status_code == 200
    return test_client


BASE = "/api/projects/demo/chats"


def new_chat(client, tool="codex", **extra):
    made = client.post(BASE, json={"tool": tool, **extra})
    assert made.status_code == 200, made.text
    return made.json()["id"]


def say(client, chat, text, timeout=40):
    sent = client.post(f"{BASE}/{chat}/messages", json={"text": text})
    assert sent.status_code == 200, sent.text
    deadline = time.time() + timeout
    while True:
        seen = client.get(f"{BASE}/{chat}").json()
        if not seen["running"]:
            return seen
        assert time.time() < deadline, seen
        time.sleep(0.2)


def kinds(chat, turn=None):
    turn = turn or chat["turns"][-1]["id"]
    return [(e["kind"], e["text"]) for e in chat["events"] if e["turn_id"] == turn]


@pytest.mark.parametrize("tool, session, answer", [
    ("gemini", "gemini-9", "Gemini did: write the file"),
    ("codex", "thread-1", "Done: write the file"), ("claude", "session-9", "Claude did: write the file")])
def test_a_message_is_worked_on_at_once_and_the_next_one_continues_the_same_session(
        client, tmp_path, monkeypatch, tool, session, answer):
    calls = install_chat_cli(tmp_path, monkeypatch, gemini=tool == "gemini")
    client.app.state.bridge.authorize_project_local("demo")
    chat = new_chat(client, tool)
    first = say(client, chat, "write the file")
    assert first["turns"][-1]["status"] == "DONE", first
    seen = kinds(first)
    assert seen[0] == ("user", "write the file") and ("command", "$ ls") in seen and ("text", answer) in seen
    assert [k for k, _ in seen].count("text") == 1, seen
    assert first["turns"][-1]["files"] == ["made_by_chat.py"] and (tmp_path / "repo" / "made_by_chat.py").exists()
    assert first["session_id"] == session and first["title"] == "write the file"
    second = say(client, chat, "and now?")
    assert second["turns"][-1]["files"] == []
    one, two = calls()
    assert one["cwd"] == str((tmp_path / "repo").resolve())
    assert "not a workflow" in one["prompt"] and 'project id is "demo"' in one["prompt"]
    assert two["prompt"].strip() == "and now?"                              # told once per session
    assert session in two["argv"] and ("resume" in two["argv"] if tool == "codex" else "--resume" in two["argv"])
    joined = " ".join(one["argv"])
    if tool == "gemini":
        assert "ccc-mcp" in joined and "--effort" not in joined
        assert client.get("/api/agent-usage").json()["gemini"]["last_tokens"] == 56
        return
    assert "ccc-mcp" in joined and "mark_deferred_solved" in joined and "dispatch_agent" not in joined
    if tool == "codex":
        assert "--sandbox workspace-write" in joined and 'sandbox_mode="workspace-write"' in " ".join(two["argv"])
        assert "danger" not in joined
    else:
        assert "--dangerously-skip-permissions" not in one["argv"] and "Bash(ccc-mcp:*)" in joined


def test_what_a_chat_changed_is_written_back_for_other_work(client, tmp_path, monkeypatch):
    install_chat_cli(tmp_path, monkeypatch)
    bridge = client.app.state.bridge
    bridge.authorize_project_local("demo")
    goal = bridge.create_goal("demo", "Something the chat helps with")["id"]
    before = bridge.latest("demo")
    chat = new_chat(client, goal_id=goal)
    say(client, chat, "just answer")                                          # no change, nothing recorded
    assert bridge.latest("demo")["version"] == before["version"]
    done = say(client, chat, "write the file")
    latest = bridge.latest("demo")
    assert latest["version"] == before["version"] + 1
    changes = latest["snapshot"]["workspace_changes"]
    assert [(c["path"], c["edit_id"]) for c in changes] == [("made_by_chat.py", done["turns"][-1]["id"])]
    path = f".memowagon/chats/{chat}/CHAT.md"
    assert path in [ref["path"] for ref in latest["snapshot"]["source_document_refs"]]
    document = (tmp_path / "repo" / path).read_text(encoding="utf-8") if (tmp_path / "repo" / path).exists() else \
        bridge.store.one("SELECT content FROM artifacts WHERE path=?", (path,))["content"]
    assert "write the file" in document and "made_by_chat.py" in document and "Done: write the file" in document
    assert bridge.store.one("SELECT 1 FROM goal_events WHERE goal_id=? AND kind='goal_chat_note'", (goal,))


def test_a_chat_needs_write_access_and_never_works_beside_a_running_task(client, tmp_path, monkeypatch):
    calls = install_chat_cli(tmp_path, monkeypatch)
    bridge = client.app.state.bridge
    chat = new_chat(client)
    refused = client.post(f"{BASE}/{chat}/messages", json={"text": "write"})
    assert refused.status_code == 400 and "write access" in refused.text, refused.text
    bridge.authorize_project_local("demo")
    monkeypatch.setattr(type(bridge), "_chat_writer", lambda *args: {
        "reason": "A task is working in this project right now.", "work_id": "TASK-0001"})
    assert client.post(f"{BASE}/{chat}/messages", json={"text": "write"}).status_code == 400
    assert client.get("/api/projects/demo/chat-options").json()["busy"].startswith("A task is working")
    assert calls() == []
    for bad in ({"tool": "chatgpt"}, {"tool": "codex", "goal_id": "GOAL-9999"}, {"tool": "codex", "extra": 1}):
        assert client.post(BASE, json=bad).status_code == 400, bad
    anonymous = TestClient(client.app)
    assert anonymous.post(f"{BASE}/{chat}/messages", json={"text": "write"}).status_code == 401


def test_a_turn_can_be_stopped_and_a_failure_says_why(client, tmp_path, monkeypatch):
    install_chat_cli(tmp_path, monkeypatch)
    client.app.state.bridge.authorize_project_local("demo")
    chat = new_chat(client)
    assert client.post(f"{BASE}/{chat}/messages", json={"text": "slow please"}).status_code == 200
    assert client.post(f"{BASE}/{chat}/messages", json={"text": "another"}).status_code == 400   # one at a time
    assert client.post(f"{BASE}/{chat}", json={"tool": "claude"}).status_code == 400
    assert client.post(f"{BASE}/{chat}/stop", json={}).status_code == 200
    deadline = time.time() + 20
    while client.get(f"{BASE}/{chat}").json()["running"]:
        assert time.time() < deadline
        time.sleep(0.2)
    assert client.get(f"{BASE}/{chat}").json()["turns"][-1]["status"] == "STOPPED"
    failed = say(client, chat, "fail now")
    assert failed["turns"][-1]["status"] == "FAILED" and "usage limit" in failed["turns"][-1]["error"], failed
    changed = client.post(f"{BASE}/{chat}", json={"tool": "claude"}).json()
    assert changed["tool"] == "claude" and changed["session_id"] is None


def test_unknown_lines_of_a_stream_are_ignored():
    for tool in ("codex", "claude"):
        for line in ("not json", "[1]", '{"type": "something.new"}', '{"type": "assistant", "message": 3}'):
            assert parse_event(tool, line) == (None, []), (tool, line)


def test_removing_a_project_removes_its_chats(client, tmp_path, monkeypatch, human):
    install_chat_cli(tmp_path, monkeypatch)
    bridge = client.app.state.bridge
    bridge.authorize_project_local("demo")
    chat = new_chat(client)
    say(client, chat, "hello")
    info = client.get("/api/projects/demo/remove-preview")
    assert info.status_code == 200, info.text
    removed = client.post("/api/projects/demo/remove", json={"confirm": info.json()["challenge"]})
    assert removed.status_code == 200, removed.text
    assert bridge.store.all("SELECT 1 FROM chats") == [] and bridge.store.all("SELECT 1 FROM chat_events") == []


def make_skill(folder, name, body="Always answer in rhymes."):
    (folder / name).mkdir(parents=True)
    (folder / name / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: What {name} does\n---\n\n{body}\n", encoding="utf-8")


def test_a_message_starting_with_slash_calls_a_skill(client, tmp_path, monkeypatch):
    calls = install_chat_cli(tmp_path, monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path / "home-of-the-person"))
    make_skill(tmp_path / "home-of-the-person" / ".claude" / "skills", "rhyme")
    make_skill(tmp_path / "repo" / ".claude" / "skills", "house-style", "Use tabs.")
    bridge = client.app.state.bridge
    bridge.authorize_project_local("demo")
    listed = client.get("/api/projects/demo/chat-options").json()["skills"]
    assert [(s["name"], s["source"]) for s in listed] == [("house-style", "Project"), ("rhyme", "Claude Code")], listed
    chat = new_chat(client, "claude")
    done = say(client, chat, "/rhyme tell me about app.py")
    assert done["turns"][-1]["status"] == "DONE", done
    assert ("tool", "skill rhyme (Claude Code)") in kinds(done) and ("user", "/rhyme tell me about app.py") in kinds(done)
    sent = calls()[-1]
    assert "Always answer in rhymes." in sent["prompt"] and "Their request: tell me about app.py" in sent["prompt"]
    folder = sent["argv"][sent["argv"].index("--add-dir") + 1]
    assert folder.endswith("/.claude/skills/rhyme")
    unknown = client.post(f"{BASE}/{chat}/messages", json={"text": "/nothing here"})
    assert unknown.status_code == 400 and "No skill named /nothing" in unknown.text
    plain = say(client, chat, "/Users/me/file.txt is a path, not a command")
    assert plain["turns"][-1]["status"] == "DONE" and "--add-dir" not in calls()[-1]["argv"], plain


def rows(client, table, chat):
    column = "id" if table == "chats" else "chat_id"
    return client.app.state.bridge.store.one(f"SELECT COUNT(*) AS n FROM {table} WHERE {column}=?", (chat,))["n"]


def test_a_chat_can_be_deleted_with_what_was_said_and_the_others_stay(client, tmp_path, monkeypatch):
    install_chat_cli(tmp_path, monkeypatch)
    client.app.state.bridge.authorize_project_local("demo")
    gone, kept = new_chat(client), new_chat(client)
    say(client, gone, "hello")
    say(client, kept, "hello too")
    versions = client.app.state.bridge.latest("demo")["version"]

    answered = client.post(f"{BASE}/{gone}/delete", json={})

    assert answered.status_code == 200, answered.text
    assert [item["id"] for item in client.get(BASE).json()] == [kept]
    assert client.get(f"{BASE}/{gone}").status_code >= 400
    for table in ("chats", "chat_turns", "chat_events"):
        assert rows(client, table, gone) == 0 and rows(client, table, kept) > 0, table
    # what the chat changed in the project stays on the shared record
    assert client.app.state.bridge.latest("demo")["version"] == versions
    assert client.post(f"{BASE}/{gone}/delete", json={}).status_code >= 400


def test_a_chat_still_answering_is_not_deleted(client, tmp_path, monkeypatch):
    install_chat_cli(tmp_path, monkeypatch)
    client.app.state.bridge.authorize_project_local("demo")
    chat = new_chat(client)
    client.app.state.bridge.send_chat_message("demo", chat, "still going", spawn=False)

    refused = client.post(f"{BASE}/{chat}/delete", json={})

    assert refused.status_code >= 400 and "Stop" in refused.json()["error"], refused.text
    assert rows(client, "chats", chat) == 1


def test_each_reply_shows_what_it_used_and_the_page_knows_what_is_left(client, tmp_path, monkeypatch):
    install_chat_cli(tmp_path, monkeypatch)
    client.app.state.bridge.authorize_project_local("demo")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    folder = tmp_path / "codex-home" / "sessions" / "2030" / "01" / "01"
    folder.mkdir(parents=True)
    record = {"timestamp": "2099-01-01T00:00:00Z", "type": "event_msg", "payload": {
        "type": "token_count",
        "info": {"total_token_usage": {"input_tokens": 500, "cached_input_tokens": 100, "output_tokens": 30},
                 "last_token_usage": {"input_tokens": 500, "output_tokens": 30}, "model_context_window": 1000},
        "rate_limits": {"primary": {"used_percent": 25.0, "window_minutes": 300, "resets_at": 4_000_000_000}}}}
    (folder / "rollout-2099-01-01T00-00-00-thread-1.jsonl").write_text(json.dumps(record) + "\n")
    chat = new_chat(client)

    say(client, chat, "hello")

    seen = client.get(f"{BASE}/{chat}").json()
    (used,) = [json.loads(item["text"]) for item in seen["events"] if item["kind"] == "usage"]
    assert used["turn"] == {"input": 500, "cached": 100, "output": 30}
    assert used["context"] == {"used": 530, "window": 1000}
    options = client.get("/api/projects/demo/chat-options").json()
    assert options["usage"]["codex"]["windows"][0]["used_percent"] == 25


def test_what_claude_says_about_its_limit_is_kept_for_the_page(client, tmp_path, monkeypatch):
    install_chat_cli(tmp_path, monkeypatch)
    client.app.state.bridge.authorize_project_local("demo")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "no-codex"))
    chat = new_chat(client, "claude")

    say(client, chat, "limits please")

    options = client.get("/api/projects/demo/chat-options").json()
    (window,) = options["usage"]["claude"]["windows"]
    assert window["kind"] == "five_hour" and window["status"] == "allowed" and window["used_percent"] is None
    assert options["usage"]["codex"] is None


def test_a_second_message_that_changes_files_is_recorded_too_and_the_turn_still_finishes(client, tmp_path, monkeypatch):
    """The chat's record is one document that grows: the second turn used to fail on writing it again, after
    the AI had already done the work."""
    install_chat_cli(tmp_path, monkeypatch)
    bridge = client.app.state.bridge
    bridge.authorize_project_local("demo")
    chat = new_chat(client, "claude")
    first = say(client, chat, "write the file")
    second = say(client, chat, "rewrite the file")
    assert first["turns"][-1]["status"] == "DONE" and second["turns"][-1]["status"] == "DONE", second["turns"]
    assert second["turns"][-1]["files"] == ["made_by_chat.py"]
    document = bridge.store.one("SELECT content FROM artifacts WHERE path LIKE ?", (f"%/chats/{chat}/CHAT.md",))["content"]
    assert "write the file" in document and "rewrite the file" in document


def test_a_helper_tool_that_cannot_start_is_left_out_once_and_the_person_is_told(client, tmp_path, monkeypatch):
    calls = install_chat_cli(tmp_path, monkeypatch)
    bridge = client.app.state.bridge
    bridge.authorize_project_local("demo")
    helper = tmp_path / "helper"
    helper.write_text("#!/bin/sh\n")
    # written to the database: the turn runs in a worker process of its own
    bridge._save_settings("demo", {**bridge.get_project_settings("demo"), "mcp_servers": {
        "broken": {"command": str(helper), "args": [], "allowed_tools": ["look"]}}})
    done = say(client, new_chat(client), "helper please")
    assert done["turns"][-1]["status"] == "DONE", done
    assert any("broken" in text and "啟動失敗" in text for _, text in kinds(done))
    first, second = calls()
    assert "ccc-mcp" in " ".join(second["argv"]) and not any("mcp_servers.broken." in a for a in second["argv"])


@pytest.mark.parametrize("tool", ["claude", "codex"])
def test_chat_uses_only_current_visual_guide_and_respects_slash_choice(client, tmp_path, monkeypatch, tool):
    calls = install_chat_cli(tmp_path, monkeypatch)
    bridge = client.app.state.bridge
    bridge.authorize_project_local("demo")
    make_skill(bridge.home / "skills", "ppt-master", "DECK-GUIDE")
    make_skill(bridge.home / "skills", "impeccable", "UI-GUIDE")
    chat = new_chat(client, tool)
    reply = dict(kinds(say(client, chat, "Create a slide deck")))
    assert json.loads(reply["visual"])["included"] == ["ppt-master"]
    assert "guide_roots" not in reply["visual"]
    if tool == "codex":
        assert json.loads(reply["usage"])["turn"] == {"input": 31, "cached": 10, "output": 2}
    prompt = calls()[-1]["prompt"]
    assert "DECK-GUIDE" in prompt and "UI-GUIDE" not in prompt and "VISUAL_SLIDES:" in prompt
    assert "--add-dir" not in calls()[-1]["argv"]
    assert "mcp_servers.ccc-mcp." not in " ".join(calls()[-1]["argv"])
    assert "assigned externally" not in prompt
    say(client, chat, "Fix the backend API")
    assert "DECK-GUIDE" not in calls()[-1]["prompt"]
    assert "ccc-mcp" in " ".join(calls()[-1]["argv"])
    say(client, chat, "Create a slide deck. 外部驗收程式會檢查排版。")
    assert "headless renderer" in calls()[-1]["prompt"]
    reply = dict(kinds(say(client, chat, "/impeccable Create a slide deck. 只由外部驗收程式檢查排版。")))
    assert "assigned externally" in calls()[-1]["prompt"]
    assert json.loads(reply["visual"])["included"] == ["impeccable"]
    prompt = calls()[-1]["prompt"]
    assert "DECK-GUIDE" not in prompt and "UI-GUIDE" in prompt


@pytest.mark.parametrize("tool", ["claude", "codex"])
def test_local_first_job_avoids_empty_history_but_preserves_explicit_requests(client, tmp_path, monkeypatch, tool):
    calls = install_chat_cli(tmp_path, monkeypatch)
    client.app.state.bridge.authorize_project_local("demo")
    say(client, new_chat(client, tool), "離線修正命令列工具")
    first = calls()[-1]
    assert "get_work_overview" not in first["prompt"] and "mark_deferred_solved" not in " ".join(first["argv"])
    say(client, new_chat(client, tool), "離線修正 SQLite，不讀專案外的指引。原紀錄不變，資料變動及結果紀錄要同一交易完成。")
    assert "mark_deferred_solved" not in " ".join(calls()[-1]["argv"])
    say(client, new_chat(client, tool), "離線查看專案設定")
    last = calls()[-1]
    assert "get_work_overview" in last["prompt"] and "mark_deferred_solved" in " ".join(last["argv"])


def test_new_medium_gets_operator_guide_without_format_registration(client, tmp_path, monkeypatch):
    calls = install_chat_cli(tmp_path, monkeypatch)
    bridge = client.app.state.bridge
    bridge.authorize_project_local("demo")
    folder = bridge.home / "skills" / "new-medium"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        "---\nname: new-medium\ntriggers: 星圖儀, planetarium\n---\nKEEP-THE-METHOD", encoding="utf-8")
    make_skill(bridge.home / "skills", "unrelated", "NOT-RELEVANT")
    chat = new_chat(client)
    reply = dict(kinds(say(client, chat, "為星圖儀製作一份觀測表")))
    first = calls()[-1]["prompt"]
    assert "KEEP-THE-METHOD" in first and "NOT-RELEVANT" not in first
    assert "who will use" in first and first.count("為星圖儀製作一份觀測表") == 1
    assert json.loads(reply["visual"])["nonvisual"] is True
    say(client, chat, "不要使用 Skill，為星圖儀撰寫說明")
    assert "KEEP-THE-METHOD" not in calls()[-1]["prompt"]


@pytest.mark.parametrize("tool", ["claude", "codex"])
def test_unchanged_guide_reused_only_in_the_same_session(client, tmp_path, monkeypatch, tool):
    calls = install_chat_cli(tmp_path, monkeypatch)
    bridge = client.app.state.bridge
    bridge.authorize_project_local("demo")
    folder = bridge.home / "skills"
    make_skill(folder, "impeccable", "ORIGINAL-BODY")
    chat = new_chat(client, tool)
    ask = "設計網頁，外部驗收程式會統一檢查實際畫面。"
    say(client, chat, ask)
    first = calls()[-1]["prompt"]
    assert "ORIGINAL-BODY" in first and "assigned externally" in first
    again = dict(kinds(say(client, chat, ask)))
    proof = json.loads(again["visual"])
    assert proof["included"] == [] and proof["reused_guides"] == ["impeccable"]
    assert "ORIGINAL-BODY" not in calls()[-1]["prompt"]
    (folder / "impeccable" / "SKILL.md").write_text("UPDATED-BODY", encoding="utf-8")
    say(client, chat, ask)
    assert "UPDATED-BODY" in calls()[-1]["prompt"]
    say(client, new_chat(client, tool), ask)
    assert "UPDATED-BODY" in calls()[-1]["prompt"]


def test_chat_reuse_depends_on_the_requested_sections(client, tmp_path, monkeypatch):
    calls = install_chat_cli(tmp_path, monkeypatch)
    bridge = client.app.state.bridge
    bridge.authorize_project_local("demo")
    body = ("# Manual\n## Workflow\nKEEP-METHOD\n### Additional steps\nKEEP-STEP\n"
            "## Cartography\nMAP-METHOD\n## Catalog\n" + ("unrelated appendix\n" * 1100))
    make_skill(bridge.home / "skills", "impeccable", body)
    chat = new_chat(client, "codex")
    ask = "Design a website"
    proof = json.loads(dict(kinds(say(client, chat, ask)))["visual"])
    assert proof["excerpts"] == ["impeccable"]
    assert "KEEP-STEP" in calls()[-1]["prompt"] and "MAP-METHOD" not in calls()[-1]["prompt"]
    say(client, chat, ask + " for cartography")
    assert "MAP-METHOD" in calls()[-1]["prompt"] and "unrelated appendix" not in calls()[-1]["prompt"]
    proof = json.loads(dict(kinds(say(client, chat, ask + " for cartography")))["visual"])
    assert proof["reused_guides"] == ["impeccable"] and not proof.get("excerpts")
    say(client, chat, "/impeccable " + ask)
    assert "unrelated appendix" in calls()[-1]["prompt"]


@pytest.mark.parametrize("tool", ["claude", "codex"])
def test_chat_only_resends_changed_parts_of_a_multi_guide_request(client, tmp_path, monkeypatch, tool):
    calls = install_chat_cli(tmp_path, monkeypatch)
    bridge = client.app.state.bridge
    bridge.authorize_project_local("demo")
    folder = bridge.home / "skills"
    make_skill(folder, "impeccable", "SITE-METHOD")
    make_skill(folder, "ppt-master", "DECK-METHOD")
    chat = new_chat(client, tool)
    say(client, chat, "設計網頁")
    assert "SITE-METHOD" in calls()[-1]["prompt"]
    proof = json.loads(dict(kinds(say(client, chat, "設計網頁並製作簡報")))["visual"])
    assert proof["included"] == ["ppt-master"] and proof["reused_guides"] == ["impeccable"]
    assert "SITE-METHOD" not in calls()[-1]["prompt"] and "DECK-METHOD" in calls()[-1]["prompt"]
    (folder / "impeccable" / "SKILL.md").write_text("NEW-SITE-METHOD", encoding="utf-8")
    proof = json.loads(dict(kinds(say(client, chat, "設計網頁並製作簡報")))["visual"])
    assert proof["included"] == ["impeccable"] and proof["reused_guides"] == ["ppt-master"]
    assert "NEW-SITE-METHOD" in calls()[-1]["prompt"] and "DECK-METHOD" not in calls()[-1]["prompt"]


def test_standalone_edit_keeps_boundaries_and_explicit_project_context(client, tmp_path, monkeypatch):
    calls = install_chat_cli(tmp_path, monkeypatch)
    bridge = client.app.state.bridge
    bridge.authorize_project_local("demo")
    ask = "Fix the rounding error in totals.rb without internet. Preserve the public API."
    say(client, new_chat(client), ask)
    first = calls()[-1]["prompt"]
    assert first.count(ask) == 1 and "edit call" in first and "get_work_overview" not in first
    assert all(word in first for word in ("credentials", "approve", "deploy", "required checks"))
    say(client, new_chat(client), ask + " Read the project history first.")
    assert "get_work_overview" in calls()[-1]["prompt"]


def test_native_visual_index_is_not_claimed_as_a_loaded_guide(client, tmp_path, monkeypatch):
    calls = install_chat_cli(tmp_path, monkeypatch)
    client.app.state.bridge.authorize_project_local("demo")
    monkeypatch.setenv("HOME", str(tmp_path / "native"))
    folder = tmp_path / "native" / ".agents" / "skills"
    body = "# Manual\n## Workflow\n## Example\n" + "specimen " * 1400 + "\n## Checklist\n"
    make_skill(folder, "ppt-master", body)
    chat = new_chat(client)
    for n in range(2):
        proof = json.loads(dict(kinds(say(client, chat, "Create a slide deck")))["visual"])
        sent = calls()[-1]
        assert 'approval_policy="never"' in sent["argv"][sent["argv"].index("exec"):]
        assert any("workspace-write" in flag for flag in sent["argv"])
        assert proof["guide_indexes"] == ["ppt-master"]
        assert not proof["included"] and not proof.get("reused_guides") and not proof.get("excerpts")
        assert "specimen" not in sent["prompt"]
        assert ("Headings:" in sent["prompt"]) == (n == 0)
    path = folder / "ppt-master" / "SKILL.md"
    path.write_text(body.replace("specimen", "revision"), encoding="utf-8")
    say(client, chat, "Create a slide deck")
    assert "Headings:" in calls()[-1]["prompt"]
    say(client, chat, "Create a slide deck using ppt-master")
    assert "revision" in calls()[-1]["prompt"]


def test_project_skill_path_keeps_the_brief_without_a_second_manual(client, tmp_path, monkeypatch):
    calls = install_chat_cli(tmp_path, monkeypatch)
    client.app.state.bridge.authorize_project_local("demo")
    monkeypatch.setenv("HOME", str(tmp_path / "native"))
    folder = tmp_path / "native" / ".agents" / "skills"
    make_skill(folder, "ppt-master", "GLOBAL-METHOD")
    for path in (".agents/skills/ppt-master/SKILL.md", r".claude\skills\other\SKILL.md"):
        say(client, new_chat(client), "Create a slide deck using " + path)
        sent = calls()[-1]["prompt"]
        assert path in sent and "GLOBAL-METHOD" not in sent
        assert "Visual delivery:" in sent and "Local executable hints" in sent
    say(client, new_chat(client), "Create a slide deck using ppt-master")
    assert "GLOBAL-METHOD" in calls()[-1]["prompt"]


def test_chat_to_task_to_goal_keeps_decisions_and_blocks_duplicate_dispatch(client, monkeypatch, tmp_path):
    calls = install_chat_cli(tmp_path, monkeypatch)
    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    hub.save_workflow("demo", ["RD"], name="One", select=True)
    monkeypatch.setattr(hub, "_flow_start", lambda *args: None)
    chat = new_chat(client)
    first = say(client, chat, "Keep existing data and make a CSV report")
    url = f"{BASE}/{chat}"
    body = {"mode": "task", "text": "Do it", "after": first["events"][-1]["seq"]}
    sent = client.post(url + "/work", json=body)
    assert sent.status_code == 200, sent.text
    task = sent.json()["id"]
    assert "Keep existing data" in hub.task("demo", task)["requirement"]
    assert client.post(url + "/work", json=body).status_code == 400
    assert len(hub.list_tasks("demo")) == 1
    assert not client.get(f"{BASE}/{new_chat(client)}").json()["work"]
    current = client.get(url).json()
    assert current["events"][-1]["kind"] == "work" and current["work"][task]["state"]
    assert len([c for c in calls() if c["prompt"]]) == 1
    old = hub.start_goal_work

    def no_provider(*args, **kwargs):
        assert kwargs["auto_plan"]
        return old(*args, **{**kwargs, "auto_plan": False})

    monkeypatch.setattr(hub, "start_goal_work", no_provider)
    result = client.post(url + "/work", json={"mode": "goal", "text": "Extend it in stages",
                                             "after": current["events"][-1]["seq"]})
    assert result.status_code == 200, result.text
    goal = result.json()["id"]
    saved = hub.goal_role_settings("demo", hub.get_goal("demo", goal), preflight=False)
    assert saved["planner"]["provider"] == "codex"
    assert saved["roles"]["RD"]["provider"] == "codex"
    requirement = hub.get_goal("demo", goal)["requirement"]
    assert task in requirement and "Keep existing data" in requirement
    assert client.get(url).json()["work"][goal]["state"] == "DRAFT"
    say(client, chat, "What is the status?")
    prompts = [call["prompt"] for call in calls() if call["argv"] != ["debug", "models"]]
    assert goal in prompts[-1] and len(prompts) == 2


def test_related_history_follows_new_chats_and_tasks_only_in_project(client, tmp_path, monkeypatch):
    log = install_chat_cli(tmp_path, monkeypatch)
    b = client.app.state.bridge
    b.authorize_project_local("demo")
    first = new_chat(client)
    say(client, first, "保留 invoice_export.py 的舊欄位")
    say(client, first, "不要修改影片配樂")
    second = new_chat(client, "claude")
    chat = say(client, second, "檢查 invoice_export.py")
    assert any(e["kind"] == "memory" and first in e["text"] for e in chat["events"])
    assert "舊欄位" in log()[-1]["prompt"] and "配樂" not in log()[-1]["prompt"]
    task = b.create_task("demo", "改善 invoice_export.py 效能")["id"]
    matches = b.build_handoff("demo", "SA", task)["content"]["project_references"]["matches"]
    assert [m["source"] for m in matches] == [first]
    assert "project_references" not in b.get_context("demo", query="render landscape")["content"]
    git_repo(tmp_path / "other")
    assert client.post("/api/projects/add", json={"path": str(tmp_path / "other"), "id": "other"}).is_success
    assert "project_references" not in b.get_context("other", query="invoice_export.py")["content"]


def test_continue_claims_only_the_waiting_chat_task(client, monkeypatch):
    # Reproduce pre-upgrade rows created without a local team binding.
    original = CCCMCP.start_project_request
    monkeypatch.setattr(CCCMCP, "start_project_request",
                        lambda self, *a, **kw: original(self, *a, **{**kw, "chat_team": None}))
    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    hub.configure_workflow("demo", "standard")
    hub.configure_role("demo", "SA", "chatgpt")
    monkeypatch.setattr(hub, "_tool_installed", lambda *args: True)
    monkeypatch.setattr(hub, "spawn_worker", lambda *args: None)
    url = f"{BASE}/{new_chat(client)}"
    result = client.post(url + "/work", json={"mode": "task", "text": "Add CSV export", "after": 0})
    assert result.status_code == 200, result.text
    key = result.json()["id"]
    page = client.get(url).json()
    assert page["work"][key]["waiting"]
    data = {"text": "繼續", "mode": "continue", "after": page["events"][-1]["seq"], "work_id": key}
    assert client.post(url + "/work", json={**data, "work_id": "TASK-9999"}).status_code == 400
    result = client.post(url + "/work", json=data)
    assert result.status_code == 200, result.text
    assert result.json() == {"id": key}
    assert client.post(url + "/work", json=data).status_code == 400
    assert len(hub.list_tasks("demo")) == 1
    rows = hub.store.all("SELECT agent,status FROM agent_executions WHERE task_id=? ORDER BY created", (key,))
    assert len(rows) == 2 and rows[0]["status"] == "CANCELLED" and rows[1]["agent"] == "codex"
    assert not client.get(url).json()["work"][key]["waiting"]
    from ccc_mcp.core.chat_work import latest_work
    assert json.loads(latest_work(hub, "demo", hub._chat("demo", url.split("/")[-1])))["request"] == "Add CSV export"


def test_chat_handoff_preserves_completed_analysis_and_project_boundaries(client, tmp_path, monkeypatch):
    # Reproduce pre-upgrade rows created without a local team binding.
    original = CCCMCP.start_project_request
    monkeypatch.setattr(CCCMCP, "start_project_request",
                        lambda self, *a, **kw: original(self, *a, **{**kw, "chat_team": None}))
    from test_task_handoff import pending_patch, report

    hub = client.app.state.bridge
    monkeypatch.setattr(hub, "_tool_installed", lambda *_: True)
    monkeypatch.setattr(hub, "spawn_worker", lambda *args: None)
    git_repo(tmp_path / "other")
    assert client.post("/api/projects/add", json={"path": str(tmp_path / "other"), "id": "other"}).is_success

    def start(project):
        hub.authorize_project_local(project)
        hub.configure_workflow(project, "standard")
        for role in ("SA", "SD", "RD", "REVIEW"):
            hub.configure_role(project, role, "chatgpt")
        chat = hub.create_chat(project, "codex")["id"]
        url = f"/api/projects/{project}/chats/{chat}"
        result = client.post(url + "/work", json={"mode": "task", "text": "Add CSV export", "after": 0})
        assert result.is_success
        return url, result.json()["id"]

    def steps(project):
        return hub.store.all("SELECT id,role,status,agent FROM agent_executions WHERE project_id=? ORDER BY created",
                             (project,))

    _, other_key = start("other")
    other = steps("other")
    url, key = start("demo")
    assert other_key == key
    first = steps("demo")[0]["id"]
    hub.submit_agent_report("demo", first, report(context_updates=["SA analysis"]))
    if len(steps("demo")) == 1:
        hub.advance_project("demo", pending_patch(hub, first), "Approved export")
    before = steps("demo")
    assert [s["role"] for s in before] == ["SA", "SD"]
    data = {"mode": "continue", "text": "Continue", "work_id": key, "after": client.get(url).json()["events"][-1]["seq"]}
    assert not client.post(url.replace("/demo/", "/other/") + "/work", json=data).is_success
    hub.pause_task("demo", key)
    assert client.post(url + "/work", json=data).json()["view_only"]
    assert steps("demo") == before
    hub.resume_task("demo", key)
    assert client.post(url + "/work", json=data).json() == {"id": key}
    analysis, waiting, resumed = steps("demo")
    assert analysis == before[0] and analysis["status"] == "SUCCEEDED"
    assert waiting["status"] == "CANCELLED"
    assert (resumed["role"], resumed["agent"], resumed["status"]) == ("SD", "codex", "QUEUED")
    assert steps("other") == other


def test_chat_keeps_following_a_worker_or_host_test_during_pm_review(client, monkeypatch):
    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    chat = new_chat(client)
    monkeypatch.setattr(hub, "_tool_installed", lambda *_: True)
    monkeypatch.setattr(hub, "spawn_worker", lambda *args: None)
    url = f"{BASE}/{chat}"
    key = client.post(url + "/work", json={"mode": "task", "text": "Fix search", "after": 0}).json()["id"]
    hub.store.execute("UPDATE tasks SET state='AWAITING_PM_REVIEW' WHERE project_id='demo' AND id=?", (key,))

    def card():
        return client.get(url).json()["work"][key]

    working = card()
    assert working["worker"] and working["active"] and not working["issues"]
    hub.store.execute("UPDATE agent_executions SET status='SUCCEEDED' WHERE project_id='demo' AND task_id=?", (key,))
    with monkeypatch.context() as transition:
        transition.setattr(hub, "_worker_still_settling", lambda _: True)
        handing_over = card()
        assert handing_over["active"] and handing_over["handoff"] == "HANDING_OVER"
    with monkeypatch.context() as transition:
        control = hub.task_control("demo", key)
        transition.setattr(hub, "task_control", lambda *args: {**control, "host_test_running": 1})
        testing = card()
        assert testing["active"] and testing["testing"] and not testing["issues"]
    stopped = card()
    assert not stopped["active"] and stopped["issues"]


def test_cancelled_analysis_does_not_block_the_next_chat_task(client, monkeypatch):
    from test_task_handoff import report

    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    hub.configure_workflow("demo", "full")
    monkeypatch.setattr(hub, "_tool_installed", lambda *_: True)
    monkeypatch.setattr(hub, "spawn_worker", lambda *args: None)

    def analyze(text):
        url = f"{BASE}/{new_chat(client)}/work"
        key = client.post(url, json={"mode": "task", "text": text, "after": 0}).json()["id"]
        execution = hub.store.one("SELECT id FROM agent_executions WHERE task_id=? AND role='SA'", (key,))["id"]
        hub.finish_execution(execution, report=report(document=text))
        return key, execution

    old, previous = analyze("Add a download button")
    assert hub.context_sync_status("demo")["needs_pm_refinement"]
    hub.cancel_task("demo", old)
    task, current = analyze("Fix the search form")
    assert hub.auto_advance_low_risk(current)["advanced"]
    assert hub.task("demo", old)["state"] == "CANCELLED"
    assert hub.store.one("SELECT result FROM agent_executions WHERE id=?", (previous,))["result"]
    steps = hub.store.all("SELECT role,package FROM agent_executions WHERE task_id=? ORDER BY created", (task,))
    assert [step["role"] for step in steps] == ["SA", "SD"]
    for step in steps:
        assert not json.loads(step["package"])["content"]["shared_context"]["agent_results"]
    # Once work went beyond analysis, cancellation must not discard the review gate.
    designer = hub.store.one("SELECT id FROM agent_executions WHERE task_id=? AND role='SD'", (task,))
    hub.finish_execution(designer["id"], report=report(document="Design the form"))
    hub.cancel_task("demo", task)
    assert [r["execution_id"] for r in hub.context_sync_status("demo")["pending_reports"]] == [designer["id"]]


@pytest.mark.parametrize("use_roles", [True, False])
def test_project_chat_task_pins_local_models_and_advances_saved_analysis(client, monkeypatch, use_roles):
    from test_task_handoff import report

    from ccc_mcp.infra.errors import BridgeError

    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    hub.configure_workflow("demo", "full")
    hub.configure_role("demo", "SA", "claude")
    hub.configure_role("demo", "SD", "chatgpt")
    monkeypatch.setattr(hub, "_tool_installed", lambda *_: True)
    monkeypatch.setattr(hub, "spawn_worker", lambda *args: None)
    url = f"{BASE}/{new_chat(client, model='chat-model', effort='high')}"
    body = {"mode": "task", "text": "Add CSV export", "after": 0}
    if use_roles:
        body["use_roles"] = True
    result = client.post(url + "/work", json=body)
    assert result.is_success, result.text
    key = result.json()["id"]
    flow = hub._task_flow("demo", key)
    assert flow["project_chat"]
    for step in flow["steps"]:
        runtime = hub._task_agent_settings("demo", key, step["role"])
        assert runtime["provider"] != "chatgpt"
        if not use_roles or step["role"] == "SD":
            assert (runtime["provider"], runtime["model"], runtime["effort"]) == ("codex", "chat-model", "high")
    with pytest.raises(BridgeError):
        hub.change_task_tool("demo", key, "SD", "chatgpt")
    first = hub.store.one("SELECT * FROM agent_executions WHERE task_id=?", (key,))
    assert first["agent"] == ("claude" if use_roles else "codex")
    hub.finish_execution(first["id"], report=report(document="Build the CSV export"))
    advanced = hub.auto_advance_low_risk(first["id"])
    assert advanced["advanced"], advanced
    next_step = hub.store.one("SELECT * FROM agent_executions WHERE role='SD' AND task_id=?", (key,))
    assert next_step["agent"] == "codex" and next_step["status"] == "QUEUED"
    assert hub.get_project_settings("demo")["roles"]["SD"]["provider"] == "chatgpt"


def test_saved_chat_analysis_before_upgrade_continues_without_an_external_pm(client, monkeypatch):
    from test_task_handoff import report

    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    hub.configure_workflow("demo", "full")
    hub.configure_role("demo", "SA", "claude")
    hub.configure_role("demo", "SD", "chatgpt")
    monkeypatch.setattr(hub, "_tool_installed", lambda *_: True)
    monkeypatch.setattr(hub, "spawn_worker", lambda *args: None)
    url = f"{BASE}/{new_chat(client)}"
    with monkeypatch.context() as old:
        old.setattr("ccc_mcp.core.chat_work.pin_local_steps", lambda *args: None)
        task = client.post(url + "/work", json={"mode": "task", "text": "Add CSV export", "after": 0}).json()["id"]
    first = hub.store.one("SELECT id FROM agent_executions WHERE task_id=?", (task,))["id"]
    hub.finish_execution(first, report=report(document="Build a CSV file"))
    assert not hub.auto_advance_low_risk(first)["advanced"]
    page = client.get(url).json()
    assert page["work"][task]["review"]
    body = {"mode": "continue", "work_id": task, "text": "繼續", "after": page["events"][-1]["seq"]}
    result = client.post(url + "/work", json=body)
    assert result.json() == {"id": task}, result.text
    rows = hub.store.all("SELECT role,agent FROM agent_executions WHERE task_id=? ORDER BY created", (task,))
    assert rows == [{"role": "SA", "agent": "claude"}, {"role": "SD", "agent": "codex"}]


def test_codex_project_chat_defaults_online_for_new_and_resumed_turns_and_prevents_replay(client, tmp_path, monkeypatch):
    calls = install_chat_cli(tmp_path, monkeypatch)
    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    monkeypatch.setattr(hub, "spawn_chat_worker", hub.run_chat_turn)
    chat = new_chat(client)
    url = f"{BASE}/{chat}"
    post = url + "/messages"
    assert client.post(post, json={"text": "check", "network": "false"}).status_code >= 400
    assert client.post(post, json={"text": "check", "network": None}).status_code >= 400
    assert client.post(post, json={"text": "fetch"}).status_code == 200
    turn = say(client, chat, "check again")["turns"][-1]["id"]
    error = "curl: (6) Could not resolve host: example.org"
    hub._add_chat_event("demo", chat, turn, "text", error)
    hub._add_chat_event("demo", chat, turn, "output", error + "\n(exit 0)")
    assert not client.get(url).json()["network_block"]
    hub._add_chat_event("demo", chat, turn, "command", f"$ echo '{error}' | head")
    hub._add_chat_event("demo", chat, turn, "output", error + "\n(exit 0)")
    assert not client.get(url).json()["network_block"]
    hub._add_chat_event("demo", chat, turn, "command", "$ curl https://example.org 2>&1 | head")
    hub._add_chat_event("demo", chat, turn, "output", error + "\n(exit 0)")
    assert client.get(url).json()["network_block"] == "network"
    body = {"text": "continue", "continue_turn": turn}
    assert client.post(post, json=dict(body, network=False)).status_code >= 400
    assert client.post(post, json=body).status_code == 200
    resumed = client.get(url).json()["turns"][-1]
    assert resumed["network_access"] == "continue"
    hub._add_chat_event("demo", chat, resumed["id"], "output", error)
    assert not client.get(url).json()["network_block"]
    assert client.post(post, json=body).status_code >= 400
    say(client, chat, "check files")
    first, second, retry, last = calls()
    for item in (first, second, retry, last):
        assert "sandbox_workspace_write.network_access=true" in item["argv"]
        assert "workspace-write" in " ".join(item["argv"])
    assert "thread-1" in retry["argv"] and "Reuse valid results" in retry["prompt"]
    # A single failing command still qualifies without any shell pipeline.
    final_turn = client.get(url).json()["turns"][-1]["id"]
    hub._add_chat_event("demo", chat, final_turn, "output", error + "\n(exit 6)")
    assert client.get(url).json()["network_block"] == "network"
    hub._add_chat_event("demo", chat, final_turn, "output", "Download complete\n(exit 0)")
    assert not client.get(url).json()["network_block"]


def test_edit_chat_replaces_tail_resets_session_and_updates_shared_document(client, tmp_path, monkeypatch):
    calls = install_chat_cli(tmp_path, monkeypatch)
    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    monkeypatch.setattr(hub, "spawn_chat_worker", hub.run_chat_turn)
    chat = new_chat(client)
    url = f"{BASE}/{chat}"
    say(client, chat, "write the file KEEP-FIRST")
    say(client, chat, "rewrite the file DROP-SECOND")
    before = say(client, chat, "DROP-THIRD")
    old = before["turns"][1]["id"]
    edit = {"turn": old, "after": before["events"][-1]["seq"]}
    post = url + "/messages"
    for bad in [dict(edit, after=0), dict(edit, turn="unknown"), {}, "bad"]:
        assert client.post(post, json={"text": "new", "edit": bad}).status_code == 400
    assert client.post(post, json={"text": "  ", "edit": edit}).status_code == 400
    assert client.get(url).json()["events"] == before["events"]
    sent = client.post(post, json={"text": "REPLACED", "edit": edit})
    assert sent.status_code == 200, sent.text
    after = client.get(url).json()
    assert [e["text"] for e in after["events"] if e["kind"] == "user"] == ["write the file KEEP-FIRST", "REPLACED"]
    assert len(after["turns"]) == 2 and after["turns"][-1]["status"] == "DONE"
    assert "DROP-" not in str(after)
    assert "resume" not in calls()[-1]["argv"]
    assert "KEEP-FIRST" in calls()[-1]["prompt"] and "DROP-" not in calls()[-1]["prompt"]
    assert not hub.store.one("SELECT 1 FROM chat_turns WHERE id=?", (old,))
    path = f".memowagon/chats/{chat}/CHAT.md"
    doc = hub.store.one("SELECT content,sha256 FROM artifacts WHERE path=?", (path,))
    assert "KEEP-FIRST" in doc["content"] and "DROP-" not in doc["content"]
    assert doc["content"] == (tmp_path / "repo" / path).read_text(encoding="utf-8")
    assert {"path": path, "sha256": doc["sha256"]} in hub.latest("demo")["snapshot"]["source_document_refs"]
    assert (tmp_path / "repo" / "made_by_chat.py").read_text() == "VALUE = 2\n"
    assert client.post(post, json={"text": "again", "edit": edit}).status_code == 400
    assert len(calls()) == 4


def test_edit_chat_retains_original_attachment_discards_later_copies_and_guards_other_chats(client, tmp_path, monkeypatch):
    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda tool: True))
    monkeypatch.setattr(CCCMCP, "spawn_chat_worker", lambda *args: None)
    chat, other = new_chat(client), new_chat(client)
    for target, name in [(other, "other"), (chat, "original"), (chat, "later")]:
        source = tmp_path / (name + ".txt")
        source.write_text(name)
        attachment = hub.add_chat_attachment("demo", source.name, source)
        sent = hub.send_chat_message("demo", target, name, spawn=False, attachments=[attachment["id"]])
        hub._finish_chat_turn("demo", target, sent["turns"][-1]["id"], "DONE")
    url = f"{BASE}/{chat}/messages"
    before = hub.get_chat("demo", chat)
    edit = {"turn": before["turns"][0]["id"], "after": before["events"][-1]["seq"]}
    foreign = hub.get_chat("demo", other)["turns"][0]["id"]
    assert client.post(url, json={"text": "new", "edit": dict(edit, turn=foreign)}).status_code == 400
    result = client.post(url, json={"text": "new title", "edit": edit}).json()
    assert len(result["turns"]) == 1 and result["title"] == "new title"
    assert result["turns"][0]["network_access"] == "enabled"
    assert hub.get_chat("demo", other)["title"] == "other"
    assert [p.read_text() for p in (hub._attach_root() / chat).iterdir()] == ["original"]
    assert [e["kind"] for e in result["events"]] == ["user", "attachment"]
    current = {"turn": result["turns"][0]["id"], "after": result["events"][-1]["seq"]}
    assert client.post(url, json={"text": "busy", "edit": current}).status_code == 400


def test_edit_chat_rejects_a_stale_tab_and_never_restarts_linked_work(client, monkeypatch):
    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda tool: True))
    monkeypatch.setattr(CCCMCP, "spawn_chat_worker", lambda *args: None)
    chat = new_chat(client)
    msg = hub.send_chat_message("demo", chat, "before work", spawn=False)
    first = msg["turns"][0]["id"]
    hub._finish_chat_turn("demo", chat, first, "DONE")
    url = f"{BASE}/{chat}/messages"
    goal = hub.create_goal("demo", "Keep the plan")["id"]
    turn = hub.send_chat_message("demo", chat, "plan", spawn=False)["turns"][-1]["id"]
    hub._add_chat_event("demo", chat, turn, "work", goal)
    hub._finish_chat_turn("demo", chat, turn, "DONE")
    last = hub.get_chat("demo", chat)["events"][-1]["seq"]
    for target, seq in [(first, msg["events"][-1]["seq"]), (turn, last)]:
        invalid = {"text": "new", "edit": {"turn": target, "after": seq}}
        assert client.post(url, json=invalid).status_code == 400
    assert len(hub.get_chat("demo", chat)["turns"]) == 2
    result = client.post(url, json={"text": "new", "edit": {"turn": first, "after": last}}).json()
    assert len(result["turns"]) == 1 and not any(e["kind"] == "work" for e in result["events"])
    assert hub.get_goal("demo", goal)["id"] == goal


def test_rename_chat_keeps_native_session_and_survives_editing_first_message(client, monkeypatch):
    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda tool: True))
    monkeypatch.setattr(CCCMCP, "spawn_chat_worker", lambda *args: None)
    chat = new_chat(client)
    url = f"{BASE}/{chat}"
    sent = hub.send_chat_message("demo", chat, "Original prompt", spawn=False)
    hub.store.execute("UPDATE chats SET session_id='original-session' WHERE id=?", (chat,))
    for bad in [{"title": " "}, {"title": 7}, {"title": "name", "tool": "claude"}]:
        assert client.post(url + "/rename", json=bad).status_code == 400
    assert client.post(url + "/rename", json={"title": "Sales   reports"}).status_code == 200
    current = client.get(url).json()
    assert current["title"] == "Sales reports" and current["session_id"] == "original-session"
    assert current["events"] == sent["events"] and current["running"]
    turn = sent["turns"][0]["id"]
    hub._finish_chat_turn("demo", chat, turn, "DONE")
    result = client.post(url + "/messages", json={
        "text": "New prompt", "edit": {"turn": turn, "after": sent["events"][-1]["seq"]}})
    assert result.json()["title"] == "Sales reports" and result.json()["session_id"] is None


def test_chat_file_links_use_named_folders_or_unique_outputs_of_this_chat(client, tmp_path, monkeypatch):
    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: True))
    root = tmp_path / "repo"
    for folder in ("references", "other", ".private"):
        (root / folder).mkdir()
        for name in ("Guide-1.5.pdf", "test.key", "報告.xlsx"):
            (root / folder / name).write_bytes(b"data")
    shown = []
    monkeypatch.setattr("ccc_mcp.interfaces.screenshots.reveal", shown.append)

    def answer(chat, chunks, files):
        turn = hub.send_chat_message("demo", chat, "Make a report", spawn=False)["turns"][-1]["id"]
        for chunk in chunks:
            hub._add_chat_event("demo", chat, turn, "text", chunk)
        hub._finish_chat_turn("demo", chat, turn, "DONE", files=files)
        return lambda name: client.post(f"{BASE}/{chat}/file", json={"turn": turn, "path": name, "action": "reveal"})

    chat = new_chat(client)
    answer(new_chat(client), ["Other"], ["other/報告.xlsx"])
    link = answer(chat, ["佐證 PDF（`references/`）\n- `Guide-1.", "5.pdf`\n- `test.key`\n- `mistake/報告.xlsx`"], [])
    assert link("Guide-1.5.pdf").status_code == 200
    assert shown == [root / "references" / "Guide-1.5.pdf"]
    for name in ("test.key", "mistake/報告.xlsx", "references/Guide-1.5.pdf"):
        assert link(name).status_code == 400
    assert answer(chat, ["`.private/` `Guide-1.5.pdf`"], [])("Guide-1.5.pdf").status_code == 400
    assert answer(chat, ["`報告.xlsx`"], [])("報告.xlsx").status_code == 400
    answer(chat, ["Created"], ["references/報告.xlsx"])
    link = answer(chat, ["[下載](報告.xlsx)"], [])
    assert link("報告.xlsx").status_code == 200
    assert shown[-1] == root / "references" / "報告.xlsx"
    answer(chat, ["Created"], ["other/報告.xlsx"])
    assert link("報告.xlsx").status_code == 400
    ambiguous = answer(chat, ["`references/` `other/` `Guide-1.5.pdf`"], [])
    assert ambiguous("Guide-1.5.pdf").status_code == 400
    assert len(shown) == 2


def test_chat_file_tickets_are_single_use_scoped_and_rechecked(client, tmp_path, monkeypatch):
    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: True))
    chat = new_chat(client)
    turn = hub.send_chat_message("demo", chat, "Make a report", spawn=False)["turns"][-1]["id"]
    root = tmp_path / "repo"
    target = root / "報表 copy.tar"
    target.write_bytes(b"test data")
    (root / ".env").write_text("private")
    (root / "test.key").write_text("private")
    (tmp_path / "outside").write_text("private")
    bad = ["../outside", "%2e%2e/outside", str(tmp_path / "outside"), ".git/config", ".env", "test.key", "gone.png"]
    encoded = "./報表%20copy.tar"
    hub._add_chat_event("demo", chat, turn, "text", "\n".join([encoded, str(target), *bad]))
    hub._finish_chat_turn("demo", chat, turn, "DONE", files=["app.py"])
    url = f"{BASE}/{chat}/file"
    body = {"action": "download", "path": encoded, "turn": turn}
    assert TestClient(client.app).post(url, json=body).status_code == 401
    assert client.post(f"{BASE}/{new_chat(client)}/file", json=body).status_code == 400
    for path in [*bad, "app.py"]:
        assert client.post(url, json=dict(body, path=path)).status_code == 400
    assert client.post(url, json=dict(body, path="app.py", turn=None)).status_code == 200
    ticket = client.post(url, json=body).json()
    download = TestClient(client.app)
    response = download.post("/chat-download", data=ticket)
    assert response.content == target.read_bytes()
    assert response.headers["content-disposition"].startswith("attachment; filename*=UTF-8''")
    assert "%20copy.tar" in response.headers["content-disposition"]
    assert response.headers["cache-control"] == "no-store"
    assert download.post("/chat-download", data=ticket).status_code == 403
    ticket = client.post(url, json=dict(body, path=str(target))).json()
    entries = client.app.state.chat_downloads
    key = ticket["ticket"]
    entries[key] = (0, *entries[key][1:])
    assert download.post("/chat-download", data=ticket).status_code == 403
    ticket = client.post(url, json=body).json()
    target.write_bytes(b"replaced file")
    assert download.post("/chat-download", data=ticket).status_code == 409
    target.unlink()
    try:
        target.symlink_to(tmp_path / "outside")
    except OSError:
        if os.name != "nt":
            raise
    else:
        assert client.post(url, json=body).status_code == 400


def test_chat_goal_choices_follow_cancellation_without_losing_the_conversation(client):
    bridge = client.app.state.bridge
    bridge.authorize_project_local("demo")
    goal = bridge.create_goal("demo", "Prepare the export")["id"]
    url = "/api/projects/demo/chat-options"
    assert [item["id"] for item in client.get(url).json()["goals"]] == [goal]
    chat = new_chat(client, goal_id=goal)
    bridge.cancel_goal("demo", goal)
    assert client.get(url).json()["goals"] == []
    assert client.get(f"{BASE}/{chat}").json()["goal_id"] is None
    assert client.post(BASE, json={"tool": "codex", "goal_id": goal}).status_code == 400


def test_chat_does_not_read_unchanged_large_exports_but_hashes_real_changes(client, tmp_path, monkeypatch):
    import hashlib
    from pathlib import Path

    hub = client.app.state.bridge
    root = tmp_path / "repo"
    bundle = root / "large.tar"
    with bundle.open("wb") as stream:
        stream.truncate(9 * 1024 * 1024)
    original_open = Path.open
    reads = []

    def watched(path, *args, **kwargs):
        if path == bundle and args and args[0] == "rb":
            reads.append(path)
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", watched)
    before = hub._chat_snapshot(root, lambda: None)
    assert hub._chat_snapshot(root, lambda: None, before) == before
    assert not reads
    with bundle.open("ab") as stream:
        stream.write(b"!")
    after = hub._chat_snapshot(root, lambda: None, before)
    assert reads == [bundle]
    assert after["large.tar"] == hashlib.sha256(bundle.read_bytes()).hexdigest()


def test_stopping_a_chat_skips_large_file_hashes_and_preserves_the_source_edits(client, tmp_path, monkeypatch):
    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    monkeypatch.setattr(hub, "_tool_installed", lambda *_: True)
    chat = new_chat(client)
    turn = hub.send_chat_message("demo", chat, "Export", spawn=False)["turns"][0]["id"]

    def interrupted(_chat, _turn, root):
        (root / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
        with (root / "bundle.tar").open("wb") as stream:
            stream.truncate(9 * 1024 * 1024)
        hub.stop_chat("demo", chat)
        return "STOPPED", None, ""

    monkeypatch.setattr(hub, "_run_chat_cli", interrupted)
    hub.run_chat_turn(turn)
    saved = hub.get_chat("demo", chat)
    assert saved["turns"][0]["status"] == "STOPPED"
    assert saved["turns"][0]["files"] == ["app.py", "bundle.tar"]
    assert "large files" in saved["events"][-1]["text"]
    recorded = hub.latest("demo")["snapshot"]["workspace_changes"]
    assert [item["path"] for item in recorded] == ["app.py"]


@pytest.mark.parametrize("needs_revision", [False, True])
def test_local_analyst_requests_facts_and_resumes_once(client, monkeypatch, needs_revision):
    from test_task_handoff import report

    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    hub.configure_workflow("demo", "full")
    monkeypatch.setattr(hub, "_tool_installed", lambda *_: True)
    monkeypatch.setattr(hub, "spawn_worker", lambda *args: None)
    url = f"{BASE}/{new_chat(client)}"
    response = client.post(url + "/work", json=dict(mode="task", text="冬季新品（甲、乙，各附價格）",after=0))
    key = response.json()["id"]
    first = hub.store.one("SELECT * FROM agent_executions WHERE task_id=?", (key,))
    hub.finish_execution(first["id"], report={**report(), "summary":"售價與幣別尚待確認", "needs_revision": needs_revision})
    hub.auto_advance_low_risk(first["id"])
    assert hub.pending_flow_decision("demo", key)["question"]["items"] == "甲、乙"
    assert not hub.store.one("SELECT 1 FROM agent_executions WHERE role!='SA'")
    hub.resolve_flow_gate("demo", key, "proceed", "台幣 70、80 元")
    step = hub.store.one("SELECT * FROM agent_executions WHERE id!=?", (first["id"],))
    assert step["role"] == ("SA" if needs_revision else "SD")
    assert "台幣 70、80 元" in step["instruction"]
    assert not hub.pending_flow_decision("demo", key)



def test_standalone_detection_keeps_requests_for_project_records():
    from ccc_mcp.core.chat import needs_work_history

    assert not needs_work_history("離線修正資料庫，保留交易紀錄與原始記錄")
    for text in ("查詢資料庫修改前的紀錄", "離線讀取上次結果紀錄，設計資料表", "看之前的結果紀錄",
                 "先看專案紀錄再修改 SQLite", "讀取紀錄", "read project history offline"):
        assert needs_work_history(text)


def test_suggested_work_survives_restart_and_clarifications_without_write_tools(client, monkeypatch, tmp_path):
    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda tool: True))
    monkeypatch.setattr("ccc_mcp.adapters.agents.base.native_executable", lambda tool: tool)
    chat = new_chat(client, "claude", model="claude-haiku-5-5")

    def reply(prompt, answer, status="DONE"):
        turn = hub.send_chat_message("demo", chat, prompt, spawn=False)["turns"][-1]["id"]
        hub._add_chat_event("demo", chat, turn, "text", answer)
        hub._finish_chat_turn("demo", chat, turn, status)
        return turn

    first = reply("先規劃雲端與地端部署", "需要地端設定。\n[[ccc:goal]]")
    hub = CCCMCP(hub.home)
    saved = hub.get_chat("demo", chat)
    assert saved["suggestion"] == {"turn": first, "route": "goal"}
    assert saved["events"][-1]["text"] == "需要地端設定。"
    incomplete = {"proposal": first, "mode": "goal", "after": saved["events"][-1]["seq"]}
    assert client.post(f"{BASE}/{chat}/work", json=incomplete).status_code == 400
    assert not hub.get_chat("demo", new_chat(client))["suggestion"]
    second = reply("地端也是 都一樣", "已記下。")
    assert hub.store.one("SELECT discussion FROM chat_turns WHERE id=?", (second,))["discussion"] == "goal"
    args = hub.chat_command({**hub._chat("demo", chat), "discussion": True}, tmp_path, tmp_path / "out")
    assert set(args[args.index("--tools") + 1].split(",")) == {"Read", "Glob", "Grep"}
    assert not json.loads(args[args.index("--mcp-config") + 1])["mcpServers"]
    reply("還有嗎", "好。\n[[ccc:chat]]", "STOPPED")
    assert hub.get_chat("demo", chat)["suggestion"] == {"turn": second, "route": "goal"}
    assert client.post(f"{BASE}/{chat}/messages", json={"text": "好", "confirm_chat": first}).status_code == 400
    third = reply("縮小範圍", "只需一項修改。\n[[ccc:task]]")
    assert hub.get_chat("demo", chat)["suggestion"] == {"turn": third, "route": "task"}
    reply("取消規劃", "好的。\n[[ccc:chat]]")
    assert not CCCMCP(hub.home).get_chat("demo", chat)["suggestion"]
    assert not hub.list_goals("demo") and not hub.list_tasks("demo")


def test_old_failed_goal_offer_keeps_followup_read_only(client, monkeypatch):
    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda tool: True))
    chat = new_chat(client)
    turn = hub.send_chat_message("demo", chat, "請規劃", spawn=False)["turns"][0]["id"]
    hub._add_chat_event("demo", chat, turn, "text", "要用哪一種做法（直接改或建立 GOAL）？")
    hub._finish_chat_turn("demo", chat, turn, "DONE")
    hub.store.execute("UPDATE chat_turns SET next_mode=NULL WHERE id=?", (turn,))
    assert hub.get_chat("demo", chat)["suggestion"]["legacy"]
    nxt = hub.send_chat_message("demo", chat, "地端也是", spawn=False)["turns"][-1]["id"]
    assert hub.store.one("SELECT discussion FROM chat_turns WHERE id=?", (nxt,))["discussion"] == "goal"


def test_last_detail_waits_for_confirmation_and_dispatches_once_after_restart(client, monkeypatch):
    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda tool: True))
    chat = new_chat(client, "claude", model="claude-haiku-5-5")
    replies = iter(["地端呢？\n[[ccc:goal]]", "兩邊相同。\n[[ccc:goal-ready]]"])

    def answer(self, current, turn, root):
        assert turn["discussion"] == "goal"
        result = next(replies)
        self._add_chat_event("demo", chat, turn["id"], "text", result)
        return "DONE", None, result

    planned = []
    monkeypatch.setattr(CCCMCP, "_run_chat_cli", answer)
    monkeypatch.setattr(CCCMCP, "request_goal_plan", lambda self, project, goal: planned.append(goal))
    first = hub.send_chat_message("demo", chat, "請建立 Goal，雲端用 staging，先問我地端", smart=True, spawn=False)
    hub.run_chat_turn(first["turns"][-1]["id"])
    assert not planned and not hub.list_goals("demo")
    hub = CCCMCP(hub.home)
    turn = hub.send_chat_message("demo", chat, "地端也是 都一樣", smart=True, spawn=False)["turns"][-1]["id"]
    worker = CCCMCP(hub.home)
    worker.run_chat_turn(turn)
    again = CCCMCP(hub.home)
    assert not planned and not again.list_goals("demo")
    record = again.get_chat("demo", chat)
    assert record["suggestion"] == {"turn": turn, "route": "goal", "ready": True}
    url = f"{BASE}/{chat}/work"
    body = {"mode": "goal", "proposal": turn, "after": record["events"][-1]["seq"]}
    for changed in ({"mode": "task"}, {"proposal": "stale"}, {"after": 0}):
        assert client.post(url, json={**body, **changed}).status_code == 400
    assert not planned
    assert client.post(url, json=body).is_success
    item, = again.list_goals("demo")
    assert planned == [item["id"]]
    saved = again.get_goal("demo", item["id"])
    assert "地端也是" in saved["requirement"] and "staging" in saved["requirement"]
    assert "[[ccc:" not in saved["requirement"]
    assert again.goal_role_settings("demo", saved, preflight=False)["planner"]["model"] == "claude-haiku-5-5"
    record = again.get_chat("demo", chat)
    assert not record["suggestion"] and len(record["turns"]) == 2
    assert kinds(record)[-1] == ("work", item["id"])
    assert client.post(url, json=body).status_code == 400
    assert len(again.list_goals("demo")) == len(planned) == 1


@pytest.mark.parametrize("request_text,detail,smart", [
    ("請建立 Goal，先問我地端", "先不要規劃", True),
    ("請建立 Goal，先問我地端", "地端也一樣", False),
    ("只討論分階段工作", "地端也一樣", True),
    ("請問如何建立 Goal？", "地端也一樣", True),
])
def test_route_tag_alone_cannot_authorize_planning(client, monkeypatch, request_text, detail, smart):
    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda tool: True))
    chat = new_chat(client)
    one = hub.send_chat_message("demo", chat, request_text, smart=True, spawn=False)["turns"][-1]["id"]
    hub._add_chat_event("demo", chat, one, "text", "補充資料？\n[[ccc:goal]]")
    hub._finish_chat_turn("demo", chat, one, "DONE")
    two = hub.send_chat_message("demo", chat, detail, smart=smart, spawn=False)["turns"][-1]["id"]
    monkeypatch.setattr(hub, "_run_chat_cli", lambda *args: ("DONE", None, "ok\n[[ccc:goal-ready]]"))
    monkeypatch.setattr(hub, "start_goal_work", lambda *args, **kw: pytest.fail("unexpected work"))
    hub.run_chat_turn(two)
    assert not hub.list_goals("demo")


def test_single_task_proposal_needs_current_confirmation_and_no_extra_message(client, monkeypatch):
    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    hub.save_workflow("demo", ["RD"], name="One", select=True)
    monkeypatch.setattr(hub, "_tool_installed", lambda *_: True)
    monkeypatch.setattr(hub, "_flow_start", lambda *args: None)
    chat = new_chat(client)
    target = f"{BASE}/{chat}/work"
    proposals = []
    for prompt in ("新增清單篩選", "保留現有排序"):
        turn = hub.send_chat_message("demo", chat, prompt, smart=True, spawn=False)["turns"][-1]["id"]
        hub._add_chat_event("demo", chat, turn, "text", "只修改清單。\n[[ccc:task-ready]]")
        hub._finish_chat_turn("demo", chat, turn, "DONE")
        current = hub.get_chat("demo", chat)
        proposals.append({"mode": "task", "proposal": turn, "after": current["events"][-1]["seq"]})
    assert not hub.list_tasks("demo")
    assert client.post(target, json=proposals[0]).status_code == 400
    result = client.post(target, json=proposals[1])
    assert result.is_success, result.text
    task = hub.task("demo", result.json()["id"])
    assert "保留現有排序" in task["requirement"] and "新增清單篩選" in task["requirement"]
    assert client.post(target, json=proposals[1]).status_code == 400
    saved = hub.get_chat("demo", chat)
    assert not saved["suggestion"] and len(saved["turns"]) == 2
    assert len(hub.list_tasks("demo")) == 1 and not hub.list_goals("demo")


@pytest.mark.parametrize("from_chat", [True, False])
def test_single_task_requires_installed_skill_on_writer_only(client, monkeypatch, from_chat):
    from test_task_handoff import pending_patch, report
    from test_visual_routing import guide

    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    hub.configure_workflow("demo", "standard")
    for role in ("SA", "SD", "RD"):
        hub.configure_role("demo", role, "codex")
    monkeypatch.setattr(hub, "_tool_installed", lambda *_: True)
    monkeypatch.setattr(hub, "spawn_worker", lambda *args: None)
    if from_chat:
        url = f"{BASE}/{new_chat(client)}/work"
        body = {"mode": "task", "text": "Add CSV export", "after": 0}
    else:
        url = "/api/projects/demo/work/tasks"
        body = {"requirement": "Add CSV export"}
    for invalid in ["missing", "../escape", ["policy"]]:
        assert client.post(url, json={**body, "required_skill": invalid}).status_code == 400
    assert not hub.list_tasks("demo")
    text = "Check CSV headers.\n" * 500 + "Keep the final line."
    guide(hub.home / "skills", "ppt-master", text)
    result = client.post(url, json={**body, "required_skill": "ppt-master"})
    assert result.is_success, result.text
    key = hub.list_tasks("demo")[0]["id"]
    assert hub.get_task_status("demo", key)["brief"]["workflow"]["required_skill"] == "ppt-master"
    for role in ("SA", "SD", "RD"):
        row = hub.store.one("SELECT * FROM agent_executions WHERE task_id=? AND role=?", (key, role))
        assert row, role
        content = json.loads(row["package"])["content"]
        if role == "RD":
            assert [(s["id"], s["content"]) for s in content["available_skills"]] == [("ppt-master", text)]
            break
        assert not any(s["id"] == "ppt-master" for s in content["available_skills"])
        hub.finish_execution(row["id"], report=report(document="Build the CSV export"))
        if role == "SA" and not from_chat:
            hub.advance_project("demo", pending_patch(hub, row["id"]), "Approved plan")
            continue
        assert hub.auto_advance_low_risk(row["id"])["advanced"]


def test_offline_skill_keeps_body_and_history_when_needed(client, tmp_path, monkeypatch):
    calls = install_chat_cli(tmp_path, monkeypatch)
    client.app.state.bridge.authorize_project_local("demo")
    folder = tmp_path / "repo" / ".claude" / "skills"
    make_skill(folder, "short", "Keep the CLI compatible.")
    make_skill(folder, "evidence", "Read get_work_overview before editing.")
    for name, history in (("short", False), ("evidence", True)):
        chat = new_chat(client, "claude")
        say(client, chat, f"/{name} Fix validators.py offline.")
        first = calls()[-1]
        assert (folder / name / "SKILL.md").read_text(encoding="utf-8") in first["prompt"]
        assert ("ccc-mcp" in json.loads(first["argv"][first["argv"].index("--mcp-config") + 1])["mcpServers"]) == history


def test_named_file_work_uses_empty_project_fast_path_only_without_records(client, tmp_path, monkeypatch):
    calls = install_chat_cli(tmp_path, monkeypatch)
    bridge = client.app.state.bridge
    bridge.authorize_project_local("demo")

    def has_records():
        args = calls()[-1]["argv"]
        return "ccc-mcp" in json.loads(args[args.index("--mcp-config") + 1])["mcpServers"]

    chat = new_chat(client, "claude")
    say(client, chat, "修正 src/items.py 的庫存扣款")
    assert not has_records()
    say(client, chat, "更新 src/items.py 的註解")
    assert has_records()  # Native follow-ups retain access.
    for ask in ("讀取專案清單再更新 items.py", "Fix items.py using get_project_settings",
                "Check the project records before you edit items.py", "What is items.py for?"):
        say(client, new_chat(client, "claude"), ask)
        assert has_records()


def test_local_code_turn_keeps_tools_and_uses_fresh_references_only_once(client, tmp_path, monkeypatch):
    calls = install_chat_cli(tmp_path, monkeypatch)
    client.app.state.bridge.authorize_project_local("demo")
    (tmp_path / "repo" / "rates.py").write_text("RATES = {}\n", encoding="utf-8")
    chat = new_chat(client, "claude")
    ask = "Fix app.py and rates.py offline. Keep the published method signatures. Only use the last rate. 簡短說明。"
    say(client, chat, ask)
    turn = calls()[-1]
    assert "@app.py @rates.py" in turn["prompt"] and "At start:" not in turn["prompt"]
    assert ask in turn["prompt"] and "rates.py" not in " ".join(turn["argv"])
    assert turn["prompt"].count("Only use the last rate") == 1 and "one short sentence" in turn["prompt"]
    assert "implement and verify" in turn["prompt"] and "task-ready" not in turn["prompt"]
    assert "discarded candidate" in turn["prompt"] and "Scope evidence" not in turn["prompt"]
    assert "Bash,Read,Edit,Write,Glob,Grep" in turn["argv"]
    assert "credentials" in turn["prompt"] and "approve" in turn["prompt"]
    say(client, chat, "Explain the decision.")
    resumed = calls()[-1]
    assert "--resume" in resumed["argv"] and "--system-prompt" not in resumed["argv"]
    assert "@rates.py" not in resumed["prompt"] and "implement and verify" not in resumed["prompt"]


def test_local_code_turn_checks_conversion_before_storage_without_inventing_competition(client, tmp_path, monkeypatch):
    calls = install_chat_cli(tmp_path, monkeypatch)
    client.app.state.bridge.authorize_project_local("demo")
    (tmp_path / "repo" / "sensor.py").write_text("LEVEL = 0\n", encoding="utf-8")
    chat = new_chat(client, "claude")
    say(client, chat, "Fix app.py and sensor.py offline. Persist measurements in the existing format.")
    turn = calls()[-1]
    assert "narrower storage or conversion range" in " ".join(turn["argv"])
    assert "discarded candidate" not in turn["prompt"]


def test_fresh_authorized_code_skill_does_not_request_another_plan(client, tmp_path, monkeypatch):
    calls = install_chat_cli(tmp_path, monkeypatch)
    client.app.state.bridge.authorize_project_local("demo")
    monkeypatch.setenv("HOME", str(tmp_path / "home-of-the-person"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home-of-the-person"))
    folder = tmp_path / "home-of-the-person" / ".claude" / "skills"
    make_skill(folder, "short", "Keep the CLI compatible.")
    (tmp_path / "repo" / "tags.py").write_text("class Tag: pass", encoding="utf-8")
    for suffix, direct in (("", True), (" Plan first.", False), (" 先規劃，等我確認。", False)):
        chat = new_chat(client, "claude")
        say(client, chat, "/short Fix app.py and tags.py offline." + suffix)
        prompt = calls()[-1]["prompt"]
        assert "Keep the CLI compatible." in prompt
        assert ("implement and verify" in prompt) == direct
        assert ("goal-ready" in prompt) != direct


def test_supplied_rows_do_not_hide_other_record_requests():
    from ccc_mcp.core.chat import needs_work_history
    from ccc_mcp.core.code_brief import inline_record_scope

    for text in ("依下列庫存異動紀錄更新 stock.py\n1. 倉庫有五件\n2. 出貨兩件",
                 "以下為裝置檢測記錄：\r\n\r\n- 溫度過高\r\n- 已復原",
                 "附上本月訂單紀錄\n0001 已送達\n0002 處理中"):
        assert needs_work_history(text)
        assert not needs_work_history(text, supplied_list=True)
        assert inline_record_scope(text).splitlines()[1:] == text.splitlines()[1:]
        for extra in ("先查專案紀錄", "另外讀取上次的聊天記錄", "查詢 get_context", "再讀取紀錄"):
            assert needs_work_history(text + "\n" + extra, supplied_list=True)
    for text in ("依下列記錄修改資料。", "讀取以下專案的紀錄\n- 儲存庫",
                 "查詢以下交易紀錄\n- 收據", "先看下列之前的紀錄\n- 任務",
                 "下列請查詢最近紀錄\n1. 開發", "請讀取紀錄\n1. 改正"):
        assert needs_work_history(text, supplied_list=True)


def test_fresh_offline_attachments_preserve_original_data_and_history_access(client, tmp_path, monkeypatch):
    calls = install_chat_cli(tmp_path, monkeypatch)
    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    (tmp_path / "repo" / "validate.py").write_text("import app\n", encoding="utf-8")
    ask = "離線修改 app.py，依下列裝置紀錄找出峰值。跑 python3 validate.py。\n- 南 109\n- 北 39"

    def send(chat, text):
        say(client, chat, text)
        call = calls()[-1]
        args = call["argv"]
        assert text in call["prompt"] and "南 109" not in " ".join(args)
        return call, "ccc-mcp" in json.loads(args[args.index("--mcp-config") + 1])["mcpServers"]

    key = new_chat(client, "claude")
    first, records = send(key, ask)
    assert not records and "@app.py @validate.py" in first["prompt"]
    assert "--system-prompt" in first["argv"] and "Bash,Read,Edit,Write,Glob,Grep" in first["argv"]
    assert send(key, ask + "\n請沿用之前的決定。")[1]
    for extra in ("另查專案紀錄", "請讀取上次的對話", "先使用 get_context"):
        assert send(new_chat(client, "claude"), ask + "\n" + extra)[1]


def test_offline_list_and_skill_keep_source_checks_and_skill_dependencies(client, tmp_path, monkeypatch):
    calls = install_chat_cli(tmp_path, monkeypatch)
    client.app.state.bridge.authorize_project_local("demo")
    home = tmp_path / "user"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    skills = home / ".claude" / "skills"
    make_skill(skills, "units", "Preserve the output unit.")
    make_skill(skills, "contextual", "Read get_context to verify the unit.")
    (tmp_path / "repo" / "test_units.py").write_text("import app\n", encoding="utf-8")
    request = "離線修正 app.py。執行 python3 test_units.py，簡短回報。以下為換算紀錄：\n1. 英吋\n2. 公分"
    for name in ("units", "contextual"):
        key = new_chat(client, "claude")
        say(client, key, f"/{name} {request}")
        call = calls()[-1]
        args, prompt = call["argv"], call["prompt"]
        assert request in prompt and (skills / name / "SKILL.md").read_text(encoding="utf-8") in prompt
        assert "英吋" not in " ".join(args)
        servers = json.loads(args[args.index("--mcp-config") + 1])["mcpServers"]
        if name == "units":
            assert not servers and "@app.py @test_units.py" in prompt
            assert "one short sentence" in prompt and "no -I" in args[args.index("--system-prompt") + 1]
        else:
            assert "ccc-mcp" in servers and "--system-prompt" not in args


@pytest.mark.parametrize("tool", ["codex", "claude", "gemini"])
def test_parallel_questions_keep_an_independent_reader_and_one_writer(client, tmp_path, monkeypatch, tool):
    hub = client.app.state.bridge
    hub.authorize_project_local("demo")
    monkeypatch.setattr(CCCMCP, "_tool_installed", staticmethod(lambda provider: True))
    # Claude dispatches through the pool. Neither route should race the in-process
    # reader below or look for a native CLI in a separate process.
    dispatched = []
    monkeypatch.setattr(hub, "spawn_chat_worker", dispatched.append)
    monkeypatch.setattr(hub.chat_workers, "send", lambda owner, chat_id, turn_id: dispatched.append(turn_id))
    writer, reader, third = new_chat(client), new_chat(client, tool), new_chat(client)

    def send(key, **fields):
        return client.post(f"{BASE}/{key}/messages", json={"text": "Explain app.py", **fields})

    assert send(writer).status_code == 200
    assert send(writer, read_only=True).status_code == 400
    assert send(reader, read_only="yes").status_code == 400
    assert send(reader, read_only=True).status_code == 200
    assert send(third).status_code == 400
    assert send(third, read_only=True).status_code == 200
    assert hub._chat_writer("demo")["chat_id"] == writer
    turn = hub.get_chat("demo", reader)["turns"][-1]
    assert dispatched == [hub.get_chat("demo", key)["turns"][-1]["id"] for key in (writer, reader, third)]
    assert not turn["network_access"]
    assert hub.store.one("SELECT discussion FROM chat_turns WHERE id=?", (turn["id"],))["discussion"] == "parallel"

    command = hub.chat_command
    seen = []

    def reader_command(self, chat, root, last_message):
        args = command(chat, root, last_message)
        seen.append(args)
        assert not chat["servers"] and not chat["network_access"]
        (root / "app.py").write_text("VALUE = 1", encoding="utf-8")  # concurrent writer
        return [sys.executable, "-I", "-S", "-c", "import sys;sys.stdin.read()"]

    monkeypatch.setattr("ccc_mcp.adapters.agents.base.native_executable", lambda provider: provider)
    monkeypatch.setattr("ccc_mcp.adapters.agents.gemini.native_executable", lambda provider: provider)
    monkeypatch.setattr(CCCMCP, "chat_command", reader_command)

    def finish(self, process, *args, **kwargs):
        process.communicate(timeout=60 if os.name == "nt" else 10)
        assert process.returncode == 0
        return "DONE", None, "Explanation [[ccc:goal-ready]]"

    monkeypatch.setattr(CCCMCP, "_follow_chat", finish)
    monkeypatch.setattr(CCCMCP, "_chat_snapshot", lambda *args, **kwargs: pytest.fail("reader took a snapshot"))
    hub.run_chat_turn(turn["id"])
    result = hub.get_chat("demo", reader)
    assert seen, result["turns"][-1].get("error")
    flag, value = {"codex": ("--sandbox", "read-only"), "claude": ("--tools", "Read,Glob,Grep"),
                   "gemini": ("--approval-mode", "plan")}[tool]
    assert seen[0][seen[0].index(flag) + 1] == value
    assert not result["suggestion"]
    assert result["turns"][-1]["status"] == "DONE", result["turns"][-1].get("error")
    assert not result["turns"][-1]["files"]
    assert hub.get_chat("demo", writer)["running"]
    hub._finish_chat_turn("demo", writer, hub.get_chat("demo", writer)["turns"][-1]["id"], "DONE")
    assert hub._chat_writer("demo") is None
    assert send(reader).status_code == 200
