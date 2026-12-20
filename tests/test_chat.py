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

TOKEN = "chat-token"

CHAT_CLI = r'''#!{python}
import json, os, sys, time
argv = sys.argv[1:]
if "--version" in argv:
    print("fake 1.0"); sys.exit(0)
if "--help" in argv:
    print("--json"); sys.exit(0)
prompt = sys.stdin.read()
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
    path = f".ccc-mcp/chats/{chat}/CHAT.md"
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
    monkeypatch.setattr(type(bridge), "_chat_blocker", lambda *args: "A task is working in this project right now.")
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
