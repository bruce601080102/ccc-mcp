"""Conversation isolation, interrupted replies and verified code handoff."""
import sys
import time

import pytest

from ccc_mcp.adapters.usage import ClaudeUsage
from ccc_mcp.core.chat_stream import ChatWorkers, ClaudeStream
from ccc_mcp.infra.security import canonical, digest

CLI = """
import json, sys, time
for i, raw in enumerate(sys.stdin.buffer, 1):
    req = json.loads(raw)["message"]["content"]
    if req == "crash":
        break
    if req == "wait":
        time.sleep(15)
    print(json.dumps(dict(type="result", session_id="abcdefgh", result=req, subtype="success", is_error=False,
        duration_api_ms=i*250, duration_ms=280, usage={"input_tokens":4,"output_tokens":2})),flush=True)
"""


def test_stream_reuses_only_the_same_session_and_permissions(bridge, tmp_path, monkeypatch):
    command = [sys.executable, "-u", "-c", CLI]
    stream = ClaudeStream()
    monkeypatch.setattr(bridge, "_chat_cancelled", lambda turn_id: False)
    monkeypatch.setattr(bridge, "_add_chat_event", lambda *args: None)

    def send(text, session=None, flags=()):
        meter = ClaudeUsage()
        argv = [*command, *flags] + (["--resume", session] if session else [])
        process = stream.submit(argv, tmp_path, None, session, text)
        status, _, answer = bridge._follow_chat(
            process, dict(id="test", tool="claude", project_id="demo"), "turn", meter, stream=stream)
        if status == "DONE":
            assert answer == text and meter.performance["duration_api_ms"] == 250
        return process, status

    try:
        first, status = send("第一行\n第二行")
        assert status == "DONE"
        assert send("hello", "abcdefgh") == (first, "DONE")
        second, _ = send("new", "abcdefgh", ["--tools", ""])
        assert second is not first and first.wait(timeout=5) == 0
        third, _ = send("reset", None, ["--tools", ""])
        assert third is not second
        fourth, status = send("crash", "other", ["--tools", ""])
        assert fourth is not third and status == "FAILED" and not stream.session
        monkeypatch.setattr(bridge, "_chat_cancelled", lambda turn_id: True)
        stopped, status = send("wait")
        assert status == "STOPPED" and stopped.wait(timeout=5) is not None
        assert not stream.session
    finally:
        stream.close()


@pytest.mark.parametrize("tool", ["claude", "codex", "gemini"])
def test_worker_reuses_python_and_releases_idle_chat(bridge, tmp_path, monkeypatch, tool):
    from test_chat import install_chat_cli

    install_chat_cli(tmp_path, monkeypatch, gemini=tool == "gemini")
    bridge.authorize_project_web("demo", "demo")
    key = bridge.create_chat("demo", tool)["id"]
    pool = bridge.chat_workers = ChatWorkers(idle=1)
    try:
        pool.prepare(bridge.home)
        standby = pool.standby
        pool.prepare(bridge.home)
        assert standby is not None and pool.standby is standby and not pool.workers
        for msg in ["only one", "only two"]:
            bridge.send_chat_message("demo", key, msg)
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                changed = pool.watch(key)
                response = bridge.get_chat("demo", key)
                if not response["running"]:
                    break
                if changed:
                    changed.wait(.25)
            assert response["turns"][-1]["status"] == "DONE"
            assert any(msg in e["text"] for e in response["events"] if e["kind"] == "text")
        assert len({r["pid"] for r in bridge.store.all(
            "SELECT json_extract(worker,'$.pid') AS pid FROM chat_turns WHERE chat_id=?", (key,))}) == 1
        worker = pool.workers[key]
        assert worker is not standby and worker.process is standby.process
        assert worker.process.wait(timeout=12) == 0
        assert pool.watch(key) is None
    finally:
        pool.close()


