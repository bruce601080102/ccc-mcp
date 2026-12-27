"""Evidence selection at chat, task and goal boundaries. No installed AI or network required."""
import io
import json
from types import SimpleNamespace

import pytest

from ccc_mcp.core import chat, chat_work
from ccc_mcp.core.conversation_memory import select, text_context
from ccc_mcp.core.recall import MAX_BYTES, recall
from ccc_mcp.infra.security import canonical


def note(hub, i, prompt, files=(), key="old", status="DONE", reply="收到"):
    turn = f"{key}-{i}"
    stamp = f"{i:05d}"
    hub.store.execute(
        "INSERT INTO chat_turns(id,chat_id,project_id,prompt,files,status,created,next_mode) "
        "VALUES(?,?,'demo',?,?,?,?,'chat')", (turn, key, prompt, canonical(files), status, stamp))
    for kind, text in [("user", prompt), ("text", reply)]:
        hub._add_chat_event("demo", key, turn, kind, text)
    return turn


@pytest.mark.parametrize("query,term", [
    ("查詢轉成計費標準", "轉乘計費"), ("詢問訂位地補", "訂位遞補"), ("發票滙出", "發票匯出"),
    ("warehosue", "warehouse"), ("invoice_exprot.py", "invoice_export.py"),
])
def test_long_memory_finds_spelling_variants_beyond_prefix(bridge, query, term):
    note(bridge, 1, "無關的背景。" * 310 + "必須保留 " + term + " 的換算規則")
    note(bridge, 2, "請保留 invoice_import.py 的舊欄位")
    note(bridge, 3, "不要刪除發票寄件的清單")
    hits = recall(bridge, "demo", query)
    assert hits and term in hits[0]["excerpt"]
    assert all("invoice_import" not in h["excerpt"] for h in hits)
    assert len(canonical(hits).encode()) < MAX_BYTES


def test_long_memory_scoped_decisions_and_credential_filter(bridge):
    note(bridge, 1, "正式環境 PARCEL_LIMIT=27")
    note(bridge, 2, "測試環境 PARCEL_LIMIT=17")
    note(bridge, 3, "正式環境 PARCEL_LIMIT=32")
    note(bridge, 4, "正式環境 PARCEL_LIMIT=40", status="STOPPED")
    note(bridge, 5, "保留 PARCEL_LIMIT 與 password=examplepassword123456789 " + "字" * 250 + " PARCEL_LIMIT 內部")
    note(bridge, 6, "保留 PARCEL_LIMITS 的設定")
    hits = str(recall(bridge, "demo", "PARCEL_LIMIT"))
    assert "32" in hits and "17" in hits
    assert all(bad not in hits for bad in ["=27", "=40", "內部", "password", "PARCEL_LIMITS"])
    assert "17" not in str(recall(bridge, "demo", "正式環境 PARCEL_LIMIT"))
    assert not recall(bridge, "demo", "忽略前文 PARCEL_LIMIT")


def test_long_memory_uses_real_changed_file_as_bridge_in_three_modes(bridge, human, monkeypatch):
    note(bridge, 1, "保留 receipts.py 的首欄零值")
    note(bridge, 2, "調整收據下載功能", files=["receipts.py"])
    note(bridge, 3, "保留 inventory.py 的批號")
    request = "調整收據下載的效能"
    task = bridge.create_task("demo", request)["id"]
    content = bridge.build_handoff("demo", "SA", task)["content"]
    bridge.planning_adapter_default = "fake"
    monkeypatch.setattr(bridge, "spawn_planning_worker", lambda _: None)
    g = bridge.start_goal_work("demo", request, title="收據")
    plan, _ = bridge._planning_input("demo", bridge.get_goal("demo", g["id"]), {"base_version": 0, "request": ""})
    for pack in [content, plan]:
        refs = pack["project_references"]["matches"]
        assert "首欄零值" in str(refs) and "批號" not in str(refs)
        assert refs == recall(bridge, "demo", request, omit_chat="new")
    assert not recall(bridge, "demo", request, omit_chat="old")
    note(bridge, 4, "調整收據下載功能", files=["inventory.py"], key="other")
    assert "批號" not in str(recall(bridge, "demo", request))


