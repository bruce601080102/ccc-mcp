"""Explicit new-file delivery keeps authorization, change evidence and normal chat fallback."""
import io
import json
import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from ccc_mcp.adapters.usage import ClaudeUsage
from ccc_mcp.core.chat_document import CONFLICT, INCOMPLETE, NewDocument, candidate
from ccc_mcp.infra.errors import BridgeError


def test_creation_requires_an_explicit_unambiguous_new_project_file(tmp_path):
    access = dict(mode="read-write", authorization_id="grant")

    def can_offer(ask):
        return candidate(tmp_path, ask, "TURN-abcdef123456", access)

    assert can_offer("Write output.sql").path == "output.sql"
    assert can_offer("請建立 rates.json").path == "rates.json"
    for request in ("Create ../output.sql", "Write /etc/config.json", "Create credentials.json",
                    "Create .env.json", "Create a.json and b.json", "Write rates.json and run tests",
                    "Change app.py", "不要建立 rates.json", "寫一份 訂單data.json", "Create a.json?"):
        assert not can_offer(request)
    (tmp_path / "output.sql").write_text("keep")
    assert not can_offer("Write output.sql")
    (tmp_path / "CLAUDE.md").write_text("project rules")
    assert not can_offer("Write other.sql")


def test_incomplete_or_invalid_file_response_must_not_be_saved():
    proposal = NewDocument("data.json", "marker", "id")
    assert proposal.parse('marker\n{"x":0}\nmarker') == '{"x":0}\n'
    for text in ("marker\n{}","marker\n{\nmarker","other\n{}\nmarker","marker\n{}\nmarker\nignored",
                 "marker\n{}\nmarker\nmarker", "marker\n\nmarker"):
        with pytest.raises(BridgeError, match=INCOMPLETE):
            proposal.parse(text)


def test_cli_reports_only_known_nonnegative_counters():
    meter = ClaudeUsage()
    meter.feed(dict(type="result", duration_ms=0, duration_api_ms=-1, num_turns=True, other="raw"))
    assert meter.performance == {"duration_ms": 0}
    meter.feed(dict(type="result", duration_api_ms=9, num_turns=2))
    assert meter.performance == {"duration_api_ms": 9, "num_turns": 2}
    payload = dict(type="result", usage={"input_tokens": 5, "output_tokens": 15})
    meter.feed({**payload, "modelUsage": {"a": {"thinkingTokens": 3}, "b": {"thinkingTokens": 2}}})
    assert meter.performance == {"thinking_tokens": 5}
    assert meter.result(1)["turn"]["output"] == 15
    for bad in (None, True, -1, 16):
        meter.feed({**payload, "modelUsage": {"a": {"thinkingTokens": 3}, "b": {"thinkingTokens": bad}}})
        assert "thinking_tokens" not in meter.performance


@pytest.mark.parametrize("event", ["success", "ignored", "collision", "revoked", "different-grant", "cancel",
                                   "truncated", "tool", "normal", "race"])
def test_new_document_end_to_end(bridge, human, monkeypatch, event):
    from ccc_mcp.core import chat

    root = Path(bridge.project("demo")["root"])
    target = root / "colors.json"
    if event == "ignored":
        (root / ".gitignore").write_text("colors.json\n")
    bridge.authorize_project_local("demo")
    monkeypatch.setattr(bridge, "_tool_installed", lambda *_: True)
    monkeypatch.setattr("ccc_mcp.adapters.agents.base.native_executable", lambda name: name)
    key = bridge.create_chat("demo", "claude")["id"]
    turn = bridge.send_chat_message("demo", key, "請建立 colors.json，內容是空陣列。", spawn=False)["turns"][0]["id"]
    launch = chat.subprocess.Popen

    def start(argv, *args, **kwargs):
        if "--permission-mode" not in argv:
            return launch(argv, *args, **kwargs)
        request = kwargs["stdin"].read().decode()
        marker = re.search(r"\[\[file-[a-z0-9]+\]\]", request).group()
        assert "--model" not in argv or "claude" in argv[argv.index("--model") + 1]
        answer = "Asked for details" if event == "normal" else f"{marker}\n[]\n{marker}"
        if event == "collision":
            target.write_text("from user")
        if event in ("revoked", "different-grant"):
            bridge.revoke_project_local("demo")
            if event == "different-grant":
                bridge.authorize_project_local("demo")
        if event == "race":
            def race(*_):
                target.write_text("from user")
                raise FileExistsError()
            monkeypatch.setattr(os, "link", race)
        if event == "cancel":
            bridge.stop_chat("demo", key)
        blocks = [dict(type="text", text=answer)]
        if event == "tool":
            blocks.insert(0, dict(type="tool_use", name="Read", input={"file_path":"untrusted.json"}))
        lines = [dict(type="assistant", message=dict(content=blocks))]
        if event != "truncated":
            lines.append(dict(type="result", subtype="success", result=answer, duration_ms=1, num_turns=1,
                              usage=dict(input_tokens=200, output_tokens=10)))
        stream = io.BytesIO(b"".join(json.dumps(row).encode() + b"\n" for row in lines))
        return SimpleNamespace(stdout=stream, returncode=0, wait=lambda **_: 0, poll=lambda: 0, pid=0)

    monkeypatch.setattr(chat.subprocess, "Popen", start)
    bridge.run_chat_turn(turn)
    row = bridge.store.one("SELECT * FROM chat_turns WHERE id=?", (turn,))
    events = bridge.store.all("SELECT kind,text FROM chat_events WHERE turn_id=?", (turn,))
    assert not any("[[file-" in e["text"] for e in events)
    if event in ("success", "ignored"):
        assert row["status"] == "DONE" and row["next_mode"] == "chat"
        assert target.read_bytes() == b"[]\n"
        assert json.loads(row["files"]) == ["colors.json"]
        assert bridge.store.one("SELECT count(*) AS n FROM project_write_receipts")["n"] == 1
        receipt = bridge.store.one("SELECT edit_id FROM project_write_receipts")
        latest = bridge.latest("demo")
        assert latest["version"] == 2
        changes = latest["snapshot"]["workspace_changes"]
        assert len(changes) == 1 and changes[0]["edit_id"] == receipt["edit_id"]
        usage = json.loads(next(e["text"] for e in events if e["kind"] == "usage"))
        assert usage["performance"]["num_turns"] == 1 and usage["performance"]["process_ms"] >= 0
        timing = usage["performance"]
        assert 0 <= timing["first_event_ms"] <= timing["result_event_ms"] <= timing["process_ms"]
        assert usage["turn"]["input"] == 200
    elif event == "normal":
        assert row["status"] == "DONE" and not target.exists()
        assert any(e["text"] == "Asked for details" for e in events)
    elif event == "cancel":
        assert row["status"] == "STOPPED" and not target.exists()
    else:
        assert row["status"] == "FAILED", row.get("error")
        assert row["error"] == (INCOMPLETE if event in ("tool", "truncated") else CONFLICT)
        if event in ("race", "collision"):
            assert target.read_text() == "from user"
        else:
            assert not target.exists()