def test_new_prefix_preserves_decisions_and_rejects_unverified_sources(bridge, tmp_path):
    from test_long_memory import note

    from ccc_mcp.core.code_brief import edit_context

    root = tmp_path / "repository"
    names = ["rates.py", "test_rates.py"]
    for path in names:
        (root / path).write_bytes(b"rate = 18")
    hashes = {p: digest(b"rate = 18") for p in names}
    turn = dict(id="new", input_hashes=hashes)
    bridge.authorize_project_web("demo", "demo")
    key = bridge.create_chat("demo", "claude")["id"]
    uid = note(bridge, 1, "Always preserve cents", key=key, files=names, reply="Rounding stays at checkout.")
    bridge._add_chat_event("demo", key, uid, "usage", canonical({"context": {"used": 65000}}))
    bridge.record_chat_work("demo", key, uid, names, hashes, "Rounding stays at checkout.")

    def context():
        return edit_context(bridge, dict(id=key, project_id="demo"), turn, root,
                            "Offline. Update rates.py and test_rates.py for a new currency.")

    history = context()
    assert "preserve cents" in history and "at checkout" in history and "@rates.py" in history
    (root / names[0]).write_bytes(b"rate = 27")
    assert not context()
    (root / names[0]).write_bytes(b"rate = 18")
    bridge._add_chat_event("demo", key, uid, "tool", "skill unit")
    assert not context()


def test_chat_does_not_repeat_private_account_reminder():
    from ccc_mcp.core.chat import parse_event

    text = ("12<system-reminder>\nAs you answer the user's questions, you can use the following context:"
            "\n# userEmail\nSomeone <person@example.invalid>\n</system-reminder> boxes")
    for raw in (dict(type="assistant", message={"content": [{"type": "text", "text": text}]}),
                dict(type="result", result=text)):
        assert parse_event("claude", raw)[1][0][1] == "12 boxes"
    literal = "<system-reminder>example</system-reminder>"
    assert parse_event("claude", dict(type="result", result=literal))[1][0][1] == literal


def test_console_chat_receipt_and_event_wakeup_survive_immediate_reply(tmp_path, human, monkeypatch):
    from starlette.testclient import TestClient
    from test_chat import BASE, TOKEN, git_repo

    from ccc_mcp.interfaces.web import create_app

    app = create_app(tmp_path / "home", token=TOKEN)
    hub = app.state.bridge
    git_repo(tmp_path / "repo")
    hub.register_project(tmp_path / "repo", "demo", "Demo")
    hub.authorize_project_web("demo", "demo")
    monkeypatch.setattr(hub, "_tool_installed", lambda tool: True)
    chat = hub.create_chat("demo", "claude")["id"]
    pool = hub.chat_workers
    sent = []
    closed = []
    monkeypatch.setattr(pool, "send", lambda service, key, turn: sent.append((key, turn)))
    monkeypatch.setattr(pool, "close", lambda: closed.append(True))
    with TestClient(app, headers={"X-CCC-UI-Token": TOKEN}) as client:
        response = client.post(f"{BASE}/{chat}/messages?receipt=1", json={"text": "Question"})
        turn = response.json()["turn_id"]
        assert response.json() == {"turn_id": turn} and sent == [(chat, turn)]
        seq = hub.get_chat("demo", chat)["events"][-1]["seq"]

        class OnRead:
            def wait(self, timeout):
                hub._add_chat_event("demo", chat, turn, "text", "Answer")
                hub._finish_chat_turn("demo", chat, turn, "DONE")
                return True

        monkeypatch.setattr(pool, "watch", lambda key: OnRead() if key == chat else None)
        result = client.get(f"{BASE}/{chat}?watch=1&after={seq}").json()
        assert result["watching"] and not result["running"]
        assert [e["text"] for e in result["events"]] == ["Answer"]
        assert not client.get(f"{BASE}/{chat}?watch=1&after={result['events'][-1]['seq']}").json()["events"]
    assert closed == [True]


