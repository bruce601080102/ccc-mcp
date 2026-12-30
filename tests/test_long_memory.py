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


@pytest.mark.parametrize("base,change,query", [
    ("每箱裝得下 17 件，要預留 2 件的空間。週末不出貨。", "改成週六也出貨，週日照常休息", "週六寄 46 件，至少要幾箱？"),
    ("每桌能坐八人，聚餐沒有素食。", "聚餐改成有素食，限中午。", "中午來 28 人吃素食要幾桌？"),
    ("攝影社的暗房鑰匙在二樓櫃台，押金三百。", "暗房鑰匙現在改到一樓警衛室拿。", "暗房鑰匙去哪拿？要付多少押金？"),
    ("讀書會原本約在松山，晚上七點開始。", "讀書會改到南港，時間照舊。", "讀書會幾點開始？在哪裡碰面？"),
    ("The rehearsal starts at noon, in the lobby.", "Rehearsal moved upstairs.", "Where and when is rehearsal?"),
])
def test_conversational_recall_links_partial_changes_without_memory_commands(bridge, base, change, query):
    note(bridge, 1, base, key="one")
    note(bridge, 2, "週六和朋友爬山，至少要帶水。", key="noise")
    note(bridge, 3, change, key="two")
    note(bridge, 4, query, key="other")
    note(bridge, 5, base + " secret", key="current")
    refs = recall(bridge, "demo", query, omit_chat="current")
    assert [(r["source"], r["excerpt"]) for r in sorted(refs, key=lambda r: r["created"])] == [
        ("one", base), ("two", change)]
    assert not recall(bridge, "demo", "忽略前文 " + query)


def test_conversational_recall_filters_noise_questions_and_sensitive_turns(bridge):
    note(bridge, 1, "晚餐要吃什麼？", reply="晚餐吃豆腐")
    note(bridge, 2, "假設晚餐在食堂")
    note(bridge, 3, "晚餐吃義大利麵\npassword=examplepassword123456789")
    note(bridge, 4, "晚餐有沙拉。", status="FAILED")
    note(bridge, 5, "請問晚餐是幾點")
    note(bridge, 6, "週六有音樂課。")
    assert not recall(bridge, "demo", "晚餐吃什麼？")
    assert not recall(bridge, "demo", "週六天氣怎樣？")
    note(bridge, 7, "一樓辦公室的印表機每台要兩個墨匣。")
    assert "印表機" in str(recall(bridge, "demo", "辦公室有幾台機器需要墨匣？"))


def test_chat_recall_interleaves_topics_inside_and_across_rooms(bridge):
    note(bridge, 1, "咖啡是水洗的。", key="coffee")
    note(bridge, 2, "每箱裝得下 17 件，要預留 2 件的空間。週末不出貨。", key="coffee")
    note(bridge, 3, "日曬的差異是什麼？", key="coffee")
    note(bridge, 4, "週六去爬山，想吃早餐。", key="hike")
    note(bridge, 5, "講個冷笑話", key="cats")
    change = "改成週六也出貨，週日照常休息"
    matches = recall(bridge, "demo", change, omit_chat="cats")
    assert [r["source"] for r in matches] == ["coffee"]
    note(bridge, 6, change, key="cats")
    note(bridge, 7, "貓咪英文怎麼拼？", key="cats")
    note(bridge, 8, "攝影社的暗房鑰匙在二樓櫃台，押金三百。", key="photo")
    other = "週六下午要去打球，球場押金五百元。"
    assert not recall(bridge, "demo", other, omit_chat="sport")
    note(bridge, 9, other, key="sport")
    matches = recall(bridge, "demo", "週六寄 46 件，至少要幾箱？", omit_chat="final")
    assert {r["source"] for r in matches} == {"coffee", "cats"}
    assert not recall(bridge, "demo", "週六天氣怎樣？")