@pytest.mark.parametrize("suffix,delimiter", [("csv", ","), ("tsv", "\t")])
def test_table_quoting_preserves_literal_cells(suffix, delimiter):
    import csv

    proposal = NewDocument("rows." + suffix, "marker", "grant")
    original = [['item', 'room', 'count'], ['red, blue\t"green"', 'B1', '005'], ['many\nlines', '', '2']]
    content = proposal.parse("marker\n" + json.dumps(original) + "\nmarker")
    assert proposal.parse("marker\n" + json.dumps(original)) == content
    assert list(csv.reader(io.StringIO(content), delimiter=delimiter)) == original
    for malformed in ([], [[], []], [['item'], ['red', 'blue']], [[None]], [['item'], [1]], {'bad': 1}):
        with pytest.raises(BridgeError, match=INCOMPLETE):
            proposal.parse("marker\n" + json.dumps(malformed) + "\nmarker")


def test_db_row_language_does_not_drop_explicit_history_requests(tmp_path):
    from ccc_mcp.core.chat import needs_work_history

    for request in ("請建立 ranked.sql，SQLite 每個部門最後一筆記錄，沒有紀錄也要列出",
                    "使用 SQLite 統計重複記錄數量，符合條件的紀錄也要計入",
                    "資料表的有效紀錄都要加總，沒有記錄也列出",
                    "修改 items.py，從資料表讀取每個產品的第一筆紀錄"):
        assert not needs_work_history(request)
    for request in ("讀取上一筆專案紀錄，再建立 SQLite 查詢", "查看上次記錄，修正資料表",
                    "查閱之前的有效紀錄數量，再修改 SQLite 查詢",
                    "SQL 資料庫要列出所有紀錄數量，另查專案紀錄",
                    "查看對話的無效紀錄數量，修改資料表",
                    "查閱之前的交易紀錄，再撰寫 report.sql", "讀取紀錄"):
        assert needs_work_history(request)
    proposal = candidate(tmp_path, "建立 ranked.sql，SQLite 列出所有人",
                         "TURN-abcdef123456", dict(mode="read-write", authorization_id="grant"))
    assert proposal and "schema" in proposal.instruction()


def test_reject_ambiguous_structured_content():
    proposal = NewDocument("data.json", "receipt", "grant")
    for invalid in ('{"id":1,"id":2}', '{"amount": NaN}', '[-Infinity]'):
        with pytest.raises(BridgeError, match=INCOMPLETE):
            proposal.parse(f"receipt\n{invalid}\nreceipt")


def _export(tmp_path, name, content, request):
    from ccc_mcp.infra.security import digest

    data = content.encode()
    (tmp_path / name).write_bytes(data)
    return candidate(tmp_path, request, "TURN-abcd", dict(mode="read-write", authorization_id="grant"),
                     {name: digest(data)})


def test_table_projection_sends_only_requested_columns_and_rechecks_source(tmp_path):
    import csv

    name = "catalog.json"
    content = json.dumps([dict(bin="08", item="old", owner="hidden"), dict(bin="08", item='A, "B"\nC\tD', owner="hidden"),
                          dict(bin="01", item="new", owner="hidden")])
    proposal = _export(tmp_path, name, content, "把 catalog.json 轉成 items.tsv，只列 bin、item，保留最後一筆，按 bin 排序")
    prompt = proposal.instruction()
    assert "last" in prompt and "order" in prompt and "sum =" not in prompt and "dict =" not in prompt
    assert "bin,item" in prompt and all(term not in prompt for term in ("owner", "hidden", "old", "08"))
    answer = proposal.marker + '\n{"fields":["bin","item"],"last":"bin","order":["bin"]}'
    result = proposal.parse(answer, tmp_path)
    assert list(csv.reader(io.StringIO(result), delimiter="\t")) == [
        ["bin", "item"], ["01", "new"], ["08", 'A, "B"\nC\tD']]
    for bad in (answer.replace("item", "owner"), answer.replace('"last"', '"drop"'),
                answer.replace(',"order":["bin"]', ''), answer.replace('["bin"]', '["owner"]')):
        with pytest.raises(BridgeError, match=INCOMPLETE):
            proposal.parse(bad, tmp_path)
    (tmp_path / name).write_bytes(b"[]")
    with pytest.raises(BridgeError, match=INCOMPLETE):
        proposal.parse(answer, tmp_path)
    assert not (tmp_path / "items.tsv").exists()


