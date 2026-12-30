"""Opt-in Claude Code control for rules_haiku. Each topic has a separate empty project."""
import argparse
import csv
import json
import tempfile
import time
from pathlib import Path

from rules_haiku import DISTRACTIONS, MODEL, PROJECT_RULE, TOPICS

from ccc_mcp.adapters.usage import ClaudeUsage
from ccc_mcp.core.chat_stream import ClaudeStream


def run(topic, repo, writer):
    first, change, question, expected = TOPICS[topic]
    rooms = [(first, DISTRACTIONS[0]), (DISTRACTIONS[1], change), (DISTRACTIONS[2], question)]
    for room, messages in enumerate(rooms, 1):
        # Keep the same CLI available, with no MemoWagon server or retrieved messages.
        # Attach the same operator-supplied rule in the same room, never a prior chat.
        cmd = ["claude", "--print", "--verbose", "--output-format", "stream-json",
               "--model", MODEL, "--effort", "low", "--permission-mode", "acceptEdits",
               "--tools", "Bash,Read,Edit,Write,Glob,Grep", "--allowedTools", "Bash,Read,Edit,Write,Glob,Grep",
               "--disallowedTools", "Bash(memowagon:*),Bash(ccc-mcp:*),Bash(git push:*)",
               "--setting-sources", "", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}']
        if topic == "poster" and room == 3:
            cmd.extend(["--append-system-prompt", PROJECT_RULE])
        stream = ClaudeStream()
        try:
            time.sleep(.6)
            for turn, prompt in enumerate(messages, 1):
                meter = ClaudeUsage()
                models, calls = set(), []
                start = time.monotonic()
                stream.submit(cmd, repo, None, stream.session, prompt)
                while True:
                    raw = stream.lines.get(timeout=120)
                    if not raw or time.monotonic() - start > 120:
                        raise RuntimeError("No completed reply")
                    event = json.loads(raw)
                    meter.feed(event)
                    if event["type"] == "assistant":
                        msg = event["message"]
                        models.add(msg["model"])
                        calls.extend(c["name"] for c in msg["content"] if c["type"] == "tool_use")
                    if event["type"] == "result":
                        break
                elapsed = round(time.monotonic() - start, 4)
                if event.get("is_error") or not models or not all(m.startswith(MODEL) for m in models):
                    raise RuntimeError("Missing successful Haiku 5.5 reply")
                stream.session = event["session_id"]
                counts = meter.result(time.time())["turn"]
                answer = event["result"].strip()
                final = room == 3 and turn == 2
                writer.writerow([topic, room, turn, "|".join(sorted(models)), elapsed, counts["input"],
                                 counts["cached"], counts["output"], counts["input"] + counts["output"],
                                 "|".join(calls), prompt, answer, int(answer == expected) if final else ""])
                print(topic, room, turn, elapsed, answer[:30], flush=True)
        finally:
            stream.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True, help="Spend quota on 24 Haiku 5.5 replies")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with args.output.open("x", encoding="utf-8", newline="") as out:
        table = csv.writer(out, lineterminator="\n")
        table.writerow(["topic", "room", "turn", "reported", "seconds", "input", "cached", "output",
                        "tokens", "tools", "prompt", "answer", "exact_final"])
        for name in TOPICS:
            with tempfile.TemporaryDirectory() as folder:
                run(name, Path(folder), table)
            out.flush()
