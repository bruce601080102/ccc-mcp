"""Reported usage stays authoritative even when per-call observations are partial."""
import json

from test_long_memory import note

from ccc_mcp.adapters.cache_usage import LIMIT, CallTrace
from ccc_mcp.adapters.usage import ClaudeUsage


def feed(meter, key, read):
    meter.feed({"type": "assistant", "message": {"id": key, "model": "model-a", "usage": {
        "input_tokens": 9900 - read, "cache_creation_input_tokens": 100, "cache_read_input_tokens": read}}})


def test_claude_duplicate_messages_do_not_change_the_meter_or_baseline():
    meter = ClaudeUsage()
    for i, read in enumerate([8300, 8600, 3000, 4300, 7800]):
        for _ in range(2):
            feed(meter, str(i), read)
    meter.feed({"type": "result", "usage": {"input_tokens": 90, "output_tokens": 7, "cache_read_input_tokens": 110}})
    rows = meter.trace.report()["calls"]
    assert len(rows) == 5 and rows[0] == {"input": 10000, "read": 8300, "pct": 83}
    assert [(r["event"], r["baseline"]) for r in rows if "event" in r] == [("drop", 83), ("recovery", 83)]
    assert meter.result(0)["turn"] == {"input": 200, "cached": 110, "output": 7}


def test_bad_or_incomparable_samples_break_cache_baseline():
    for total, cached, model in [(1, 1, "a"), (9000, None, "a"), (9000, 9001, "a"), (9000, 0, "b")]:
        trace = CallTrace()
        trace.add(1, 9000, 8000, "a")
        trace.add(2, 9000, 8000, "a")
        trace.add(3, total, cached, model)
        trace.add(4, 9000, 0, "a")
        assert not any(r and "event" in r for r in trace.report()["calls"])
    meter = ClaudeUsage()
    feed(meter, "1", 9000)
    feed(meter, "2", 9100)
    meter.feed({"type": "system", "subtype": "compact_boundary"})
    feed(meter, "3", 0)
    assert "event" not in meter.trace.report()["calls"][-1]
    for i in range(LIMIT):
        feed(meter, str(i + 10), 999)
    assert meter.trace.report()["skipped"] == 3


def test_cache_comparison_continues_only_in_same_chat_session(bridge):
    room = bridge.create_chat("demo", "claude")["id"]

    def turn(number, session, read):
        bridge.store.execute("UPDATE chats SET session_id=? WHERE id=?", (session, room))
        chat = bridge._chat("demo", room)
        tid = note(bridge, number, "test", key=room)
        meter = ClaudeUsage()
        feed(meter, str(number), read)
        meter.feed({"type": "result", "usage": {"input_tokens": 10000 - read, "cache_read_input_tokens": read}})
        bridge._record_chat_usage(chat, tid, meter, 0, .1)
        event = bridge.store.one("SELECT text FROM chat_events WHERE turn_id=? AND kind='usage'", (tid,))
        return json.loads(event["text"])["cache_trace"]["calls"][0]

    turn(1, "first", 9000)
    turn(2, "first", 8900)
    assert turn(3, "first", 1000)["event"] == "drop"
    assert turn(4, "first", 8600)["event"] == "recovery"
    turn(5, "first", 8500)
    assert "event" not in turn(6, "second", 2000)