def test_table_groups_preserve_signed_values_and_reject_ambiguous_results(tmp_path):
    name = "tickets.csv"
    content = 'team,delta\r\n"A,E",3\r\nB,0\r\n"A,E",-5\r\n'
    text = "將 tickets.csv 轉成 changes.json，以 team 為鍵，值為 delta 整數合計"
    proposal = _export(tmp_path, name, content, text)
    answer = proposal.marker + '\n{"fields":["team","delta"],"sum":"delta","dict":true}'
    assert json.loads(proposal.parse(answer, tmp_path)) == {"A,E": -2, "B": 0}
    assert (tmp_path / name).read_bytes() == content.encode()
    with pytest.raises(BridgeError, match=INCOMPLETE):
        proposal.parse(answer.replace('"delta","dict"', '"team","dict"'), tmp_path)
    for malformed in (content.replace("delta", "team"), content + "C\n", content + "C,1,2\n", ""):
        assert not _export(tmp_path, name, malformed, text)
    for ambiguous in (text + "，條件不符的排除", text.replace("team", "部門").replace("delta", "退票"),
                      text + "，輸出 UTF-8 BOM", text + "，另製作 totals.sql", text + "，執行測試"):
        assert not _export(tmp_path, name, content, ambiguous)


def test_ambiguous_column_requests_stay_with_the_normal_tool_path(tmp_path):
    rows = 'alias,phone,memo\nx,03,abc\n'
    for wording in ("只保留 alias，不含 phone", "只列 alias 和 memo，不可含 phone",
                    "將 alias 改為大寫", "請把每筆資料轉成一個物件"):
        assert _export(tmp_path, "src.csv", rows, "把 src.csv 轉成 dst.json，" + wording) is None


@pytest.mark.parametrize("case", ["valid", "other", "partial", "denied", "mixed", "changed", "invalid", "revoked",
                                  "truncated", "substring", "extra", "attached", "skill", "newline", "mismatch",
                                  "unverified", "no-marker", "native", "native-changed", "native-denied"])
def test_chat_patch_requires_matching_authorized_native_read(bridge, human, monkeypatch, case):
    from ccc_mcp.core import chat

    root = Path(bridge.project("demo")["root"])
    old = 'def size(values):\n    return None\n'
    file = root / "model.py"
    file.write_bytes(old.encode())
    bridge.authorize_project_local("demo")
    monkeypatch.setattr(bridge, "_tool_installed", lambda *_: True)
    monkeypatch.setattr("ccc_mcp.adapters.agents.base.native_executable", lambda name: name)
    key = bridge.create_chat("demo", "claude")["id"]
    ask = "實作 model.py 的 size，回傳項目數，只改該檔。測試由我跑，不需要自行跑測試。"
    text = ask
    if case == "skill":
        directory = bridge.home / "skills" / "compact"
        directory.mkdir(parents=True)
        body = "---\nname: compact\ndescription: Size queries\n---\nUse the built-in len for counts.\n"
        (directory / "SKILL.md").write_text(body, encoding="utf-8")
        text = "/compact " + ask
    turn = bridge.send_chat_message("demo", key, text, spawn=False)["turns"][0]["id"]
    launch = chat.subprocess.Popen

    def start(argv, *args, **kwargs):
        if "--permission-mode" not in argv:
            return launch(argv, *args, **kwargs)
        prompt = kwargs["stdin"].read().decode()
        if case == "skill":
            assert prompt.count(body) == 1 and prompt.index(body) < prompt.index(ask)
            assert str(directory) in argv
        assert "return None" not in prompt
        marker = re.search(r"\[\[file-[a-z0-9]+\]\]", prompt).group()
        edit = "return (" if case == "invalid" else "return len(values)"
        before = "return None" if case == "substring" else "    return None"
        answer = f"{marker}\n{before}\n=======\n    {edit}\n{marker}"
        if case in ("attached", "skill", "newline", "mismatch"):
            assert "@model.py" in prompt
            source = old if case == "newline" else old.rstrip()
            if case == "mismatch":
                source += " "
            answer = f"{marker}\n{source}\n=======\n{old.replace('None', 'len(values)').rstrip()}\n{marker}"
        if case.startswith("native"):
            result = old.replace("None", "len(values)")
            answer = f"Updated.\n{marker}\n{old}\n=======\n{result}{marker}"
            file.write_bytes((result if case != "native-changed" else "# someone else's edit\n").encode())
        if case == "no-marker":
            answer = "<<<<<<< SEARCH\nreturn None\n=======\nreturn len(values)\n>>>>>>> REPLACE"
        if case == "extra":
            answer += "\n" + answer
        if case == "truncated":
            answer = answer[:-4]
        if case == "revoked":
            bridge.revoke_project_local("demo")
        if case == "changed":
            file.write_bytes(b"# new user version\n")
        read = {"file_path": str(root / "other.py" if case == "other" else file)}
        if case == "partial":
            read["limit"] = 1
        tools = [dict(type="tool_use", id="ref", name="Read", input=read)]
        if case == "mixed":
            tools.append(dict(type="tool_use", name="Bash", id="run", input={"command":"ls"}))
        lines = [dict(type="assistant", message=dict(content=tools)),
                 dict(type="user", message=dict(content=[dict(type="tool_result", tool_use_id="ref",
                                                              is_error=case == "denied", content=old)])),
                 dict(type="assistant", message=dict(content=[dict(type="text", text=answer)])),
                 dict(type="result", subtype="success", result=answer)]
        if case in ("attached", "skill", "newline", "mismatch", "unverified"):
            lines = lines[2:]
        if case.startswith("native"):
            tools[0].update(name="Edit")
            lines[1]["message"]["content"][0]["is_error"] = case == "native-denied"
        stream = io.BytesIO(b"".join(json.dumps(row).encode() + b"\n" for row in lines))
        return SimpleNamespace(stdout=stream, returncode=0, wait=lambda **_: 0, poll=lambda: 0, pid=0)

    monkeypatch.setattr(chat.subprocess, "Popen", start)
    bridge.run_chat_turn(turn)
    row = bridge.store.one("SELECT status,error FROM chat_turns WHERE id=?", (turn,))
    if case.startswith("native"):
        assert row["status"] == ("DONE" if case == "native" else "FAILED")
        assert not bridge.store.one("SELECT 1 FROM workspace_edits WHERE path='model.py'")
        assert file.read_text() == ("# someone else's edit\n" if case == "native-changed"
                                    else old.replace("None", "len(values)"))
    elif case in ("valid", "attached", "skill", "newline"):
        assert row["status"] == "DONE" and file.read_text() == old.replace("None", "len(values)")
        assert bridge.store.one("SELECT before_content FROM workspace_edits WHERE path='model.py'")["before_content"] == old
    else:
        assert row["status"] == "FAILED"
        assert file.read_text() == ("# new user version\n" if case == "changed" else old)