def test_stream_usage_has_per_turn_thinking_and_no_stale_duration():
    stream = ClaudeStream()
    stream.api_ms, stream.api_session = 800, "same"
    meter = ClaudeUsage()
    meter.performance = dict(duration_api_ms=1100, thinking_tokens=41)
    meter.total = dict(output_tokens=16, output_tokens_details=dict(thinking_tokens=5))
    stream.timing(meter, "same", resumed=True, reused=True)
    assert meter.performance == dict(duration_api_ms=300, thinking_tokens=5, reused_process=True)
    meter.performance["duration_api_ms"] = 200
    meter.total = {}
    stream.timing(meter, "same", resumed=True, reused=True)
    assert meter.performance == dict(reused_process=True)
    meter.performance["duration_api_ms"] = 400
    stream.timing(meter, "same", resumed=True, reused=False)
    assert meter.performance == dict(reused_process=False, duration_api_ms=200)
    meter.performance["duration_api_ms"] = 900
    stream.timing(meter, "another", resumed=True, reused=False)
    assert meter.performance == dict(reused_process=False)


def test_followup_scopes_new_verified_data_to_previously_edited_code(bridge):
    from test_long_memory import note

    from ccc_mcp.core.code_brief import incremental_edit

    bridge.authorize_project_web("demo", "demo")
    key = bridge.create_chat("demo", "claude")["id"]
    note(bridge, 1, "Build a converter", key=key, files=["convert.py", "test_convert.py"])
    chat = dict(project_id="demo", id=key)
    turn = dict(id="next", encodings={"records.tsv": "UTF-8"})
    request = "離線更新 convert.py 和 test_convert.py。讀 records.tsv 的 buyer_id 欄位。"
    assert bridge._local_followup(chat, turn, request)
    assert "buyer_id" in incremental_edit(request)
    assert not bridge._local_followup(chat, turn, request.replace("離線", ""))
    assert not bridge._local_followup(chat, turn, "離線改 records.tsv")
    assert not bridge._local_followup(chat, turn, request.replace("convert.py", "other.py"))
    assert not bridge._local_followup(chat, dict(id="next"), request)
    note(bridge, 2, "Failed, requires review", key=key, status="FAILED")
    assert not bridge._local_followup(chat, turn, request)


def test_only_verified_tool_free_requests_skip_file_attribution(bridge, monkeypatch):
    from ccc_mcp.core import conversation_memory

    bridge.authorize_project_web("demo", "demo")
    monkeypatch.setattr(bridge, "_tool_installed", lambda tool: True)
    key = bridge.create_chat("demo", "claude")["id"]
    calls = []

    def capture(*args, **kwargs):
        calls.append("scan")
        return {}

    def command(chat, *args):
        calls.append("no tools" if chat.get("text_only") else "tools")
        return [sys.executable, "-c", "import sys; sys.stdin.read()"]

    def reply(process, *args, **kwargs):
        calls.append("reply")
        process.communicate(timeout=8)
        return "DONE", None, "ok"

    monkeypatch.setattr(bridge, "_chat_snapshot", capture)
    monkeypatch.setattr(bridge, "chat_command", command)
    monkeypatch.setattr(bridge, "_follow_chat", reply)
    for expected in (["no tools", "reply"], ["tools", "scan", "reply", "scan"]):
        calls.clear()
        turn = bridge.send_chat_message("demo", key, "不用工具。還記得會議時間嗎？", spawn=False)
        bridge.run_chat_turn(turn["turns"][-1]["id"])
        assert calls == expected
        assert bridge.get_chat("demo", key)["turns"][-1]["status"] == "DONE"
        monkeypatch.setattr(conversation_memory, "text_context", lambda *a, **kw: None)


def test_offline_prefix_budget_tracks_cache_reuse_and_resets():
    from ccc_mcp.core.code_brief import prefix_budget

    def sample(used, hits):
        return {"context": {"used": used}, "turn": {"input": 100, "cached": hits}}

    hot, cold = sample(55000, 91), sample(55000, 20)
    default = prefix_budget([hot])
    assert prefix_budget([hot, sample(45000, 95)])[0] > 55000
    assert prefix_budget([cold, sample(45000, 10)])[0] < default[0]
    assert prefix_budget([cold, sample(56000, 20)]) == default
    assert prefix_budget([hot, sample(45000, 20)]) == default
    assert prefix_budget([cold, {"context": {"used": 33000}}]) == default