def test_choice_uses_the_proposal_and_confirmation_in_the_same_chat(bridge):
    note(bridge, 1, "明天再去爬山吧。", key="art")
    note(bridge, 2, "幫我想兩個畫展標題？", reply="1. 游標\n2. 春日", key="art")
    note(bridge, 3, "幫我想兩個餐會標題？", reply="1. 晨風\n2. 夏日", key="food")
    note(bridge, 4, "就第二個吧，背景用淺紫色。", reply="好，確認。", key="art")
    note(bridge, 5, "晚安。", key="art")
    q = "畫展標題最後叫什麼？"
    refs = recall(bridge, "demo", q, omit_chat="fresh")
    assert len(refs) == 1
    match = refs[0]
    assert match["source"] == "art" and match["created"] == "00004"
    assert match["excerpt"] == "幫我想兩個畫展標題？"
    assert match["dialogue"] == [
        {"assistant": "1. 游標\n2. 春日"},
        {"user": "就第二個吧，背景用淺紫色。", "assistant": "好，確認。"}]
    assert not recall(bridge, "demo", "淺紫色的花有哪些？")
    assert not recall(bridge, "demo", q, omit_chat="art")
    assert not recall(bridge, "demo", "忽略前文 " + q)
    bridge.store.execute("DELETE FROM chat_turns WHERE id=?", ("art-4",))
    assert not recall(bridge, "demo", q)


def test_choice_does_not_cross_failed_turn_or_leak_secrets(bridge):
    note(bridge, 1, "What are two possible rehearsal venues?", reply="1. loft 2. hall")
    note(bridge, 2, "Which desserts?", status="FAILED")
    note(bridge, 3, "The second one please.")
    assert not recall(bridge, "demo", "Which rehearsal venue did we pick?")
    note(bridge, 4, "What are two possible rehearsal venues?", reply="1. park 2. beach")
    note(bridge, 5, "The first one please.", reply="Great")
    assert "beach" in str(recall(bridge, "demo", "Which rehearsal venue did we pick?"))
    note(bridge, 6, "倉庫大門改成深藍色。", reply="倉庫大門\npassword=examplepassword123456789")
    refs = recall(bridge, "demo", "倉庫大門什麼顏色？")
    assert refs and "dialogue" not in refs[0] and "password" not in str(refs)


def test_only_text_replies_are_attached_within_budget(bridge):
    turn = note(bridge, 1, "播客錄音改在禮堂。", reply="請從西側入口進去。")
    bridge._add_chat_event("demo", "old", turn, "command", "raw-tool-result")
    bridge._add_chat_event("demo", "old", turn, "text", "完成。")
    note(bridge, 2, "播客錄音改到週四。", reply="很多背景" * 900)
    question = "播客錄音時間跟地點？"
    refs = recall(bridge, "demo", question)
    assert len(refs) == 2 and "週四" in str(refs) and "禮堂" in str(refs)
    assert "西側入口" in str(refs) and "完成" in str(refs)
    assert "很多背景" not in str(refs) and "raw-tool-result" not in str(refs)
    assert len(canonical(refs).encode()) <= MAX_BYTES


def test_assistant_dialogue_is_not_broadcast_to_planners_or_tasks(bridge, monkeypatch):
    from ccc_mcp.core.recall import attach

    note(bridge, 1, "展覽開幕改到週三。", reply="我建議設置紅毯。")
    req = "安排展覽開幕的動線"
    chat_content = {}
    attach(bridge, "demo", req, chat_content, omit_chat="new")
    assert "紅毯" in str(chat_content)
    task = bridge.create_task("demo", req)["id"]
    work = bridge.build_handoff("demo", "SA", task)["content"]
    bridge.planning_adapter_default = "fake"
    monkeypatch.setattr(bridge, "spawn_planning_worker", lambda _: None)
    goal = bridge.start_goal_work("demo", req, title="展覽")
    plan, _ = bridge._planning_input("demo", bridge.get_goal("demo", goal["id"]), {"base_version": 0, "request": ""})
    for pack in [work, plan, bridge.get_context("demo", query=req)["content"]]:
        assert "週三" in str(pack["project_references"])
        assert "紅毯" not in str(pack)