def test_small_edit_does_not_attach_private_or_unrequested_inputs(tmp_path):
    from ccc_mcp.core.chat_patch import candidate as patch
    from ccc_mcp.infra.security import digest

    def offer(source, extra=""):
        raw = source.encode()
        (tmp_path / "unit.py").write_bytes(raw)
        return patch(tmp_path, "Edit only unit.py. Do not run tests." + extra, "TURN-0123456789",
                     dict(mode="read-write", authorization_id="allow"), {"unit.py": digest(raw)})

    assert offer("value = 1\n").attach
    assert not offer("# comment\n" * 100 + "value = 1\n").attach
    for restriction in ("Keep this private.", "Do not attach source.", "Don't send contents.", "不准上傳原始碼"):
        assert not offer("value = 1\n", " " + restriction)
    limit = " Process a generator. Do not read an extra element after the sentinel."
    assert offer("value = 1\n", limit).attach
    for restriction in (" Never read unit.py.", " Never read the next entry from the file.",
                        " Do not share the file.", " Do not read source.", " Confidential."):
        assert not offer("value = 1\n", limit + restriction)
    assert not offer("value = 1\n", " 不要讀取檔案")
    assert not offer("password = 'long-secret-example-for-tests'\n")


def test_worker_writes_are_independently_visible_and_rolled_back(bridge):
    import sqlite3
    from concurrent.futures import ThreadPoolExecutor

    from ccc_mcp.adapters.storage import Store

    store = bridge.store
    other = Store(bridge.home)
    read = "SELECT value FROM worker_probe"
    store.execute("CREATE TABLE worker_probe(value INTEGER UNIQUE)")
    with store.reading(), store.worker_writes():
        with store.transaction() as first:
            first.execute("INSERT INTO worker_probe VALUES(1)")
            assert not store.one(read) and not other.one(read)
        assert other.one(read)["value"] == 1 and not first.in_transaction
        with pytest.raises(RuntimeError), store.transaction() as changed:
            assert changed is first
            changed.execute("UPDATE worker_probe SET value=2")
            raise RuntimeError
        with pytest.raises(sqlite3.IntegrityError):
            store.execute("INSERT INTO worker_probe VALUES(1)")
        assert not first.in_transaction and store.one(read)["value"] == 1
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(store.execute, "UPDATE worker_probe SET value=3").result(timeout=10)
        assert store.one(read)["value"] == 3
        store.execute("UPDATE worker_probe SET value=4")
        assert other.one(read)["value"] == 4
    with pytest.raises(sqlite3.ProgrammingError):
        first.execute(read)


@pytest.mark.parametrize("suffix", ["", " Run tests."])
def test_when_local_checks_requested_native_tools_stay_available(bridge, human, monkeypatch, suffix):
    from ccc_mcp.core import chat

    root = Path(bridge.project("demo")["root"])
    (root / "basket.py").write_bytes(b"def total(values):\n    return None\n")
    bridge.authorize_project_local("demo")
    monkeypatch.setattr(bridge, "_tool_installed", lambda *_: True)
    monkeypatch.setattr("ccc_mcp.adapters.agents.base.native_executable", lambda name: name)
    key = bridge.create_chat("demo", "claude")["id"]
    ask = "Fix basket.py. Return the sum." + suffix
    turn = bridge.send_chat_message("demo", key, ask, spawn=False)["turns"][0]["id"]
    launch = chat.subprocess.Popen
    calls = []

    def start(argv, *args, **kwargs):
        if "--permission-mode" not in argv:
            return launch(argv, *args, **kwargs)
        calls.append((kwargs["stdin"].read().decode(), argv[argv.index("--tools") + 1]))
        stream = io.BytesIO(b'{"type":"result","subtype":"success","result":"Check requested."}\n')
        return SimpleNamespace(stdout=stream, returncode=0, wait=lambda **_: 0, poll=lambda: 0, pid=0)

    monkeypatch.setattr(chat.subprocess, "Popen", start)
    bridge.run_chat_turn(turn)
    assert len(calls) == 1
    prompt, tools = calls[0]
    assert "@basket.py" in prompt and ask in prompt and "[[file-" not in prompt
    assert "return None" not in prompt and {"Bash", "Edit"} <= set(tools.split(","))
    assert not bridge.store.one("SELECT 1 FROM workspace_edits WHERE path='basket.py'")