def test_offline_enum_values_preserve_local_routing_without_masking_real_lookups():
    from ccc_mcp.core.chat import needs_work_history

    request = "離線更新 import.py 與 test_import.py，來源只接受 Task Board 或 MCP-Local，列出差異（MCP-Local 比對 Task Board）。"
    assert not needs_work_history(request)
    assert not needs_work_history("Offline edit rows.py. Field kind accepts only goal or task, reject others.")
    for extra in ("讀取上次任務", "查看專案紀錄", "用 MCP 查資料", " Use get_context.",
                  " (History vs Task Board)", "先看 goal 的結果"):
        assert needs_work_history(request + extra)
    assert needs_work_history(request.replace("離線", ""))
    assert needs_work_history("offline mode accepts only read history or run task, check now")


def test_edit_advice_keeps_exact_names_and_checks_ordinal_assumptions_only_for_counts():
    from ccc_mcp.core.code_brief import incremental_edit

    for text in ("分組列出每個部門的 customer_id 欄位和筆數", "Count duplicates by field customer_id"):
        hint = incremental_edit(text)
        assert "customer_id" in hint and "nonconsecutive" in hint
    assert "nonconsecutive" not in incremental_edit("更新介面顏色")


def test_separate_input_and_output_contracts_dont_invent_a_second_input_field():
    from ccc_mcp.core.code_brief import incremental_edit

    separate = "輸入 sku,unit,qty。輸出 sku，description，total。"
    assert "exact input keys" in incremental_edit(separate)
    assert "exact input keys" not in incremental_edit("傳入 id,lat,lng。")


def test_reuse_hint_requires_every_file_to_match_the_last_native_edit(bridge, monkeypatch):
    from ccc_mcp.core.code_brief import verified_edit_inputs

    hashes = {"order.py": digest(b"v1"), "tests.py": digest(b"assert")}
    changes = [dict(path=path, sha256=sha, edit_id="T1") for path, sha in hashes.items()]
    monkeypatch.setattr(bridge, "latest", lambda pid: {"snapshot": {"workspace_changes": changes}})
    assert verified_edit_inputs(bridge, "demo", "T1", hashes)
    assert not verified_edit_inputs(bridge, "demo", "T2", hashes)
    assert not verified_edit_inputs(bridge, "demo", "T1", {})
    assert not verified_edit_inputs(bridge, "demo", "T1", hashes | {"new.py": None})
    assert not verified_edit_inputs(bridge, "demo", "T1", hashes | {"order.py": digest(b"manual")})
    changes.append(dict(changes[0], edit_id="edit-from-host"))
    assert not verified_edit_inputs(bridge, "demo", "T1", hashes)


def test_high_hit_rate_can_keep_a_large_prefix_but_not_across_a_window_change():
    from ccc_mcp.core.code_brief import prefix_budget

    def event(used, size, cached):
        return dict(context=dict(used=used, window=size), turn=dict(input=100, cached=cached))

    recent = event(87500, 1000000, 92)
    older = event(75000, 1000000, 96)
    assert 87500 < prefix_budget([recent, older])[0] < 150000
    assert prefix_budget([recent, event(75000, 200000, 96)])[0] < 87500
    assert prefix_budget([recent, event(75000, 1000000, 81)])[0] < 87500
    assert prefix_budget([event(87500, 200000, 92), event(75000, 200000, 96)])[0] < 87500
    assert prefix_budget([event(87500, 10**9, 92), event(75000, 10**9, 96)])[0] <= 128000