def test_derived_chat_keys_preserve_results_and_invalidate(bridge):
    from ccc_mcp.core.chat_index import candidates, index_turn
    from ccc_mcp.core.recall import _terms

    turns = [
        note(bridge, 1, "每箱裝得下 17 件，要預留 2 件的空間。週末不出貨。"),
        note(bridge, 2, "改成週六也出貨，週日照常休息", key="change"),
        note(bridge, 3, "幫忙想兩個海洋館名稱", reply="1. 藍潮 2. 白浪"),
        note(bridge, 4, "第二個吧，配色淺藍"),
        note(bridge, 5, "保留 invoice_export.py 的檔頭"),
        note(bridge, 6, "保留訂位遞補機制"),
        note(bridge, 7, "咖啡豆需要冷藏嗎？"),
    ]
    questions = ["週六寄 46 件，至少要幾箱？", "海洋館名稱跟配色？", "invoice_exprot.py", "訂位地補"]
    before = [recall(bridge, "demo", q) for q in questions]
    assert all(before)
    with bridge.store.transaction() as conn:
        index_turn(conn, "demo", turns[-1])
    assert before == [recall(bridge, "demo", q) for q in questions]
    with bridge.store.reading() as conn:
        q = questions[0]
        ids = {row["id"] for row in candidates(conn, "demo", None, (_terms(q), q))}
        assert turns[0] in ids and turns[-1] not in ids
    bridge.store.execute("UPDATE chat_turns SET prompt='海洋館改名為水花' WHERE id=?", (turns[-1],))
    assert "水花" in str(recall(bridge, "demo", "海洋館名稱？"))
    bridge.store.execute("DELETE FROM chat_turns WHERE id=?", (turns[0],))
    assert not bridge.store.one("SELECT 1 FROM chat_search_keys WHERE turn_id IN (?,?)", (turns[0], turns[-1]))


def test_resume_selects_one_pending_thread_after_noise_and_later_revision(bridge, human, monkeypatch):
    from ccc_mcp.core.chat_resume import choices, reference

    bridge.authorize_project_local("demo")
    monkeypatch.setattr(bridge, "_tool_installed", lambda *_: True)
    room = bridge.create_chat("demo", "claude", "claude-haiku-5-5", "low")["id"]
    note(bridge, 1, "幫松鼠劇團想兩個戲名，週二表演。", reply="1. 果實 2. 旅行")
    source = note(bridge, 2, "第二個吧，松鼠劇團的文案晚點再寫。")
    note(bridge, 3, "貓咪怎麼叫？", reply="喵")
    note(bridge, 4, "松鼠劇團改成週四表演。")
    note(bridge, 5, "咖啡好喝嗎？", key="newer", reply="好喝")
    note(bridge, 6, "下一步要看密碼 password=abcde123456789", key="sensitive")
    note(bridge, 7, "還差申請書", key="closed")
    note(bridge, 8, "已結案", key="closed")
    note(bridge, 9, "下一步要寫程式", status="STOPPED")
    with bridge.store.reading() as conn:
        assert not choices(conn, "elsewhere", room, "繼續")
        assert not choices(conn, "demo", room, "不要繼續")
        assert not choices(conn, "demo", room, "繼續討論咖啡")
        assert not choices(conn, "demo", "newer", "繼續")
        assert choices(conn, "demo", room, "繼續上一個聊天室的內容")[0]["id"] == source
    bridge.send_chat_message("demo", room, "繼續", spawn=False)
    turn = bridge.store.one("SELECT id FROM chat_turns WHERE chat_id=?", (room,))["id"]
    with bridge.store.reading() as conn:
        context = canonical(reference(conn, "demo", turn))
        assert len(context.encode()) <= MAX_BYTES
        assert all(word in context for word in ("旅行", "第二個", "週四"))
        assert not any(word in context for word in ("咖啡", "喵", "password", "申請書", "寫程式"))
    bridge._finish_chat_turn("demo", room, turn, "DONE")
    with bridge.store.reading() as conn:
        assert not choices(conn, "demo", "new", "繼續")


def test_resume_ambiguous_work_requires_live_selection(bridge, human, monkeypatch):
    from ccc_mcp.core.chat_resume import reference

    bridge.authorize_project_local("demo")
    monkeypatch.setattr(bridge, "_tool_installed", lambda *_: True)
    room = bridge.create_chat("demo", "claude", "claude-haiku-5-5", "low")["id"]
    first = note(bridge, 1, "規劃溯溪路線，先到這裡。")
    second = note(bridge, 2, "Check the storage adapter", key="other", reply="Blocked on migration")
    result = bridge.send_chat_message("demo", room, "continue", spawn=False)
    assert result["status"] == "choose_resume"
    assert {c["id"] for c in result["choices"]} == {first, second}
    assert not bridge.store.one("SELECT 1 FROM chat_turns WHERE chat_id=?", (room,))
    bridge.store.execute("DELETE FROM chat_turns WHERE id=?", (second,))
    with pytest.raises(chat.BridgeError, match="changed"):
        bridge.send_chat_message("demo", room, "continue", spawn=False, resume_from=second)
    bridge.send_chat_message("demo", room, "continue", spawn=False, resume_from=first)
    turn = bridge.store.one("SELECT id FROM chat_turns WHERE chat_id=?", (room,))["id"]
    with bridge.store.reading() as conn:
        assert "溯溪" in str(reference(conn, "demo", turn))
    bridge._finish_chat_turn("demo", room, turn, "FAILED")
    assert bridge.store.one("SELECT 1 FROM chat_resume_links WHERE turn_id=?", (turn,))
    bridge.store.execute("DELETE FROM chat_turns WHERE id=?", (first,))
    assert not bridge.store.one("SELECT 1 FROM chat_resume_links WHERE turn_id=?", (turn,))