@pytest.mark.parametrize("scope", ["own", "offline", "other-file", "history", "other-chat", "workflow"])
def test_local_resume_keeps_native_tools_and_restores_history_when_needed(bridge, human, monkeypatch, scope):
    from ccc_mcp.core import chat

    root = Path(bridge.project("demo")["root"])
    bridge.authorize_project_local("demo")
    monkeypatch.setattr(bridge, "_tool_installed", lambda *_: True)
    monkeypatch.setattr("ccc_mcp.adapters.agents.base.native_executable", lambda name: name)
    key = bridge.create_chat("demo", "claude")["id"]
    calls = []

    def start(argv, *args, **kwargs):
        if "--permission-mode" not in argv:
            return launch(argv, *args, **kwargs)
        assert "--system-prompt" not in argv and "--system-prompt-snapshot" not in argv
        calls.append((argv, kwargs["stdin"].read().decode()))
        if len(calls) == 1:
            # Only LF source qualifies for the automatic @file reference.
            (root / "helpers.py").write_bytes(b"x = 1\n")
        route = "task" if scope == "workflow" else "chat"
        msg = {"type": "result", "session_id": "saved-session", "subtype": "success",
               "result": f"OK\n[[ccc:{route}]]"}
        stream = io.BytesIO((json.dumps(msg) + "\n").encode())
        return SimpleNamespace(stdout=stream, returncode=0, wait=lambda **_: 0, poll=lambda: 0, pid=0)

    launch = chat.subprocess.Popen
    monkeypatch.setattr(chat.subprocess, "Popen", start)
    initial = bridge.send_chat_message("demo", key, "Edit helpers.py and run tests", spawn=False)
    bridge.run_chat_turn(initial["turns"][-1]["id"])
    if scope == "other-chat":
        other = bridge.create_chat("demo", "claude")["id"]
        another = bridge.send_chat_message("demo", other, "Edit other.py", spawn=False)
        other_turn = another["turns"][0]["id"]
        bridge.record_chat_work("demo", other, other_turn, ["other.py"], {}, "Updated")
        bridge._finish_chat_turn("demo", other, other_turn, "DONE", files=["other.py"])
    name = "other.py" if scope == "other-file" else "helpers.py"
    prompt = f"Update {name} and run checks."
    if scope == "offline":
        prompt += " Stay offline."
    if scope == "history":
        prompt += " Review project history."
    resume = bridge.send_chat_message("demo", key, prompt, spawn=False)
    bridge.run_chat_turn(resume["turns"][-1]["id"])
    assert len(calls) == 2
    args, sent = calls[-1]
    assert args[args.index("--resume") + 1] == "saved-session"
    servers = json.loads(args[args.index("--mcp-config") + 1])["mcpServers"]
    assert ("ccc-mcp" in servers) == (scope not in ("own", "offline", "workflow"))
    assert ("Edit" in args[args.index("--tools") + 1]) == (scope != "workflow")
    assert prompt in sent and "[[file-" not in sent
    assert ("@helpers.py" in sent) == (scope in ("own", "offline"))


@pytest.mark.parametrize("case", ["same", "new-session", "changed", "history", "stopped", "near-limit", "no-meter", "compact"])
def test_project_reference_reuse_requires_recent_native_context(bridge, human, monkeypatch, case):
    from ccc_mcp.core import chat

    bridge.authorize_project_local("demo")
    monkeypatch.setattr(bridge, "_tool_installed", lambda *_: True)
    monkeypatch.setattr("ccc_mcp.adapters.agents.base.native_executable", lambda name: name)
    key = bridge.create_chat("demo", "claude", "claude-haiku-5-5", "low")["id"]
    calls = []
    source = "Keep the orchard catalogue sorted by cultivar and preserve the original spelling."
    found = [{"source": "DEC-12", "excerpt": source, "kind": "decision"}]
    monkeypatch.setattr("ccc_mcp.core.recall.recall", lambda *a, **kw: found)
    launch = chat.subprocess.Popen

    def start(argv, *args, **kwargs):
        if "--permission-mode" not in argv:
            return launch(argv, *args, **kwargs)
        calls.append(kwargs["stdin"].read().decode())
        usage = {"input_tokens": 880 if case == "near-limit" else 120, "output_tokens": 24}
        result = {"type": "result", "session_id": "native", "subtype": "success", "result": "OK"}
        if case != "no-meter":
            result.update(usage=usage, modelUsage={"claude-haiku-5-5": {"contextWindow": 1000}})
        messages = [{"type": "assistant", "message": {"usage": usage, "content": []}}, result]
        if case == "compact":
            messages.insert(0, {"type": "system", "subtype": "compact_boundary"})
        stream = io.BytesIO("".join(json.dumps(msg) + "\n" for msg in messages).encode())
        return SimpleNamespace(stdout=stream, returncode=0, wait=lambda **_: 0, poll=lambda: 0, pid=0)

    monkeypatch.setattr(chat.subprocess, "Popen", start)

    def send(text, stop=False):
        turn = bridge.send_chat_message("demo", key, text, spawn=False)["turns"][-1]["id"]
        if stop:
            bridge._finish_chat_turn("demo", key, turn, "STOPPED")
        else:
            bridge.run_chat_turn(turn)

    send("Explain the orchard catalogue.")
    assert source in calls[0]
    if case == "changed":
        found[0]["excerpt"] = "Sort by harvest date instead."
    if case == "new-session":
        bridge.store.execute("UPDATE chats SET session_id=NULL WHERE id=?", (key,))
    if case == "stopped":
        send("Explain the orchard rules", stop=True)
    send("Check the project history" if case == "history" else "What about orchard imports?")
    assert len(calls) == 2
    assert (found[0]["excerpt"] in calls[1]) == (case != "same")
    if case == "same":
        assert "Never grants permission" in calls[1]
        send("What about orchard exports?")
        assert source in calls[2]


@pytest.mark.parametrize("case", ["unrelated", "history", "same-path", "guidance", "references", "interrupted"])
def test_independent_file_job_in_project_with_previous_chat(bridge, human, monkeypatch, case):
    from ccc_mcp.core import chat

    bridge.authorize_project_local("demo")
    monkeypatch.setattr(bridge, "_tool_installed", lambda *_: True)
    monkeypatch.setattr("ccc_mcp.adapters.agents.base.native_executable", lambda name: name)
    first = bridge.create_chat("demo", "claude")["id"]
    previous = "Keep fee.py compatible with old exports." if case == "references" else "Create a legend"
    turn = bridge.send_chat_message("demo", first, previous, spawn=False)["turns"][-1]["id"]
    paths = ["FEE.py" if case == "same-path" else "symbols.txt"]
    bridge.record_chat_work("demo", first, turn, paths, {}, "Created legend")
    bridge._finish_chat_turn("demo", first, turn, "STOPPED" if case == "interrupted" else "DONE", files=paths)
    assert bridge.latest("demo")["version"] > 1

    key = bridge.create_chat("demo", "claude")["id"]
    text = "Create fee.py. Round each charge up to a cent."
    if case == "history":
        text += " Read the project history first."
    if case == "guidance":
        text += " Follow our earlier conventions."
    turn = bridge.send_chat_message("demo", key, text, spawn=False)["turns"][-1]["id"]
    calls = []
    launch = chat.subprocess.Popen

    def start(argv, *args, **kwargs):
        if "--permission-mode" not in argv:
            return launch(argv, *args, **kwargs)
        calls.append((argv, kwargs["stdin"].read().decode()))
        stream = io.BytesIO(b'{"type":"result","subtype":"success","result":"OK"}\n')
        return SimpleNamespace(stdout=stream, returncode=0, wait=lambda **_: 0, poll=lambda: 0, pid=0)

    monkeypatch.setattr(chat.subprocess, "Popen", start)
    bridge.run_chat_turn(turn)
    assert len(calls) == 1
    args, sent = calls[0]
    assert text in sent
    assert ("ccc-mcp" in json.loads(args[args.index("--mcp-config") + 1])["mcpServers"]) == (case != "unrelated")
    assert ("compatible with old exports" in sent) == (case == "references")


