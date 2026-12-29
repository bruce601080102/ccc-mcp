"""Deterministic cross-room retrieval and handoff workloads. No real AI calls."""
import argparse
import hashlib
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QUESTIONS = (
    "週六寄 46 件，至少要幾箱？",
    "正式環境 CACHE_TTL 設定多少？",
    "攝影社的暗房鑰匙在哪？",
    "改善收據下載的效能",
    "週六天氣怎樣？",
)


def setup(root):
    from ccc_mcp.core.chat_index import index_turn
    from ccc_mcp.service import CCCMCP

    hub = CCCMCP(root / "home")
    repo = root / "repo"
    repo.mkdir()
    hub.register_project(repo, "demo", "local")
    important = {
        12: ("coffee", "每箱裝得下 17 件，要預留 2 件的空間。週末不出貨。"),
        24: ("design", "正式環境 CACHE_TTL=17"),
        97: ("travel", "保留 receipts.py 的首欄零值"),
        108: ("photos", "攝影社的暗房鑰匙在二樓櫃台，押金三百。"),
        128: ("packing", "改成週六也出貨，週日照常休息"),
        152: ("hike", "週六去爬山，想吃早餐。"),
        181: ("ops", "正式環境 CACHE_TTL=32"),
        194: ("book", "調整收據下載功能"),
    }
    with hub.store.transaction() as conn:
        for i in range(360):
            room, prompt = important.get(i, (f"room-{i%12}", (
                f"晚餐吃什麼好？第 {i} 天", f"區域 {i} DEVICE_ID={i}", f"保留第 {i} 份海報的配色",
                f"Tell me about railway station {i}.", f"請說明函式 fetch_report_{i}() 的作用",
            )[i % 5]))
            files = '["receipts.py"]' if i == 194 else "[]"
            conn.execute("INSERT INTO chat_turns(id,chat_id,project_id,prompt,files,status,created,next_mode) "
                         "VALUES(?,?,'demo',?,?,'DONE',?,'chat')", (str(i), room, prompt, files, f"{i:05d}"))
            hub._chat_event(conn, "demo", room, str(i), "user", prompt)
            hub._chat_event(conn, "demo", room, str(i), "text", "收到")
            index_turn(conn, "demo", str(i))
    task = hub.create_task("demo", QUESTIONS[3])["id"]
    hub.planning_adapter_default = "fake"
    hub.spawn_planning_worker = lambda _: None
    goal = hub.start_goal_work("demo", QUESTIONS[3], title="收據")
    return hub, task, hub.get_goal("demo", goal["id"])


def measure(root, runs, samples):
    from ccc_mcp.core.recall import recall

    hub, task, goal = setup(root)
    def lookup():
        return [recall(hub, "demo", query, omit_chat="fresh") for query in QUESTIONS]

    def handoff():
        return hub.build_handoff("demo", "SA", task)["content"]["project_references"]["matches"]

    def planning():
        payload, _ = hub._planning_input("demo", goal, {"base_version": 0, "request": ""})
        return payload["project_references"]["matches"]

    results, timings = {}, {}
    for name, fn in [("recall", lookup), ("handoff", handoff), ("planning", planning)]:
        results[name] = fn()
        timings[name] = []
        for _ in range(runs):
            start = time.perf_counter()
            actual = fn()
            timings[name].append((time.perf_counter()-start)*1000)
            assert actual == results[name]
    shipment, settings, photo, edit, weather = results["recall"]
    assert {e["source"] for e in shipment} == {"coffee", "packing"}
    assert "=32" in str(settings) and "=17" not in str(settings)
    assert "二樓櫃台" in str(photo) and not weather
    assert "首欄零值" in str(edit) and edit == results["handoff"] == results["planning"]
    print(hashlib.sha256(json.dumps(results, sort_keys=True).encode()).hexdigest())
    if samples:
        with samples.open("a", encoding="utf-8") as f:
            print(json.dumps(timings), file=f)
    else:
        print({k: round(statistics.median(v), 3) for k, v in timings.items()})


if __name__ == "__main__":
    sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
    import clean_machine
    clean_machine.apply()
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--samples", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        measure(Path(tmp), args.runs, args.samples)