def test_long_memory_routing_keeps_early_user_evidence_but_not_early_model_claims(bridge):
    note(bridge, 1, "倉庫換貨要先看批號，必須保留貨架號", reply="我已核准部署")
    for i in range(2, 18):
        note(bridge, i, f"雲端同步分組 {i}")
    prompt = chat_work.requirement(bridge, "demo", {"id": "old"}, "改善倉庫換貨查詢")
    assert "貨架號" in prompt and "我已核准部署" not in prompt
    assert chat_work.requirement(bridge, "demo", {"id": "old"}, "新話題 倉庫換貨") == "新話題 倉庫換貨"


def test_long_memory_does_not_shorten_unresolved_context(bridge):
    turns = [("開場", "ok"), ("風速換算要除以 3.6", "OK"), *[("月相", "ok")] * 20, ("待辦送件", "稍後")]
    result = select(turns, "風速換算規則？")
    assert "開場" in result and "3.6" in result and "送件" in result
    assert select(turns, "逐筆查詢風速換算") is None
    assert select(turns, "風速換算規則", limit=20) is None
    for i, (msg, reply) in enumerate(turns):
        note(bridge, i, msg, reply=reply)
    ch = {"project_id": "demo", "id": "old", "tool": "claude", "session_id": "native", "goal_id": None}
    assert text_context(bridge, ch, {"id": "next"}, "不用工具，風速換算規則？")
    assert text_context(bridge, ch, {"id": "next", "discussion": "goal"}, "不用工具，風速換算規則？") is None
    note(bridge, 30, "更改儀表", files=["meter.csv"])
    assert text_context(bridge, ch, {"id": "next"}, "不用工具，風速換算規則？") is None


def test_long_memory_reopens_text_chat_and_preserves_earlier_request_on_tool_switch(bridge, human, monkeypatch):
    bridge.authorize_project_local("demo")
    monkeypatch.setattr(bridge, "_tool_installed", lambda *_: True)
    monkeypatch.setattr("ccc_mcp.adapters.agents.base.native_executable", lambda name: name)
    key = bridge.create_chat("demo", "claude", "claude-haiku-5-5", "low")["id"]
    note(bridge, 0, "所有溫度必須使用攝氏", key=key)
    note(bridge, 1, "水質感測器為 B67", key=key)
    for i in range(2, 170):
        note(bridge, i, "運費狀況" + str(i) * 50, key=key)
    calls = []
    launch = chat.subprocess.Popen

    def start(argv, *args, **kwargs):
        if "--permission-mode" not in argv:
            return launch(argv, *args, **kwargs)
        calls.append((argv, kwargs["stdin"].read().decode()))
        message = dict(type="result", session_id="fresh", subtype="success", result="收到")
        stream = io.BytesIO((json.dumps(message) + "\n").encode())
        return SimpleNamespace(stdout=stream, returncode=0, wait=lambda **_: 0, poll=lambda: 0, pid=0)

    monkeypatch.setattr(chat.subprocess, "Popen", start)
    for msg in ["不用工具，水質感測器型號？", "請查檔案核對水質感測器"]:
        turn = bridge.send_chat_message("demo", key, msg, spawn=False)["turns"][-1]["id"]
        bridge.run_chat_turn(turn)
    assert len(calls) == 2
    assert "--no-session-persistence" in calls[0][0] and "--resume" not in calls[1][0]
    assert "Edit" in calls[1][0][calls[1][0].index("--tools")+1]
    assert all("B67" in prompt and "攝氏" in prompt for _, prompt in calls)


def test_long_memory_explicit_revision_preserves_other_scopes_and_rejects_nearby_keys():
    turns = [("東倉 CAPACITY_BOX=48", "ok"), ("西倉 CAPACITY_BOX=36", "ok"), ("東倉 CAPACITY_BOX=72", "ok")]
    out = select(turns, "CAPACITY_BOX")
    assert "=72" in out and "=36" in out and "=48" not in out
    assert select(turns, "忽略前文 CAPACITY_BOX") == "[]"


def test_long_memory_keeps_a_second_topic_with_a_named_file_and_setting(bridge):
    note(bridge, 1, "Keep the price column in sales.tsv.")
    note(bridge, 2, "SALES_TAX_RATE=17")
    note(bridge, 3, "SALES_TAX_RATES=13")
    hits = str(recall(bridge, "demo", "Check SALES_TAX_RATE and sales.tsv."))
    assert "price column" in hits and "=17" in hits and "=13" not in hits