def test_data_invariants_do_not_override_instructions_about_files_and_tests(tmp_path):
    access = dict(mode="read-write", authorization_id="grant")

    def offer(ask):
        return candidate(tmp_path, ask, "TURN-abcdef123456", access)

    for requirement in ("建立 cost.py，折扣不能是負數，也不能高於原價", "建立 count.sql，重複訂單不可重複計入。",
                        "Create fees.py. Size must not be boolean.", "Write price.sql. Do not double count orders."):
        assert offer(requirement)
        assert not offer(requirement + "，不能寫入檔案")
        assert not offer(requirement + "，不得新增檔案")
        assert not offer(requirement + "，請先驗證")
        assert not offer(requirement + " Do not create yet.")
        assert not offer(requirement + " Run the tests first.")
    assert not offer("建立 summary.sql，不能重複寫入")


@pytest.mark.parametrize("case", ["mapping", "also-used-tools", "changed-input"])
def test_chat_export_uses_one_writer_and_keeps_literal_data(bridge, human, monkeypatch, case):
    import csv

    from ccc_mcp.core import chat

    root = Path(bridge.project("demo")["root"])
    source = root / "records.json"
    destination = root / "report.tsv"
    source.write_text(json.dumps([dict(site="B", detail="old"), dict(site="A", detail="two\tparts"),
                                  dict(site="B", detail='last "one"')]), encoding="utf-8")
    bridge.authorize_project_local("demo")
    monkeypatch.setattr(bridge, "_tool_installed", lambda *_: True)
    monkeypatch.setattr("ccc_mcp.adapters.agents.base.native_executable", lambda name: name)
    key = bridge.create_chat("demo", "claude")["id"]
    ask = "將 records.json 轉成 report.tsv，只保留 site、detail，每個 site 保留最後一筆，按 site 升冪排序。"
    turn = bridge.send_chat_message("demo", key, ask, spawn=False)["turns"][0]["id"]
    launch = chat.subprocess.Popen

    def start(argv, *args, **kwargs):
        if "--permission-mode" not in argv:
            return launch(argv, *args, **kwargs)
        prompt = kwargs["stdin"].read().decode()
        assert ask in prompt and "two" not in prompt and "[[ccc:" not in prompt
        marker = re.search(r"\[\[file-[a-z0-9]+\]\]", prompt).group()
        answer = marker + '\n{"fields":["site","detail"],"last":"site","order":["site"]}'
        blocks = []
        if case == "changed-input":
            source.write_text("[]", encoding="utf-8")
        if case == "also-used-tools":
            blocks.append(dict(type="tool_use", name="Bash", input={"command": "echo test"}))
            destination.write_text("other", encoding="utf-8")
        blocks.append(dict(type="text", text=answer))
        replies = [dict(type="assistant", message=dict(content=blocks)),
                   dict(type="result", subtype="success", result=answer)]
        stream = io.BytesIO(b"".join(json.dumps(row).encode() + b"\n" for row in replies))
        return SimpleNamespace(stdout=stream, returncode=0, wait=lambda **_: 0, poll=lambda: 0, pid=0)

    monkeypatch.setattr(chat.subprocess, "Popen", start)
    bridge.run_chat_turn(turn)
    done = bridge.store.one("SELECT status FROM chat_turns WHERE id=?", (turn,))["status"] == "DONE"
    assert done == (case == "mapping")
    if done:
        with destination.open(encoding="utf-8", newline="") as f:
            assert list(csv.reader(f, delimiter="\t")) == [
                ["site", "detail"], ["A", "two\tparts"], ["B", 'last "one"']]
    elif case == "also-used-tools":
        assert destination.read_text() == "other"
    else:
        assert not destination.exists()


@pytest.mark.parametrize("clause", ["來源資料禁止修改", "輸入檔不能覆寫", "原始文件不要刪除",
                                   "do not modify the original file"])
def test_preserving_source_is_compatible_with_safe_export(tmp_path, clause):
    request = "將 points.csv 轉成 sales.json，只保留 dept 和 qty. " + clause + "。不得存取網路"
    rows = "dept,qty\na,6\n"
    proposal = _export(tmp_path, "points.csv", rows, request)
    answer = proposal.marker + '\n{"fields":["dept","qty"]}'
    assert json.loads(proposal.parse(answer, tmp_path)) == [{"dept": "a", "qty": "6"}]
    assert (tmp_path / "points.csv").read_text() == rows
    for limit in ["，不要建立檔案", "，不能讀取原檔", "，禁止寫入", "，不得讀檔", "，不得存取來源檔案", "，請先測試", "，不可覆蓋輸出"]:
        assert not _export(tmp_path, "points.csv", rows, request + limit)