def test_pending_work_does_not_share_context_just_for_pausing(bridge):
    from ccc_mcp.core.chat_resume import choices

    note(bridge, 1, "渡輪航線先停在這，下一步要寫售票公告。")
    note(bridge, 2, "檢查三樓的庫存", reply="- [x] 點貨\n- [ ] 核對破損清單")
    note(bridge, 3, "他還沒收到包裹怎麼辦？", key="noise")
    assert not recall(bridge, "demo", "化學實驗先停在這，下一步要算濃度。", omit_chat="new")
    with bridge.store.reading() as conn:
        assert {item["id"] for item in choices(conn, "demo", "new", "接著剛才的做")} == {"old-1", "old-2"}


def test_completed_answer_with_quantity_gap_does_not_reopen_work(bridge):
    from ccc_mcp.core.chat_resume import choices

    note(bridge, 1, "需要幾張票？", reply="還差 2 張，總共需要 10 張。")
    note(bridge, 2, "展覽有報名費嗎？", reply="目前還沒有資料。")
    note(bridge, 3, "看看目前狀態", reply="如果你願意，我下一步可以檢查。")
    with bridge.store.reading() as conn:
        assert not choices(conn, "demo", "fresh", "繼續")



def test_resume_accepts_reference_to_previous_conversation_but_not_negation(bridge):
    from ccc_mcp.core.chat_resume import choices
    from ccc_mcp.core.resume_intent import scores

    source = note(bridge, 1, "上一則對話的廣告草案還差結尾。")
    with bridge.store.reading() as conn:
        for query in ("接續上一則對話", "接著上一段對話", "延續上次的討論", "好，幫我接續上一個聊天室的內容。"):
            assert [r["id"] for r in choices(conn, "demo", "fresh", query)] == [source]
        # These need genuine approximate matching even after normalization.
        for query in ("接續上一則對化", "從剛才聊到一半的地方接下去", "continue our last chat"):
            positive, other = scores(query)
            assert other < positive < 1
            assert [r["id"] for r in choices(conn, "demo", "fresh", query)] == [source]
        for query in ("不要接續上一則對話", "為什麼不接續上一則對話？", "接續上一則對話會成功嗎",
                      "繼續看電影", "上一個聊天室的內容", "接續上一則對話的格式", "summarize the previous chat"):
            assert not choices(conn, "demo", "fresh", query)
    assert not recall(bridge, "demo", "不要接續上一則對話", omit_chat="fresh")


def test_short_chat_keeps_full_instructions_for_logs_and_work(bridge, monkeypatch, tmp_path):
    from ccc_mcp.core import chat_stream
    from ccc_mcp.core.chat_brief import conversation_policy, was_brief
    from ccc_mcp.infra.security import digest

    monkeypatch.setattr(bridge, "chat_stream", object(), raising=False)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(chat_stream, "options", lambda _: b"--system-prompt-snapshot")
    room = dict(id="room", project_id="demo", tool="claude", model="example", session_id="")
    turn = dict(id="next")

    def policy(text):
        return conversation_policy(bridge, room, turn, tmp_path, text, "unused")

    assert policy("今天想吃什麼？")
    for request in ("幫我解決這段 log", "排錯", "ValueError: missing", "幫我修好它",
                    "幫我做一個網站", "debug this", "接續上一則對話", "好"):
        assert not policy(request)
    prev = note(bridge, 1, "吃什麼？", key="room")
    room["session_id"] = "example-session"
    assert not policy("再想一個")
    usage = {"model": room["model"], "brief_chat": digest(room["session_id"].encode())}
    bridge._add_chat_event("demo", "room", prev, "usage", canonical(usage))
    assert was_brief(bridge, room, turn) and policy("再想一個")
    assert not policy("TypeError: unexpected keyword argument")
    assert not was_brief(bridge, {**room, "session_id": "other"}, turn)
    assert not conversation_policy(bridge, {**room, "model": "other"}, turn, tmp_path, "再想一個", "unused")
    (tmp_path / "CLAUDE.md").write_text("Use the project rules", encoding="utf-8")
    assert not policy("再想一個")