def test_project_chat_keeps_builtin_tools_warm_until_authorization_changes(bridge, monkeypatch):
    import json

    from ccc_mcp.core import chat_stream

    bridge.authorize_project_web("demo", "demo")
    monkeypatch.setattr(bridge, "_tool_installed", lambda tool: True)
    monkeypatch.setattr(chat_stream, "options", lambda exe: b"--input-format")
    key = bridge.create_chat("demo", "claude")["id"]
    pool = bridge.chat_stream = ClaudeStream()
    seen = []

    def command(chat, *args):
        seen.append(set(chat["servers"]))
        argv = [sys.executable, "-u", "-c", CLI]
        return argv + (["--resume", chat["session_id"]] if chat["session_id"] else [])

    def ask(text):
        turn = bridge.send_chat_message("demo", key, text, spawn=False)["turns"][-1]["id"]
        bridge.run_chat_turn(turn)
        assert bridge.get_chat("demo", key)["turns"][-1]["status"] == "DONE"
        usage = bridge.store.one("SELECT text FROM chat_events WHERE turn_id=? AND kind='usage'", (turn,))
        return pool.process, json.loads(usage["text"])["performance"]["reused_process"]

    monkeypatch.setattr(bridge, "chat_command", command)
    try:
        first, reused = ask("請查詢我的專案紀錄")
        assert first and not reused
        assert ask("上一份任務的驗證紀錄呢？") == (first, True)
        access = bridge.get_project_access("demo")
        monkeypatch.setattr(bridge, "get_project_access", lambda pid: dict(access, authorization_id="changed"))
        second, reused = ask("最近的專案紀錄呢？")
        assert second and second is not first and not reused
        assert first.wait(timeout=5) == 0
        assert seen == [{"ccc-mcp"}] * 3
    finally:
        pool.close()


def test_stream_compares_effective_environment_and_restarts_on_change(tmp_path):
    import os

    stream = ClaudeStream()
    command = [sys.executable, "-u", "-c", CLI]

    def run(env):
        p = stream.submit(command, tmp_path, env, "abcdefgh", "test")
        assert "abcdefgh" in stream.lines.get(timeout=10)
        stream.session = "abcdefgh"
        return p

    try:
        first = run(None)
        assert run(dict(os.environ)) is first and stream.reused
        assert run(dict(os.environ, CCC_TEST_NEW_ENV="1")) is not first and not stream.reused
        assert first.wait(timeout=5) == 0
    finally:
        stream.close()


def test_numeric_output_contract_separates_reply_format_from_code_and_precision():
    from ccc_mcp.core.code_brief import output_contract

    for prompt in ("算出合計，只回結果整數。", "請只答一個整數", "Answer with only an integer."):
        assert "agreed unit" in output_contract(prompt, first=False)
    for prompt in ("修改 shipping.py，函式只回整數，請解釋做法", "請不要只回整數", "回答兩個數字"):
        assert "agreed unit" not in output_contract(prompt, first=False)
    for prompt in ("修改 shipping.py，重量以公斤輸入，四捨五入到整公克", "Update billing.ts, round to cents"):
        hint = output_contract(prompt, first=False)
        assert "before rounding" in hint and "unless" in hint
    assert not output_contract("請做一份數據簡報，數字四捨五入", first=True)


def test_counting_unit_checks_are_scoped_to_relationship_counts():
    from ccc_mcp.core.code_brief import output_contract

    for prompt in ("新增 billing.py 計算每張訂單與收據的配對數，收據按店家編號。",
                   "Update users.go to count distinct customers in this join.",
                   "新增 query.rs，查詢跨倉庫可匹配數量"):
        hint = output_contract(prompt, first=False)
        assert "distinct keys" in hint and "one-use limits" in hint
    for prompt in ("改 invoice.py 的收據數量", "請在 join.py 說明操作方式", "配對結果做一張計數圖"):
        assert not output_contract(prompt, first=False)