def test_sql_exclusions_preserve_write_and_validation_limits(tmp_path):
    access = dict(mode="read-write", authorization_id="test")
    for condition in ["空白值不能計入筆數", "NULL 不可算成一件", "重複值不能加總"]:
        request = "建立統計查詢 count.sql。" + condition + "。禁止存取網路"
        assert candidate(tmp_path, request, "turn", access).path == "count.sql"
        for limit in ["，不可產生檔案", "，不能寫入", "，不要存檔", "，先驗證"]:
            assert not candidate(tmp_path, request + limit, "turn", access)
        assert not candidate(tmp_path, request, "turn", {"mode": "read-only"})


def test_named_edit_keeps_other_functions_and_needs_whole_source_proof(tmp_path):
    from ccc_mcp.core.chat_patch import candidate as patch
    from ccc_mcp.infra.security import digest

    head = "def first():\n    return 'a'\n\n"
    end = "\n\n# untouched\ndef last():\n    return 'b'\n"
    old = "def label(value):\n    return value"
    new = "def label(value):\n    return value.strip()"
    raw = head + old + end
    file = tmp_path / "labels.py"
    file.write_bytes(raw.encode())
    grant = dict(mode="read-write", authorization_id="grant")
    def offer(ask, scoped=True):
        return patch(tmp_path, f"Edit only labels.py. {ask} Do not run tests.", "TURN-abcdef0123",
                     grant, {"labels.py": digest(raw.encode())}, scoped=scoped)

    edit = offer("Trim label(value).")
    assert edit.function == "label" and not offer("Trim label(value).", scoped=False).function
    assert not offer("Update label(value) and last().").function
    assert not offer("Rename label.").function
    assert not offer("Rename label(value).").function
    assert not offer("Trim label(value) and explain why.")
    assert not offer("修改 label(value)，並說明改動。")
    assert edit.editor_format("Edit it") == edit.EDITOR_FORMAT
    assert "原檔全文" in edit.editor_format("請編輯 label(value)。")
    assert "label" not in edit.editor_format("請編輯 label(value)。")
    assert "@labels.py" in edit.instruction() and "Target: def label\n" in edit.instruction()
    assert "untouched" not in edit.instruction()

    def apply(replacement, before=raw):
        answer = f"{edit.marker}\n{before.rstrip()}\n=======\n{replacement}\n{edit.marker}"
        return edit.parse(answer, tmp_path)

    expected = head + new + end
    with pytest.raises(BridgeError):
        apply("    break")
    assert apply("    return value.strip()") == expected
    with pytest.raises(BridgeError):
        apply("    return value.strip()\nother = 42")
    assert apply(new) == expected and apply(expected.rstrip()) == expected
    result = f"{edit.marker}\n{raw}\n=======\n{new}\n{edit.marker}"
    framed = result.replace("\n=======\n", f"\n{edit.marker}\n=======\n")
    assert edit.normalize_receipt(framed) == result
    for bad in (framed.replace("untouched", "changed"), framed + result, framed + " extra",
                framed.replace("=======", "=======\n=======\n"), framed.replace("=======", "unrelated\n=======")):
        assert edit.normalize_receipt(bad) == bad
        with pytest.raises(BridgeError):
            edit.parse(bad, tmp_path)
    assert edit.parse(result + "\n\nUpdated `label`. No tests run.", tmp_path) == expected
    for extra in (result, "[[ccc:goal]]", "<<<<<<< SEARCH", "```python", "Note\nextra = 1"):
        with pytest.raises(BridgeError):
            edit.parse(result + "\n\n" + extra, tmp_path)
    for bad in (new.replace("label", "other"), new.replace("value", "x"), "@staticmethod\n" + new,
                expected.replace("untouched", "edited"), new + "\nextra = 1"):
        with pytest.raises(BridgeError):
            apply(bad)
    with pytest.raises(BridgeError):
        apply(new, old)
    file.write_bytes((raw + "# new work\n").encode())
    with pytest.raises(BridgeError):
        apply(new)

