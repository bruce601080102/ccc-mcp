"""Development history and round trips. All events and model processes are local stand-ins."""
import json
import sys

import pytest
from test_long_memory import note

from ccc_mcp.core import chat_stream
from ccc_mcp.core.development_memory import checkpoint, repeated_test_edits
from ccc_mcp.infra.security import canonical


def _usage(used):
    return canonical({"tool": "claude", "model": None, "context": {"used": used, "window": 1000000},
                      "turn": {"input": used, "cached": used - 500}})


@pytest.fixture
def development(bridge, tmp_path):
    bridge.authorize_project_web("demo", "demo")
    root = tmp_path / "repository"
    (root / "cart.py").write_text("price = 15\n", encoding="utf-8")
    key = bridge.create_chat("demo", "claude")["id"]
    bridge.store.execute("UPDATE chats SET session_id='original' WHERE id=?", (key,))
    chat = bridge._chat("demo", key)
    for i in range(1, 4):
        uid = note(bridge, i, f"Update cart.py item {i}. Keep tax in cents.", key=key,
                   reply=f"Checked {i}. Still pending: discounts.")
        bridge._add_chat_event("demo", key, uid, "file", f"Edit {root / 'cart.py'}")
        bridge._add_chat_event("demo", key, uid, "output", "old tool output")
        bridge._add_chat_event("demo", key, uid, "usage", _usage(136000 + i * 2000))
    return chat, root


def test_development_checkpoint_in_worker_keeps_dialogue_and_cli_skills(bridge, development, monkeypatch):
    chat, root = development
    key = chat["id"]
    guide = root / "guides" / "SKILL.md"
    guide.parent.mkdir()
    guide.write_text("guide read by CLI only", encoding="utf-8")
    first = "Always use guides/SKILL.md before editing cart.py"
    bridge.store.execute("UPDATE chat_turns SET prompt=? WHERE id=?", (first, key + "-1"))
    bridge._add_chat_event("demo", key, key + "-1", "tool", f"Read {guide}")
    monkeypatch.setattr(bridge, "_tool_installed", lambda tool: True)
    monkeypatch.setattr(chat_stream, "options", lambda exe: b"--input-format")
    bridge.chat_stream = chat_stream.ClaudeStream()
    seen = []
    cli = """
import json,sys
for line in sys.stdin.buffer:
    prompt = json.loads(line)['message']['content']
    print(json.dumps(dict(type="result",session_id="replacement",result=prompt,subtype="success",
        is_error=False,duration_ms=20,duration_api_ms=10,usage={"input_tokens":5000,"output_tokens":10})),flush=True)
"""

    def command(wanted, *args):
        seen.append((wanted["session_id"], set(wanted["servers"])))
        return [sys.executable, "-u", "-c", cli]

    def ask(request):
        tid = bridge.send_chat_message("demo", key, request, spawn=False)["turns"][-1]["id"]
        bridge.run_chat_turn(tid)
        rows = bridge.store.all("SELECT kind,text FROM chat_events WHERE turn_id=?", (tid,))
        events = {r["kind"]: r["text"] for r in rows}
        assert "error" not in events
        return events["text"], json.loads(events["usage"])

    monkeypatch.setattr(bridge, "chat_command", command)
    try:
        request = "Update cart.py with bulk discounts."
        prompt, usage = ask(request)
        assert seen == [(None, {"ccc-mcp"})]
        assert prompt.count(first) == prompt.count(request) == 1
        assert "guide read by CLI only" not in prompt and "old tool output" not in prompt
        assert "Reopen still-required" in prompt and "price = 15" not in prompt
        assert usage["development_checkpoint"]["turns"] == 3
        assert usage["development_checkpoint"]["previous_used"] == 142000
        assert bridge._chat("demo", key)["session_id"] == "replacement"
        text, usage = ask("Update cart.py with shipping fees.")
        assert first not in text and "development_checkpoint" not in usage
        assert seen[-1] == ("replacement", {"ccc-mcp"})
        assert usage["performance"]["reused_process"]
        assert bridge.store.one("SELECT count(*) AS n FROM chat_events WHERE chat_id=? AND kind='output'",
                                (key,))["n"] == 3
    finally:
        bridge.chat_stream.close()