def test_extending_code_checks_existing_contracts_without_freezing_extra_fields():
    from ccc_mcp.core.code_brief import output_contract

    for prompt in ("把退貨流程接到 checkout.ts", "Wire the event handler in mail.go"):
        hint = output_contract(prompt, first=False)
        assert "existing project tests" in hint and "Never weaken" in hint
        assert "fixtures" not in hint
    for prompt in ("在 test_cart.py 補測退貨", "Add a test case in billing.test.ts"):
        hint = output_contract(prompt, first=False)
        assert "valid fixtures" in hint and "requires the exact set" in hint
        assert "Keep existing assertions" in hint
    for prompt in ("整合投影片，增加一頁測試案例", "解釋 mail.go 的寄送流程"):
        assert not output_contract(prompt, first=False)
    exact = output_contract("讀取 test_cart.py，計算整合測試數量，只回整數。", first=False)
    assert "only the integer" in exact and "fixtures" not in exact and "project tests" not in exact


def test_incremental_guidance_batches_only_safe_work_at_session_start():
    from ccc_mcp.core.code_brief import output_contract

    prompt = "在 billing.py 新增折扣函式"
    first = output_contract(prompt, first=True)
    assert "when allowed" in first and "Preserve user edits" in first
    assert "pending handoffs" in first and "exact output" in first
    assert not output_contract(prompt, first=False)


def test_chat_flags_reuse_only_verified_executable(bridge, tmp_path, monkeypatch):
    from ccc_mcp.core import chat_stream

    cli = tmp_path / "example"
    cli.write_bytes(b"version1")
    probes = []
    flags = b"--input-format --system-prompt-snapshot"

    def probe(path):
        probes.append(path)
        return flags + b" private text" if len(probes) == 1 else b"--input-format"

    monkeypatch.setattr(chat_stream, "options", probe)
    assert flags in chat_stream.supported_options(bridge, cli)
    chat_stream._flags.cache_clear()  # another room has its own Python process
    assert chat_stream.supported_options(bridge, cli) == flags
    assert len(probes) == 1
    cli.write_bytes(b"updated executable")
    assert chat_stream.supported_options(bridge, cli) == b"--input-format"
    assert len(probes) == 2


def test_new_room_can_use_a_blank_worker_without_sharing_a_session(bridge, tmp_path, monkeypatch):
    from test_chat import install_chat_cli

    install_chat_cli(tmp_path, monkeypatch)
    bridge.authorize_project_web("demo", "demo")
    pool = bridge.chat_workers = ChatWorkers(idle=30)
    try:
        keys = []
        processes = []
        for message in ("Lighthouse Azure", "Ceramic kiln"):
            key = bridge.create_chat("demo", "claude")["id"]
            keys.append(key)
            bridge.send_chat_message("demo", key, message)
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                response = bridge.get_chat("demo", key)
                if not response["running"] and pool.standby:
                    break
                time.sleep(.05)
            assert response["turns"][-1]["status"] == "DONE"
            assert any(message in e["text"] for e in response["events"] if e["kind"] == "text")
            assert pool.standby and pool.standby.turn is None
            processes.append(pool.standby.process)
        assert pool.workers[keys[0]].process is not processes[0]
        assert pool.workers[keys[1]].process is processes[0]
        assert not any("Lighthouse Azure" in e["text"] for e in response["events"])
        assert len(bridge.store.all("SELECT * FROM chat_turns")) == 2
    finally:
        pool.close()
    assert processes[1].wait(timeout=12) == 0


def test_short_values_do_not_override_real_work():
    from ccc_mcp.core.chat_brief import answer_only

    assert answer_only("測試環境的通知間隔是幾秒？只回數字。")
    assert answer_only("What is the deposit? Reply only with the amount.")
    assert answer_only("预约上限改为五位。只回答人数。")
    assert not answer_only("專案規則裡的上限是多少？只回數字。")
    assert answer_only("專案規則裡的上限是多少？只回數字。", project_rule=True)
    for text in (
        "請把看板改成深色。只回覆顏色。",
        "報名上限改成五人。幫我改檔，完成後只回覆結果。",
        "做一張橫幅，背景改成灰色。只回覆色碼。",
        "執行測試環境的驗證。只回數字。",
        "查一下有幾人？只寫數字。",
        "執行腳本會出錯嗎？只回是或否。",
        "How many tests pass? Run the suite and reply only with the number.",
        "Change the site theme. Return only the name.",
        "請開啟工具。只回覆成功。",
        "請實作之前討論的需求，現在好嗎？只回一個字。",
    ):
        assert not answer_only(text), text