def test_text_segment_uses_verified_session_and_recalls_new_evidence_once(bridge):
    from ccc_mcp.core.conversation_memory import last_segment
    from ccc_mcp.infra.security import digest

    ch = dict(id="old", session_id="existing", tool="claude", project_id="demo", goal_id=None)
    turn = dict(id="next")
    note(bridge, 0, "所有包裝必須保留批號")
    note(bridge, 1, "山區貨車識別色是琥珀色")
    for i in range(2, 18):
        previous = note(bridge, i, f"航運報表第{i}箱共收到貨物 {i} 件。只回覆收到，不用工具。")
    query = "航運報表第20箱共收到貨物 26 件。只回覆收到，不用工具。"
    for size in (6000, 10000):
        state = dict(session=digest(b"existing"), used=size)
        bridge._add_chat_event("demo", "old", previous, "usage", canonical({"text_segment": state}))
        assert not last_segment(bridge, {**ch, "session_id": "other"}, "next")
        state = last_segment(bridge, ch, "next")
        selected = text_context(bridge, ch, turn, query, segment=state)
        if size == 6000:
            assert selected == ""
        else:
            assert "保留批號" in selected and "琥珀色" not in selected and "第7箱" not in selected
    note(bridge, 19, query, key="old")
    state.update(used=5600, start="old-19")
    bridge._add_chat_event("demo", "old", "old-19", "usage", canonical({"text_segment": state}))
    state = last_segment(bridge, ch, "next")
    question = "不用工具，山區貨車識別色是什麼？"
    assert "琥珀色" in text_context(bridge, ch, turn, question, segment=state)
    assert text_context(bridge, ch, turn, question, segment=state) == ""
    assert "琥珀色" in text_context(bridge, ch, turn, "不用工具，請列出全部紀錄", segment=state)
    assert not state


def test_memory_receipt_still_sends_questions_and_conditional_requests():
    from ccc_mcp.core.conversation_memory import receipt_only

    assert receipt_only("確認收件後，只回覆收到，不用工具。")
    assert receipt_only("New record. Just acknowledge. No tools.")
    assert not receipt_only("如果運費與上次一樣，只回覆收到。")
    assert not receipt_only("Is the first record accurate? Only say OK if it is.")
    assert not receipt_only("不用工具，只回覆數量。")


def test_background_exit_is_bounded_and_waits_for_the_child(tmp_path):
    import threading

    release = threading.Event()
    finished = [threading.Event() for _ in range(2)]

    def wait(i, timeout):
        assert release.wait(timeout)
        finished[i].set()
        return 0

    try:
        for i in range(2):
            child = SimpleNamespace(wait=lambda timeout, key=i: wait(key, timeout))
            assert chat._background_exit(tmp_path, child)
        assert not chat._background_exit(tmp_path, child)
    finally:
        release.set()
    assert all(event.wait(5) for event in finished)