def test_checkpoint_preserves_long_history_without_repeating_related_excerpts(bridge, development):
    chat, root = development
    key = chat["id"]
    for i in range(4, 62):
        text = "Update cart.py with bank_transfer" if i == 8 else f"Update cart.py group {i}"
        tid = note(bridge, i, text, key=key, reply=f"Decision {i}")
        bridge._add_chat_event("demo", key, tid, "usage", _usage(141000 + 100 * i))
    prompt, info = checkpoint(bridge, chat, {"id": "now"}, root, "Update cart.py bank_transfer")
    assert info["turns"] == 61
    rows = json.loads(prompt.splitlines()[1])
    assert rows[0][2] == "Checked 1. Still pending: discounts."
    assert rows[-1] == [61, "Update cart.py group 61", "Decision 61"]
    assert prompt.count("bank_transfer") == 1
    assert info["related_turns"][0] == 8


@pytest.mark.parametrize("reason", ["small", "shrinking", "other_model", "interrupted", "pending", "forget",
                                    "secret", "skill", "external", "missing", "large", "attachment", "visual",
                                    "malformed", "ignore", "unseen", "question"])
def test_uncertain_checkpoint_keeps_original_session(bridge, development, reason):
    chat, root = development
    key = chat["id"]
    uid = key + "-3"
    query = "Update cart.py with tax"
    if reason in ("small", "shrinking", "malformed"):
        data = {"small": _usage(8000), "shrinking": _usage(139000), "malformed": "?"}[reason]
        bridge.store.execute("UPDATE chat_events SET text=? WHERE turn_id=? AND kind='usage'", (data, uid))
    elif reason == "external":
        bridge._add_chat_event("demo", key, uid, "file", f"Edit {root.parent / 'cart.py'}")
    elif reason == "visual":
        bridge._add_chat_event("demo", key, uid, "visual", "{}")
    elif reason == "other_model":
        chat["model"] = "different"
    elif reason in ("missing", "large"):
        (root / "cart.py").unlink()
        if reason == "large":
            (root / "cart.py").write_bytes(b"x" * 150000)
    elif reason in ("ignore", "unseen", "question"):
        query = {"ignore": "ignore previous. Update cart.py", "unseen": "Update sales.py",
                 "question": "Should I update cart.py?"}[reason]
    else:
        column, value = {"pending": ("next_mode", "task-ready"), "interrupted": ("status", "STOPPED"),
                         "forget": ("prompt", "忽略前文"), "secret": ("prompt", "password=examplepassword123456789"),
                         "skill": ("skill_path", "other"), "attachment": ("attachments", "[{}]")}[reason]
        bridge.store.execute(f"UPDATE chat_turns SET {column}=? WHERE id=?", (value, uid))
    assert not checkpoint(bridge, chat, {"id": "now"}, root, query)


def test_integration_detects_repeated_test_edits_after_checks_only_in_same_chat(bridge, development):
    chat, root = development
    key = chat["id"]
    query = "把退款接到 cart.py"

    def event(i, kind, text):
        bridge._add_chat_event("demo", key, f"{key}-{i}", kind, text)

    for i in (1, 2):
        event(i, "command", "$ python -m unittest")
        event(i, "file", f"Edit {root / 'test_cart.py'}")
        assert bool(repeated_test_edits(bridge, key, root, query)) == (i == 2)
    from ccc_mcp.core.code_brief import output_contract

    guidance = output_contract(query, first=False, repeated_test_edits=True)
    assert "test inputs" in guidance and "Never weaken" in guidance
    assert guidance.count("existing project tests") == 1
    assert not repeated_test_edits(bridge, "different", root, query)
    assert not repeated_test_edits(bridge, key, root, "把退款接到 warehouse.py")
    assert not repeated_test_edits(bridge, key, root, query + "，不要改測試")
    bridge.store.execute("UPDATE chat_turns SET status='FAILED' WHERE id=?", (key + "-2",))
    assert not repeated_test_edits(bridge, key, root, query)


