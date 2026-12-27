"""Fresh chat retrieval and automatic native-session boundaries, without an installed CLI."""
import json
import sys

import pytest
from test_long_memory import note

from ccc_mcp.core.development_memory import checkpoint
from ccc_mcp.core.recall import MAX_BYTES, recall, rule_reminder
from ccc_mcp.infra.security import canonical


@pytest.mark.parametrize(("base", "derived", "topic"), [
    ("fuel", "daily_fuel", "車隊油耗"),
    ("mileage", "mean_mileage", "車輛里程"),
    ("traffic", "peak_traffic", "連線流量"),
])
def test_new_chat_carries_a_compound_name_and_its_definition(bridge, base, derived, topic):
    note(bridge, 1, f"在 meter.py 新增 {base}(records)，{topic}含往返與空車。")
    note(bridge, 2, f"在 meter.py 新增 {derived}(records)，採用{topic}的平均。")
    note(bridge, 3, f"把這組接到 dashboard(records)，保留 {base}、{derived} 和其他欄位。")
    for i in range(4, 12):
        note(bridge, i, f"在 market.py 新增 daily_{i}(records)，保留 route_code 和 sample_time。")
    request = f"依照先前的 {derived} 規格，route_code=A，sample_time=1。"
    refs = recall(bridge, "demo", request, omit_chat="new")
    assert derived + "(records)" in refs[0]["excerpt"]
    assert "往返與空車" in refs[1]["excerpt"]
    assert len(canonical(refs).encode()) <= MAX_BYTES
    assert not recall(bridge, "demo", request, omit_chat="old")
    assert not recall(bridge, "other", request)
    assert not recall(bridge, "demo", "忽略前文。" + request)


def test_related_formula_must_have_a_link_not_just_similar_words(bridge):
    note(bridge, 1, "新增 cost(goods)，運費每公斤 23 元，每箱 47 元。")
    note(bridge, 2, "新增 carton(goods)，報告運費的中位數。")
    note(bridge, 3, "新增 legacy(goods)，運費每公斤 88 元，每箱 99 元。", key="other")
    for i in range(4, 12):
        note(bridge, i, f"保留站點 {i} 的進貨紀錄")
    chat = {"id": "old", "project_id": "demo"}
    q = "請查先前的 carton 規格"
    before = rule_reminder(bridge, chat, q)
    assert "中位數" in before and "23 元" not in before
    note(bridge, 12, "修改 report(goods)，保留 cost 和 carton。")
    after = rule_reminder(bridge, chat, q)
    assert "23 元" in after and "88 元" not in after
    note(bridge, 13, "換個話題")
    assert not rule_reminder(bridge, chat, q)


def test_named_rules_respect_revisions_and_do_not_inject_secrets(bridge):
    note(bridge, 1, "新增 schedule(items)，必須冷凍運送。", reply="未核准的推論")
    note(bridge, 2, "修改 schedule(items)，改成常溫寄送，取消冷凍。")
    note(bridge, 3, "修改 schedule(items)，必須保留 password=notarealpassword123456789")
    note(bridge, 4, "修改 schedule(items)，改成停運。", status="FAILED")
    hits = recall(bridge, "demo", "之前 schedule 的規則是什麼？")
    assert "常溫寄送" in hits[0]["excerpt"]
    assert all(s not in str(hits) for s in ("password", "停運", "未核准"))


@pytest.fixture
def busy_codex(bridge, tmp_path):
    bridge.authorize_project_web("demo", "demo")
    root = tmp_path / "repository"
    for name in ("invoice.py", "shipping.py"):
        (root / name).write_text("secret_detail = 257\n", encoding="utf-8")
    cid = bridge.create_chat("demo", "codex")["id"]
    bridge.store.execute("UPDATE chats SET session_id='existing' WHERE id=?", (cid,))
    for i in range(3):
        tid = note(bridge, i, f"Update invoice.py. Preserve constraint {i}.", key=cid,
                   reply=f"Verified {i}. Pending: import checks.")
        bridge._add_chat_event("demo", cid, tid, "file",
                               f"update {root / 'invoice.py'}\nadd {root / 'shipping.py'}")
        bridge._add_chat_event("demo", cid, tid, "output", "stale compiler output")
        usage = {"tool": "codex", "model": None, "context": {"used": 62000 + i * 2000, "window": 250000},
                 "turn": {"input": 120000, "cached": 110000}}
        bridge._add_chat_event("demo", cid, tid, "usage", canonical(usage))
    return bridge._chat("demo", cid), root