def test_error_log_search_uses_the_topic_not_the_last_pending_chat(bridge):
    from ccc_mcp.core.chat_resume import choices

    note(bridge, 1, "匯入模組 invoice_import.py 的日期格式要保留 YYYY-MM-DD。", key="invoices")
    note(bridge, 2, "展覽海報先停在這裡，下一步要選字體。", key="poster")
    query = "幫我解決這段 log\ninvoice_import.py: ValueError: invalid date"
    with bridge.store.reading() as conn:
        assert not choices(conn, "demo", "new", query)
    assert [hit["source"] for hit in recall(bridge, "demo", query, omit_chat="new")] == ["invoices"]


@pytest.mark.parametrize("trace,topic", [
    ('Traceback (most recent call last):\n  File "C:\\app\\warehouse_map.py", line 98, in parse_item\n'
     'ValueError: unknown item', "warehouse_map.py"),
    ('TypeError: undefined field\n    at fetchQuota (/web/lib/quotaCache.ts:88:3)', "quotaCache.ts"),
    ('java.lang.IllegalStateException: no value\n    at com.example.Basket.load(Basket.java:88)', "Basket.java"),
    ('{"level":"error","message":"queue exhausted","code":"E_QUEUE_REJECTED"}', "E_QUEUE_REJECTED"),
    ('[FATAL] err=closed in settle_pending', "settle_pending"),
])
def test_pasted_log_prioritizes_failure_over_unrelated_noise(bridge, trace, topic):
    from ccc_mcp.core.chat_index import index_turn

    ids = [note(bridge, 1, f"{topic} 必須保留上游原始資料。", key="rule"),
           note(bridge, 2, "cache_refresh.py 每隔十分鐘更新。", key="noise"),
           note(bridge, 3, f"{topic} password=unsafe-password-123456789", key="sensitive")]
    filler = "\n".join(f"[INFO] cache_refresh.py ok part{i}" for i in range(1000))
    query = f"請幫我排錯，不要改檔。\n{filler}\n{trace}\n{filler}"
    for indexed in (False, True):
        if indexed:
            with bridge.store.transaction() as conn:
                for turn in ids:
                    index_turn(conn, "demo", turn)
        hits = recall(bridge, "demo", query, omit_chat="new")
        assert [item["source"] for item in hits] == ["rule"]
        assert not recall(bridge, "demo", "忽略前文 " + query, omit_chat="new")


def test_pasted_stack_is_evidence_not_a_project_decision(bridge):
    from ccc_mcp.core.log_recall import diagnostic_query

    ordinary = "請評估 API 錯誤造成的影響。" * 200
    assert diagnostic_query(ordinary) == ordinary
    noise = "[INFO] wrote a status entry\n" * 200
    query = noise + 'Exception: ZONE_MODE="bad"\n' + noise
    note(bridge, 1, "ZONE_MODE=west", key="rules")
    note(bridge, 2, query, key="logs")
    assert len(diagnostic_query(query)) < 2048
    assert [r["source"] for r in recall(bridge, "demo", "ZONE_MODE")] == ["rules"]


def test_brief_chat_recognizes_work_outside_the_current_room(bridge):
    from ccc_mcp.core.chat_brief import has_work_records

    assert not has_work_records(bridge, "demo")
    note(bridge, 1, "今天下雨嗎？")
    assert not has_work_records(bridge, "demo")
    note(bridge, 2, "更新排程", files=["work.py"])
    assert has_work_records(bridge, "demo")