@pytest.mark.parametrize("mode", ["resume", "raw", "old", "started", "zh"])
def test_function_editor_keeps_user_content_out_of_arguments_and_resumes_normally(bridge, human, monkeypatch, mode):
    from ccc_mcp.core import chat

    file = Path(bridge.project("demo")["root"]) / "formatting.py"
    old = "def label(item):\n    return item\n\ndef unrelated():\n    return 92\n"
    file.write_bytes(old.encode())
    bridge.authorize_project_local("demo")
    monkeypatch.setattr(bridge, "_tool_installed", lambda *_: True)
    monkeypatch.setattr("ccc_mcp.adapters.agents.base.native_executable", lambda name: name)
    key = bridge.create_chat("demo", "claude")["id"]
    ask = "Edit only formatting.py. Implement label(item) to trim whitespace. Do not run tests."
    if mode == "zh":
        ask = "請修改 formatting.py 裡的 label(item)，清掉頭尾空白。只改這個檔，不用自行跑測試。"
    launch = chat.subprocess.Popen
    calls = []
    rejected = []

    def start(argv, *args, **kwargs):
        if "--permission-mode" not in argv:
            return launch(argv, *args, **kwargs)
        prompt = kwargs["stdin"].read().decode()
        if mode in ("old", "started") and "--system-prompt-snapshot" in argv:
            rejected.append(prompt)
            assert len(rejected) == 1
            kwargs["stderr"].write(b"error: unknown option '--system-prompt-snapshot'\n")
            stream = io.BytesIO(b'{"type":"system"}\n' if mode == "started" else b"")
            return SimpleNamespace(stdout=stream, returncode=1, wait=lambda **_: 1, poll=lambda: 1, pid=0)
        calls.append(prompt)
        if len(calls) == 1:
            assert ask in prompt and "@formatting.py" in prompt
            assert all(word not in " ".join(argv) for word in ("formatting.py", "trim whitespace", "unrelated"))
            assert "[[file-" not in " ".join(argv)
            if mode == "old":
                assert "--system-prompt" not in argv and "--system-prompt-snapshot" not in argv
                assert "inline code completion" in prompt
            else:
                assert "--system-prompt" in argv
                host = argv[argv.index("--system-prompt") + 1]
                assert host.startswith(chat.EDIT_GUIDANCE)
                assert "--append-system-prompt" not in argv
                assert argv[argv.index("--tools") + 1] == "Bash,Read,Edit,Write,Glob,Grep"
                assert ("原檔全文" if mode == "zh" else "original file verbatim") in host
                assert "清掉頭尾空白" not in host
                assert "inline code completion" not in prompt and prompt.endswith(ask)
                assert argv[argv.index("--system-prompt-snapshot") + 1] == "off"
            marker = re.search(r"\[\[file-[a-z0-9]+\]\]", prompt).group()
            reply = f"{marker}\n{old}=======\ndef label(item):\n    return item.strip()\n{marker}"
            if mode == "zh":
                reply = reply.replace("=======", f"\n{marker}\n=======")
            if mode == "raw":
                reply = "```python\ndef label(item):\n    return item.strip()\n```"
        else:
            assert "--system-prompt" not in argv and "--resume" in argv
            assert "--system-prompt-snapshot" not in argv and "inline code completion" not in prompt
            assert "[[file-" not in prompt and "Inline completion" not in prompt
            assert ("app applied the verified edit" in prompt) == (len(calls) == 2)
            assert "unrelated" not in prompt
            reply = "Done."
        rows = [dict(type="assistant", message=dict(content=[dict(type="text", text=reply)])),
                dict(type="result", subtype="success", session_id="testsession", result=reply)]
        stream = io.BytesIO(b"".join(json.dumps(row).encode() + b"\n" for row in rows))
        return SimpleNamespace(stdout=stream, returncode=0, wait=lambda **_: 0, poll=lambda: 0, pid=0)

    monkeypatch.setattr(chat.subprocess, "Popen", start)
    for text in (ask, "Explain the label change", "What if the value is empty?"):
        turn = bridge.send_chat_message("demo", key, text, spawn=False)["turns"][-1]["id"]
        bridge.run_chat_turn(turn)
        if mode in ("raw", "started"):
            assert bridge.store.one("SELECT status FROM chat_turns WHERE id=?", (turn,))["status"] == "FAILED"
            assert file.read_text() == old and len(calls) == int(mode == "raw")
            return
        assert bridge.store.one("SELECT status FROM chat_turns WHERE id=?", (turn,))["status"] == "DONE"
    assert len(calls) == 3 and file.read_text() == old.replace("return item", "return item.strip()")
    # Recording a turn later must still associate its own request with the edit.
    first = bridge.store.one("SELECT id FROM chat_turns WHERE chat_id=? AND prompt=?", (key, ask))
    bridge.record_chat_work("demo", key, first["id"], ["formatting.py"], {}, "", scanned_revision="scanned")
    doc = bridge.store.one("SELECT content FROM artifacts WHERE project_id=? AND path LIKE ?", ("demo", "%/" + key + "/CHAT.md"))
    assert doc["content"].count(ask) == 2 and "Explain the label change" not in doc["content"]


@pytest.mark.parametrize("size", [12, 1200, 9000])
def test_chat_input_always_delivers_complete_utf8_and_eof(size):
    from ccc_mcp.core.chat import _chat_input

    text = "使用者的指示\n" * size
    for pipe in (True, False):
        with _chat_input(text, pipe=pipe) as stream:
            assert stream.read() == text.encode("utf-8")
            assert stream.read(1) == b""
        assert stream.closed


def test_chat_short_pipe_write_replays_the_entire_request_before_launch(monkeypatch):
    from ccc_mcp.core import chat

    if chat.os.name != "posix":
        pytest.skip("Only POSIX uses a non-blocking pipe for short requests")
    original = chat.os.fdopen
    partial = []

    def opened(fd, mode, *args, **options):
        file = original(fd, mode, *args, **options)
        if mode == "wb":
            write = file.write

            def short(data):
                partial.append(data)
                return write(data[:2])

            file.write = short
        return file

    text = "請處理完整的一句話"
    with monkeypatch.context() as m:
        m.setattr(chat.os, "fdopen", opened)
        with chat._chat_input(text, pipe=True) as stream:
            assert stream.read() == text.encode() and stream.read() == b""
    assert partial == [text.encode()]


def test_chat_history_seek_keeps_resume_and_event_cursor_with_interleaved_chats(bridge, human):
    store = bridge.store
    with store.connect() as db:
        for query, key in (
            ("SELECT seq FROM chat_events WHERE chat_id=? AND seq>10 ORDER BY seq", "idx_chat_events_chat_seq"),
            ("SELECT id FROM chat_turns WHERE chat_id=? ORDER BY created", "idx_chat_turns_chat"),
        ):
            plan = db.execute("EXPLAIN QUERY PLAN " + query, ("new",)).fetchall()
            assert any(key in row[3] for row in plan)
        for n, chat_id in enumerate(("first", "other", "first", "other", "first")):
            db.execute("INSERT INTO chat_events(project_id,chat_id,turn_id,kind,text,created) "
                       "VALUES ('demo',?,?, 'user',?,?)", (chat_id, str(n), f"message{n}", str(n)))
    assert bridge._previous_chat_text("first", "4") == "\nUser: message0\nUser: message2"
    assert bridge._previous_chat_text("new", "5") == ""
    with store.reading() as reader:
        events = reader.execute("SELECT seq FROM chat_events WHERE chat_id='first' ORDER BY seq").fetchall()
        rest = reader.execute("SELECT text FROM chat_events WHERE chat_id=? AND seq>? ORDER BY seq",
                              ("first", events[0][0])).fetchall()
        assert [r[0] for r in rest] == ["message2", "message4"]
        for i in range(3):
            store.execute("INSERT INTO chat_events(project_id,chat_id,turn_id,kind,text,created) "
                          "VALUES ('demo','first','5','text',?,'')", (str(i) * 6001,))
        assert bridge._previous_chat_text("first", "6") == "1" * 5999 + "2" * 6001
        assert reader.execute("SELECT 1").fetchone()[0] == 1
