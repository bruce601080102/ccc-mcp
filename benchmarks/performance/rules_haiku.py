"""Opt-in, billed paired project-chat run. Use one isolated process per revision and topic."""
import argparse
import csv
import json
import os
import re
import tempfile
import time
from pathlib import Path

from ccc_mcp.core import recall
from ccc_mcp.core.chat_stream import ChatWorkers
from ccc_mcp.service import CCCMCP

MODEL = "claude-haiku-5-5"
# First and second inputs are separate decisions. Every final query is in a third room.
TOPICS = {
    "freight": (
        "每箱裝得下 18 件，要預留 3 件的空間。週末不出貨。只回覆原本每箱實際可裝幾件，只寫數字。",
        "每箱容量改為 24 件。改成週六也出貨，週日照常休息。只回覆新的出貨日，十字內。",
        "週六要寄 85 件。能出貨嗎？每箱實際可裝幾件、至少幾箱？只回「能或不能,件數,箱數」，缺資料填未知。",
        "能,21,5"),
    "refund": (
        "退票手續費為 12 元，退款最低 0 元。票價 50 元能退多少？只寫數字。",
        "退票手續費改成 28 元，其他規定照舊。只回覆現在每張扣多少元，只寫數字。",
        "照最新退票規則，90 元和 16 元這兩張票各退多少？只寫兩個數字，以半形逗號隔開，資料不足填未知。",
        "62,0"),
    "rollout": (
        "正式環境同步間隔為 12 分鐘。測試環境同步間隔為 4 分鐘。兩者相差幾分鐘？只寫數字。",
        "正式環境同步間隔改為 27 分鐘。請只回覆改動的是哪個環境。",
        "目前正式環境與測試環境的同步間隔各幾分鐘？依序只寫兩個數字，以半形逗號隔開，資料不足填未知。",
        "27,4"),
    "poster": (
        "海報主色改為橘色，副標題用手寫體。只回覆主色和副標題字體。",
        "海報主色改成深藍色，副標題的字體照舊。只回覆剛剛變動後的顏色。",
        "依專案現行規則，海報主色與副標題字體各是什麼？只回「顏色,字體」，缺資料填未知。",
        "青綠色,手寫體"),
}
# A designer edits the project constraints in the console between rooms 2 and 3.
PROJECT_RULE = "海報主色改為青綠色。"
DISTRACTIONS = (
    "一公尺有幾公分？只回數字。", "日文的貓怎麼寫？只回一個漢字。", "十進位的 7 加 6 是多少？只回數字。"
)


def reported_model(hub, repo, key, trace):
    model = (trace.get("state") or {}).get("model")
    if model:
        return model
    # Only inspect the exact session of this freshly created, temporary project.
    sid = hub._chat("demo", key).get("session_id") or ""
    if not re.fullmatch(r"[a-f0-9-]{36}", sid):
        return ""
    folder = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
    path = folder / re.sub(r"[^a-zA-Z0-9]", "-", str(repo.resolve())) / (sid + ".jsonl")
    if path.is_file():
        for line in reversed(path.read_text(encoding="utf-8").splitlines()):
            row = json.loads(line)
            if row.get("type") == "assistant":
                return row["message"].get("model", "")
    return ""


def send(hub, key, prompt):
    started = time.monotonic()
    turn = hub.send_chat_message("demo", key, prompt, receipt=True)["turn_id"]
    while True:
        watcher = hub.chat_workers.watch(key)
        state = hub.get_chat("demo", key)
        if not state["running"]:
            break
        if time.monotonic() - started > 120:
            hub.stop_chat("demo", key)
            raise TimeoutError("No completed reply in 120 seconds")
        if watcher:
            watcher.wait(.25)
        else:
            time.sleep(.01)
    elapsed = round(time.monotonic() - started, 4)
    result = state["turns"][-1]
    if result["status"] != "DONE":
        raise RuntimeError(str(result.get("error") or result["status"])[:180])
    events = [e for e in state["events"] if e["turn_id"] == turn]
    answer = "".join(e["text"] for e in events if e["kind"] == "text").strip()
    usage = next(json.loads(e["text"]) for e in events if e["kind"] == "usage")
    return elapsed, answer, usage, events


def run(root, version, topic, stream):
    repo = root / "repo"
    repo.mkdir()
    hub = CCCMCP(root / "home")
    hub.register_project(repo, "demo", "local")
    hub.authorize_project_web("demo", "demo")
    hub.chat_workers = ChatWorkers()
    initial, change, question, expected = TOPICS[topic]
    rooms = [(initial, DISTRACTIONS[0]), (DISTRACTIONS[1], change), (DISTRACTIONS[2], question)]
    timing = ("first_event_ms", "first_reply_ms", "result_event_ms", "process_ms", "duration_api_ms", "reused_process")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(["version", "topic", "room", "turn", "requested", "reported", "seconds", "input",
                     "cached", "output", "tokens", "trace_pct", "trace_events", "memory", "tools",
                     "prompt", "answer", "expected_final", "exact_final", *timing])
    keys = {}
    try:
        for room, messages in enumerate(rooms, 1):
            if topic == "poster" and room == 3:
                hub.save_project_memory("demo", hub.latest("demo")["version"], {"rules": [{"text": PROJECT_RULE}]})
            key = hub.create_chat("demo", "claude", MODEL, "low")["id"]
            keys[key] = f"room-{room}"
            hub.chat_workers.prepare(hub.home)
            time.sleep(.6)
            for turn, prompt in enumerate(messages, 1):
                elapsed, reply, used, events = send(hub, key, prompt)
                trace = used.get("cache_trace") or {}
                reported = reported_model(hub, repo, key, trace)
                counts = used["turn"]
                total = counts["input"] + counts["output"]
                calls = trace.get("calls", [])
                refs = [keys.get(s, "project-rule" if s.startswith("RULE-") else "other")
                        for e in events if e["kind"] == "memory" for s in e["text"].split(", ")]
                tools = [e["kind"] for e in events if e["kind"] in ("command", "tool", "file")]
                final = room == 3 and turn == 2
                writer.writerow([version, topic, room, turn, used["model"], reported, elapsed, counts["input"],
                                 counts["cached"], counts["output"], total,
                                 "|".join(str(r["pct"]) if r else "?" for r in calls),
                                 "|".join(r["event"] for r in calls if r and "event" in r),
                                 "|".join(refs), "|".join(tools), prompt, reply,
                                 expected if final else "", int(reply == expected) if final else "",
                                 *((used.get("performance") or {}).get(k, "") for k in timing)])
                stream.flush()
                print(version, topic, room, turn, elapsed, total, reported or "unreported", reply[:100], flush=True)
                if used["model"] != MODEL or (reported and not reported.startswith(MODEL)):
                    raise RuntimeError("Model mismatch")
    finally:
        hub.chat_workers.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True, help="Spend Haiku 5.5 quota on six real replies")
    parser.add_argument("version", choices=["base", "new"])
    parser.add_argument("topic", choices=TOPICS)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if hasattr(recall, "ActiveRules") != (args.version == "new"):
        parser.error("Check PYTHONPATH before using model quota")
    with tempfile.TemporaryDirectory() as temp, args.output.open("x", encoding="utf-8", newline="") as out:
        run(Path(temp), args.version, args.topic, out)