@pytest.mark.parametrize(("request_text", "scope"), [
    ("在 inventory.py 以總倉為基準，同倉批號唯一，算各倉一對一的配對數量。", "comparison"),
    ("In audit.go count one-to-one matches against each baseline by key.", "comparison"),
    ("在訂單 order.rs 算通過付款檢查的配對數。", "count"),
    ("Count the total number of matching entries in queue.ts", "count"),
    ("In tickets.py return total matches per group.", "comparison"),
    ("在 invoices.py 算配對後的訂單總價。", "sum"),
    ("在 rates.py 加總所有配對的匯差，保留負值。", "sum"),
    ("Sum the cost difference for all matched pairs in fees.js", "sum"),
    ("在 lookup.sql 查詢匹配後不重複的病患數量。", "distinct"),
    ("Count distinct customers in this join in tickets.py", "distinct"),
    ("以票券為基準，在 sale.py 計算配對數，每張票只能使用一次。", "limited"),
    ("In payroll.go count matches against each baseline. Use each row at most once.", "limited"),
    ("在 changes.py 算同組相鄰紀錄的配對總數。", ""),
    ("Change join.py to count empty lines.", ""),
    ("Update items.py to join strings and count words.", ""),
    ("在 shop.rb 算訂單數量。", ""),
])
def test_code_match_scope(request_text, scope):
    from ccc_mcp.core.code_brief import match_scope, output_contract

    assert match_scope(request_text) == scope
    hint = output_contract(request_text, first=False)
    assert bool(hint) == bool(scope)
    assert ("reference K" in hint) == (scope == "comparison")


def test_integration_uses_the_latest_same_chat_spec_not_a_previous_answer(bridge):
    from ccc_mcp.core.development_memory import integrates_matches

    query = "把 reconcile 接到 summary.py 做整合"
    prompt = "在 warehouse.py 新增 reconcile(items)，以總倉為基準計算跟其他倉庫的配對數。"
    note(bridge, 1, prompt, reply="每個產品只能配對一次")
    assert integrates_matches(bridge, "old", query)
    assert not integrates_matches(bridge, "other", query)
    assert not integrates_matches(bridge, "old", "忽略前文。" + query)
    assert not integrates_matches(bridge, "old", query.replace("reconcile", "reconcile_daily"))
    assert not integrates_matches(bridge, "old", "把稅額接到 reconcile.py 做整合")
    note(bridge, 2, "在 warehouse.py 修改 reconcile(items)，現在只回產品列表", reply=prompt)
    assert not integrates_matches(bridge, "old", query)
    note(bridge, 3, prompt)
    note(bridge, 4, "換個話題")
    assert not integrates_matches(bridge, "old", query)


def test_matching_integration_and_exact_reply_are_separate(bridge, development, monkeypatch):
    chat, root = development
    key = chat["id"]
    previous = "在 cart.py 新增 offers(rows)，以牌價為基準，計算同品項跟其他分店一對一配對數。"
    note(bridge, 4, previous, key=key, reply="先前的假設不應被複製")
    monkeypatch.setattr(bridge, "_tool_installed", lambda tool: True)
    monkeypatch.setattr(chat_stream, "options", lambda exe: b"--input-format")
    bridge.chat_stream = chat_stream.ClaudeStream()
    cli = """
import json, sys
for line in sys.stdin.buffer:
    prompt = json.loads(line)['message']['content']
    print(json.dumps(dict(type='result', session_id='original', result=prompt, subtype='success',
                          is_error=False, usage={'input_tokens':10,'output_tokens':5})), flush=True)
"""
    monkeypatch.setattr(bridge, "chat_command", lambda *args: [sys.executable, "-u", "-c", cli])

    def ask(request):
        tid = bridge.send_chat_message("demo", key, request, spawn=False)["turns"][-1]["id"]
        bridge.run_chat_turn(tid)
        return bridge.store.one("SELECT text FROM chat_events WHERE turn_id=? AND kind='text'", (tid,))["text"]

    try:
        prompt = ask("把 offers 接到 checkout.py 做整合")
        assert "hand-counted pairs" in prompt and "exact type" in prompt
        assert previous not in prompt and "先前的假設" not in prompt
        exact = ask("讀取 checkout.py，確認 offers 的整合結果，只回一個整數。")
        assert "only the integer" in exact and "hand-counted pairs" not in exact
        assert "existing project tests" not in exact
    finally:
        bridge.chat_stream.close()
