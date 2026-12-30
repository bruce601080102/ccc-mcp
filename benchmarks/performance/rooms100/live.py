"""Run the frozen set on MemoWagon with real Claude Code. One new project per scenario."""
import argparse
import csv
import re
import tempfile
import time
from pathlib import Path

from cases import CASES, rooms
from rules_haiku import MODEL, reported_model, send

from ccc_mcp.core.chat_stream import ChatWorkers
from ccc_mcp.service import CCCMCP


def scrub(text):
    return re.sub(r"(?:/private)?/var/folders/[^\s`'\",，。]+", "<temporary-path>", text)


def run(root, n, out):
    work = root / "work"
    work.mkdir()
    hub = CCCMCP(root / "data")
    hub.register_project(work, "demo", "local")
    hub.authorize_project_web("demo", "demo")
    hub.chat_workers = ChatWorkers()
    sequence = rooms(n)
    writer = csv.writer(out, lineterminator="\n")
    keys = {}
    try:
        for room, messages in enumerate(sequence, 1):
            key = hub.create_chat("demo", "claude", MODEL, "low")["id"]
            keys[key] = str(room)
            hub.chat_workers.prepare(hub.home)
            time.sleep(.6)
            for j, message in enumerate(messages, 1):
                final = room == len(sequence) and j == len(messages)
                start = time.monotonic()
                try:
                    elapsed, answer, usage, events = send(hub, key, message)
                except Exception as error:
                    writer.writerow([n, room, j, "", round(time.monotonic()-start, 4), "", "", "", "", "", "",
                                     message, type(error).__name__, int(final), 0 if final else "", "error"])
                    out.flush()
                    raise
                model = reported_model(hub, work, key, usage.get("cache_trace") or {})
                refs = [keys.get(s, "other") for e in events if e["kind"] == "memory" for s in e["text"].split(", ")]
                tools = [e["kind"] for e in events if e["kind"] in ("command", "tool", "file")]
                counts = usage["turn"]
                tokens = counts["input"] + counts["output"]
                exact = int(answer == CASES[n-1]["expected"]) if final else ""
                writer.writerow([n, room, j, model, elapsed, counts["input"], counts["cached"], counts["output"],
                                 tokens, ";".join(refs), ";".join(tools), message, scrub(answer), int(final), exact,
                                 "done"])
                out.flush()
                if usage["model"] != MODEL or not model.startswith(MODEL) or "other" in refs:
                    raise RuntimeError("Check model or source before proceeding")
                if final:
                    print(n, exact, elapsed, tokens, scrub(answer[:50]), flush=True)
    finally:
        hub.chat_workers.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", required=True, action="store_true", help="Consume real Haiku 5.5 quota")
    parser.add_argument("output", type=Path)
    parser.add_argument("--start", default=1, type=int, choices=range(1, 101))
    parser.add_argument("--end", default=100, type=int, choices=range(1, 101))
    args = parser.parse_args()
    with args.output.open("x", encoding="utf-8", newline="") as stream:
        csv.writer(stream, lineterminator="\n").writerow([
            "id", "room", "turn", "reported", "seconds", "input", "cached", "output", "tokens",
            "sources", "tools", "prompt", "answer", "final", "exact", "status"])
        for number in range(args.start, args.end + 1):
            with tempfile.TemporaryDirectory() as directory:
                run(Path(directory), number, stream)