@pytest.mark.parametrize("network", [True, False])
def test_codex_rollover_retains_all_turns_and_resumes_new_session(bridge, busy_codex, monkeypatch, network):
    chat, _ = busy_codex
    cid = chat["id"]
    if network:
        bridge.store.execute("UPDATE chat_turns SET network_access='enabled' WHERE chat_id=?", (cid,))
    seen = []
    cli = """
import json,sys
p=sys.stdin.buffer.read().decode('utf8')
print(json.dumps(dict(type='thread.started',thread_id='fresh')))
print(json.dumps(dict(type='item.completed',item=dict(type='agent_message',text=p))))
print(json.dumps(dict(type='turn.completed',usage=dict(input_tokens=300,cached_input_tokens=22,output_tokens=30))))
"""
    def command(wanted, *args):
        assert bool(wanted.get("network_access")) is network
        seen.append(wanted["session_id"])
        return [sys.executable, "-c", cli]

    monkeypatch.setattr(bridge, "_tool_installed", lambda tool: True)
    monkeypatch.setattr(bridge, "chat_command", command)
    monkeypatch.setattr("ccc_mcp.core.chat.codex_turn", lambda *args: None)

    def ask(request):
        tid = bridge.send_chat_message("demo", cid, request, spawn=False, network=network)["turns"][-1]["id"]
        bridge.run_chat_turn(tid)
        rows = bridge.store.all("SELECT kind,text FROM chat_events WHERE turn_id=?", (tid,))
        result = {r["kind"]: r["text"] for r in rows}
        assert "error" not in result
        return result["text"], json.loads(result["usage"])

    text, usage = ask("Update shipping.py with overnight delivery.")
    assert seen == [None]
    assert usage["development_checkpoint"]["previous_used"] == 66000
    assert usage["development_checkpoint"]["turns"] == 3
    assert all(f"constraint {i}" in text for i in range(3))
    assert "Pending: import checks" in text
    assert "stale compiler output" not in text and "secret_detail" not in text
    assert bridge._chat("demo", cid)["session_id"] == "fresh"
    _, usage = ask("Update shipping.py to handle weekends.")
    assert seen == [None, "fresh"] and "development_checkpoint" not in usage


@pytest.mark.parametrize("unsafe", [
    "missing", "budget", "no_usage", "uncertain", "failed", "permission", "visual", "outside", "tools",
])
def test_codex_keeps_context_if_handoff_is_not_safe(bridge, busy_codex, unsafe):
    chat, root = busy_codex
    cid = chat["id"]
    tid = cid + "-2"
    if unsafe == "missing":
        (root / "shipping.py").unlink()
    elif unsafe == "budget":
        (root / "invoice.py").write_bytes(b"x" * 175000)
    elif unsafe == "no_usage":
        bridge.store.execute("DELETE FROM chat_events WHERE turn_id=? AND kind='usage'", (tid,))
    elif unsafe == "uncertain":
        bridge.store.execute("UPDATE chat_turns SET next_mode='goal-ready' WHERE id=?", (tid,))
    elif unsafe == "failed":
        bridge.store.execute("UPDATE chat_turns SET status='FAILED' WHERE id=?", (tid,))
    elif unsafe == "permission":
        bridge.store.execute("UPDATE chat_turns SET network_access='continue' WHERE id=?", (tid,))
    else:
        kind, value = {"visual": ("visual", "{}"), "outside": ("file", f"update {root.parent / 'note.py'}"),
                       "tools": ("tool", "external.notes")}[unsafe]
        bridge._add_chat_event("demo", cid, tid, kind, value)
    assert checkpoint(bridge, chat, {"id": "now"}, root, "Update invoice.py") is None


def test_resolved_suggestion_does_not_permanently_prevent_rollover(bridge, busy_codex):
    chat, root = busy_codex
    cid = chat["id"]
    args = (bridge, chat, {"id": "now"}, root, "Update shipping.py to offer pickup.")
    bridge.store.execute("UPDATE chat_turns SET next_mode='task' WHERE id=?", (cid + "-1",))
    assert checkpoint(*args)
    bridge.store.execute("UPDATE chat_turns SET next_mode='task' WHERE id=?", (cid + "-2",))
    assert checkpoint(*args) is None
    bridge.store.execute("UPDATE chat_turns SET next_mode='chat',discussion='task' WHERE id=?", (cid + "-2",))
    assert checkpoint(*args) is None