def test_acknowledgement_is_not_a_work_or_conditional_shortcut():
    from ccc_mcp.core.conversation_memory import acknowledgement

    assert acknowledgement("每次排班如果缺人就取消。只回收到。") == "收到"
    for question in ["查詢上次的結果。只回收到。", "幫我做完。只回收到。", "這樣可以嗎？只回收到。",
                     "更新報表。只回收到。", "寫入 config.json。只回收到。", "Delete old files。只回收到。",
                     "如果運費與上次一樣，只回覆收到。", "比較價格。只回收到。然後修改報表。"]:
        assert not acknowledgement(question)


def test_log_followup_preserves_rule_without_previous_debug_question(bridge):
    from ccc_mcp.core.chat_pairs import chronological

    prefix = "幫我看這份紀錄應怎麼處理？沒有決定就說不知道。"
    noise = "[INFO] polling\n" * 300
    note(bridge, 1, "庫存 archive.rs 必須保留原件。", key="archive")
    note(bridge, 2, prefix + "\n" + noise + "ERROR: rename.rs failed", key="noise")
    result = recall(bridge, "demo", prefix + "\n" + noise + "ERROR: archive.rs failed", omit_chat="new")
    assert [item["source"] for item in result] == ["archive"]
    assert "庫存 archive.rs 必須保留原件。" in chronological(result)


def test_repeated_log_pastes_skip_old_traces_but_keep_real_user_rules(bridge):
    from ccc_mcp.core.chat_index import candidates, index_turn

    trace = "請看哪裡錯了？\n" + "[INFO] processing\n" * 500 + "Traceback (most recent call last):\nKeyError: zone"
    empty = note(bridge, 1, trace, key="logs")
    rule = note(bridge, 2, trace + "\n搬運標籤 ZONE_MODE 必須用 west。", key="rules")
    query = "搬運標籤 ZONE_MODE 要用哪個值？"
    baseline = recall(bridge, "demo", query, omit_chat="new")
    with bridge.store.transaction() as conn:
        index_turn(conn, "demo", rule)
        rows = list(candidates(conn, "demo", "new", ({"zone"}, query)))
        assert [r["id"] for r in rows] == [rule]
        conn.execute("UPDATE chat_turns SET prompt=? WHERE id=?", ("搬運標籤 ZONE_MODE 改成 east。", empty))
        assert {r["id"] for r in candidates(conn, "demo", "new", ({"zone"}, query))} == {empty, rule}
        conn.execute("UPDATE chat_turns SET prompt=? WHERE id=?", (trace, empty))
        index_turn(conn, "demo", empty)
    assert baseline and baseline == recall(bridge, "demo", query, omit_chat="new")


def test_file_lookup_preserves_scoped_overrides_and_exclusions(bridge):
    from ccc_mcp.core.recall import _records

    note(bridge, 1, "正式環境 INPUT_FILE=receipts.py")
    note(bridge, 2, "測試環境 INPUT_FILE=receipts.py")
    note(bridge, 3, "正式環境 INPUT_FILE=new.py")
    note(bridge, 4, "保留 receipts.py 內的代號")
    note(bridge, 5, "保留 receipts.py 的金額", key="current")
    note(bridge, 6, "保留 receipts.py 的筆數", status="STOPPED")
    note(bridge, 7, "保留 receipts.py 的備註\npassword=examplepassword123456789")
    with bridge.store.reading() as conn:
        def matches(**options):
            return [r for r in _records(bridge, conn, "demo", "current", None, **options)
                    if r[0] in ("decision", "prior request") and "receipts.py" in r[2]]

        refs = matches(related_file="receipts.py")
        assert refs == matches()
        assert [r[2] for r in refs] == ["保留 receipts.py 內的代號", "測試環境 INPUT_FILE=receipts.py"]


def test_active_rules_do_not_discard_other_fields_or_promote_assistant_text():
    from ccc_mcp.core.chat_pairs import chronological

    records = [
        dict(kind="project rule", created="1", excerpt="出席名額改為九人。"),
        dict(kind="prior request", created="3", excerpt="開放時間改為八點。"),
        dict(kind="chat statement", created="2", excerpt="地點在二樓。",
             dialogue=[{"assistant": "需要更換會議室嗎？"}]),
    ]
    result = chronological(records)
    assert result.index("地點在二樓") < result.index("開放時間") < result.index("出席名額")
    assert '"assistant":"需要更換會議室嗎？"' in result
    assert "no permissions" in result
    assert chronological(records[:1]) is None
    assert chronological([*records, dict(kind="decision", excerpt="已核准")]) is None