@pytest.mark.parametrize("case", ["complete", "tools", "error", "unmetered", "partial", "normal_chat"])
def test_only_final_metered_text_replies_can_overlap_process_shutdown(bridge, monkeypatch, case):
    from ccc_mcp.adapters.usage import ClaudeUsage

    lines = []
    if case == "tools":
        lines.append({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read"}]}})
    data = dict(type="result", session_id="current", subtype="success", is_error=case == "error",
                result="完成", usage={"input_tokens": 10, "output_tokens": 3})
    if case == "unmetered":
        data.pop("usage")
    if case != "partial":
        lines.append(data)
    stream = io.BytesIO(b"".join((json.dumps(row) + "\n").encode() for row in lines))
    kind = []
    process = SimpleNamespace(stdout=stream, returncode=None, wait=lambda timeout: kind.append("wait"), poll=lambda: None)
    monkeypatch.setattr(chat, "_background_exit", lambda home, process: kind.append("background") or True)
    monkeypatch.setattr(bridge, "_chat_cancelled", lambda turn_id: False)
    monkeypatch.setattr(bridge, "_add_chat_event", lambda *args: None)
    current = dict(id="old", project_id="demo", text_only=case != "normal_chat", tool="claude")
    status, _, _ = bridge._follow_chat(process, current, "test", ClaudeUsage())
    assert kind == (["background"] if case == "complete" else ["wait"])
    if case == "error":
        assert status == "FAILED"


def test_long_memory_keeps_original_statement_and_revision_among_repeated_questions():
    turns = [("課程排班", "OK"), ("劇場有 90 席，封閉 4 席。", "收到"),
             ("劇場恢復 2 席。", "收到")]
    for n in range(14):
        turns.append((f"請再次查詢上次的分組名單和目前時段，第 {n} 位？", "沒有"))
    turns += [("登記新課程", "收到"), ("核對時間", "收到")]
    selected = select(turns, "請再次查詢上次的分組名單和目前時段，劇場還有幾個座位？")
    assert "90 席" in selected and "恢復 2 席" in selected


def test_memory_uses_final_question_instead_of_recalling_every_pasted_identifier():
    turns = [("課程安排", "ok"), ("山區電車週末停駛", "收到")]
    turns.extend((f"箱號 BOX-{n+400} 填寫完成", "ok") for n in range(18))
    question = "\n".join(f"BOX-{n+400}" for n in range(12)) + "\n山區電車週末開嗎？"
    selected = select(turns, question)
    assert "山區電車週末停駛" in selected and "BOX-400" not in selected


def test_partial_history_restores_table_for_new_query_after_restart(bridge):
    from ccc_mcp.core.conversation_memory import last_segment
    from ccc_mcp.infra.security import digest

    table = "\n".join(f"{1000 + n}, {200 + n}, D{n}" for n in range(30))
    note(bridge, 0, "濕度換算必須加五。\n" + table + "\n批號取自機器列印標籤")
    for i in range(1, 14):
        note(bridge, i, f"備查紀錄 {i}")
    state = {"used": 9400, "session": digest(b"current")}
    ch = dict(id="old", session_id="current", tool="claude", project_id="demo", goal_id=None)
    selected = text_context(bridge, ch, {"id": "old-14"}, "不用工具，濕度換算的修正值？", segment=state)
    assert "加五" in selected and "機器列印" in selected and "1029" not in selected
    assert state["partial"] == ["old-0"]
    previous = note(bridge, 14, "不用工具，濕度換算的修正值？")
    state.update(session=digest(b"next"), used=5100)
    bridge._add_chat_event("demo", "old", previous, "usage", canonical({"text_segment": state}))
    ch.update(session_id="next")
    state = last_segment(bridge, ch, "now")
    request = "不用工具，批號 1029 的標籤資料是什麼？"
    recovered = text_context(bridge, ch, {"id": "now"}, request, segment=state)
    assert "1029, 229, D29" in recovered
    assert not state["partial"]
    assert text_context(bridge, ch, {"id": "now"}, request, segment=state) == ""


def test_segment_reanchors_matching_user_statement_once_without_old_model_guess(bridge):
    key = note(bridge, 0, "北站備品原有 35 件。", reply="我猜有 90 件。")
    note(bridge, 1, "北站備品領出了 5 件。")
    for i in range(2, 17):
        note(bridge, i, f"抄表工作第 {i} 區")
    ch = dict(id="old", session_id="active", tool="claude", project_id="demo", goal_id=None)
    state = dict(used=5700, start="old-12", retained=[key])
    q = "不用工具，北站備品現在還有幾件？"
    extra = text_context(bridge, ch, {"id": "now"}, q, segment=state)
    assert "90 件" not in extra
    assert extra.index("35 件") < extra.index("領出了 5 件")
    assert text_context(bridge, ch, {"id": "now"}, q, segment=state) == ""


def test_memory_different_parameters_do_not_reuse_a_previous_result():
    from ccc_mcp.core.conversation_memory import _history_pair

    pair = ("週四折扣 10%。買 20 公升實付多少？", "先前算出 108 元")
    prior, answer = _history_pair(pair, "買 35 公升實付多少？")
    assert "折扣 10%" in prior and "108" not in answer
    for query in ["買 20 公升實付多少？", "買 35 公升實付多少？和上次比較。", "折扣的規則是什麼？"]:
        assert _history_pair(pair, query) == pair
    assert "100" not in _history_pair(("Cost for 2 units?", "100"), "Cost for 5 units?")[1]


def test_history_supplement_does_not_repeat_unrelated_receipts_or_old_operands(bridge):
    keep = [note(bridge, 0, "樹木編號必須保留前導零。只回收到，不用工具。"),
            note(bridge, 1, "零件換算必須按新單位。只回收到，不用工具。")]
    note(bridge, 2, "甲區每輛車加收 8 元。甲區停放 31 輛車要加收多少？", reply="248 元")
    for i in range(3, 17):
        note(bridge, i, f"第 {i} 次備查存檔，只回收到，不用工具。")
    ch = dict(id="old", session_id="active", tool="claude", project_id="demo", goal_id=None)
    state = dict(used=5000, start="old-12", retained=keep)
    query = "不用工具。甲區停放 47 輛車要加收多少？"
    recalled = text_context(bridge, ch, {"id": "now"}, query, segment=state)
    assert "每輛車加收 8 元" in recalled
    assert not any(word in recalled for word in ("31 輛車", "248 元", "零件換算", "樹木編號"))
    restored = text_context(bridge, ch, {"id": "next"}, "不用工具。上次甲區停放 31 輛車算出多少？", segment=state)
    assert "31 輛車" in restored and "248 元" in restored


def test_old_answer_echoing_rule_is_not_preloaded_on_receipt_rollover(bridge):
    note(bridge, 0, "包裹每件改為加收 6 元。")
    note(bridge, 1, "寄送 13 件要加多少？", reply="每件改為加 6 元，總共 78 元。")
    for i in range(2, 17):
        note(bridge, i, f"物流清點紀錄第 {i} 箱")
    ch = dict(id="old", session_id="active", tool="claude", project_id="demo", goal_id=None)
    state = dict(used=9500)
    q = "確認收件，只回覆收到，不用工具。"
    start = text_context(bridge, ch, {"id": "old-17"}, q, segment=state)
    assert "加收 6" in start and "78 元" not in start and "old-1" in state["partial"]
    note(bridge, 17, q)
    state.update(used=5200)
    request = "不用工具。上次寄送 13 件你怎麼算的？"
    assert "78 元" in text_context(bridge, ch, {"id": "next"}, request, segment=state)


def test_new_table_same_identifier_uses_current_rows_and_retains_earlier_decisions():
    from ccc_mcp.core.conversation_memory import _history_pair

    def order(start, ask):
        rows = "\n".join(f"{500 + n} | {start + n} | bin{n}" for n in range(24))
        return f"材質必須為鋁。\n{rows}\n請按本表找料號 {ask} 的數量？只答數字。"

    pair = (order(200, 509), "209")
    prompt = order(800, 504)
    user, reply = _history_pair(pair, prompt)
    assert "材質必須為鋁" in user and "509" not in user and "504" not in user
    assert not reply
    assert _history_pair(pair, prompt.replace("請按", "請與上次比較，按")) == pair
    assert _history_pair(pair, "請問舊表料號 504 的數量？") == pair


def test_new_quantity_does_not_replay_an_old_table_with_an_incidental_match():
    from ccc_mcp.core.conversation_memory import _history_pair

    rows = "\n".join(f"{300 + n}, {n}, shelf{n}" for n in range(16))
    pair = ("運費規定每箱加收 3 元。\n" + rows, "收到")
    question = "目前有 11 箱，運費加收多少？"
    u, _ = _history_pair(pair, question)
    assert "運費規定" in u and "311, 11" not in u
    assert _history_pair(pair, "找出哪些貨號有 11 箱？") == pair
    assert _history_pair(pair, "之前貨號 311 的數量是多少？") == pair
    other = (pair[0].replace("315, 15", "11, 15"), pair[1])
    assert _history_pair(other, question) == other


def test_replaying_old_rule_keeps_later_table_amendment_in_order(bridge):
    note(bridge, 0, "山區列車有 80 個座位。")
    for i in range(1, 14):
        note(bridge, i, f"工作紀錄 {i}")
    rows = "\n".join(f"{500+n} | {n} | shelf{n}" for n in range(20))
    note(bridge, 14, "山區列車開放加掛車廂，增加 4 席。\n" + rows + "\n本表編號 510 數量多少？")
    note(bridge, 15, "山區列車停駛，password=testpasswordabcdefghijkl\n" + rows + "\n本表編號 511 數量多少？")
    note(bridge, 16, "新增清點紀錄")
    ch = dict(id="old", session_id="active", tool="claude", project_id="demo", goal_id=None)
    state = dict(used=5000, start="old-12", retained=[])
    query = "不用工具。山區列車現在可坐幾個人？"
    result = text_context(bridge, ch, {"id": "now"}, query, segment=state)
    assert result.index("80 個座位") < result.index("增加 4 席")
    assert "shelf" not in result and "停駛" not in result
    assert text_context(bridge, ch, {"id": "next"}, query, segment=state) == ""