def test_value_declarations_and_requests_for_verification_have_different_intent():
    from ccc_mcp.core.chat_brief import answer_only, stated_value

    refs = [{"kind": "chat statement", "excerpt": "備份路徑在 archives/monthly。"}]
    assert stated_value("備份路徑在 archives/monthly。", [])
    assert stated_value("備份路徑是什麼？只回路徑。", refs)
    assert not stated_value("備份路徑是什麼？只回路徑。", [])
    assert not stated_value("帳單路徑是什麼？只回路徑。", refs)
    assert stated_value("测试环境 最大连接数为 52 个。", [])
    assert stated_value("test environment LIMIT=318", [])
    assert stated_value("測試環境容量為 3 GB，備援環境容量為 6 GB。", [])
    assert not stated_value("測試環境容量為 3 GB，請查看備援環境容量。", [])
    assert answer_only("起訖日期是幾號？按 MM-DD,MM-DD 回答。")
    for prompt in (
        "請建立備份路徑 archives/monthly。",
        "備份路徑移到 archives/weekly。",
        "備份路徑實際在哪？只回路徑。",
        "幫我檢查備份路徑是什麼？只回路徑。",
        "查一下備份路徑是什麼？只回路徑。",
        "測試環境執行次數為 2。",
        "verify that current LIMIT=318",
        "set LIMIT=318",
        "run tests, reply only with the number",
    ):
        assert not stated_value(prompt, refs), prompt
        assert not answer_only(prompt), prompt


def test_bounded_answers_resume_native_work_and_keep_existing_artifacts(tmp_path, monkeypatch):
    from ccc_mcp.core import chat_stream
    from ccc_mcp.service import CCCMCP

    root = tmp_path / "repo"
    root.mkdir()
    hub = CCCMCP(tmp_path / "home")
    hub.register_project(root, "demo")
    hub.authorize_project_web("demo", "demo")
    monkeypatch.setattr(hub, "_tool_installed", lambda tool: True)
    monkeypatch.setattr(chat_stream, "options", lambda exe: b"--input-format --system-prompt-snapshot")
    monkeypatch.setattr("ccc_mcp.adapters.agents.base.native_executable", lambda _: sys.executable)
    stream = hub.chat_stream = ClaudeStream()
    seen = []
    submit = stream.submit

    def record(command, *args, **kwargs):
        seen.append(command)
        return submit([sys.executable, "-u", "-c", CLI, *command[1:]], *args, **kwargs)

    monkeypatch.setattr(stream, "submit", record)

    def ask(key, text):
        turn = hub.send_chat_message("demo", key, text, spawn=False)["turns"][-1]["id"]
        hub.run_chat_turn(turn)
        result = hub.get_chat("demo", key)["turns"][-1]
        assert result["status"] == "DONE", result
        command = seen[-1]
        return command[command.index("--tools") + 1]

    try:
        key = hub.create_chat("demo", "claude")["id"]
        assert ask(key, "門票上限是六張。只回數字。") == ""
        first = stream.process
        assert ask(key, "兩人最多能買幾張？只回數字。") == ""
        assert first is stream.process
        assert "Edit" in ask(key, "實作購票上限，新增檔案並執行測試。")
        assert "--resume" in seen[-1] and "--system-prompt" not in seen[-1]
        assert first is not stream.process
        notice = hub.create_chat("demo", "claude")["id"]
        assert ask(notice, "測試環境的保留期為 14 天。") == ""
        assert "Read" in ask(notice, "幫我查設定檔的保留期，確認是否套用。")
        (root / "rates.txt").write_text("limit=6", encoding="utf-8")
        other = hub.create_chat("demo", "claude")["id"]
        assert "Read" in ask(other, "門票上限是多少？只回數字。")
        assert "Read" in ask(other, "測試環境的保留期為 14 天。")
    finally:
        stream.close()
