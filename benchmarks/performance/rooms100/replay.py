"""Replay only user statements. No simulated model replies, generation or network."""
import argparse
import csv
import statistics
import tempfile
import time
from pathlib import Path

from cases import CASES, grade, rooms

from ccc_mcp.core.chat_index import index_turn
from ccc_mcp.core.recall import recall
from ccc_mcp.service import CCCMCP


def replay(root, n, case, sequence=None):
    hub = CCCMCP(root / "data")
    sequence = sequence or rooms(n)
    for name in ("demo", "neighbor"):
        (root / name).mkdir()
        hub.register_project(root / name, name, "local")
    with hub.store.transaction() as conn:
        count = 0

        def store(project, room, msg):
            nonlocal count
            count += 1
            uid = f"turn-{count}"
            conn.execute("INSERT INTO chat_turns(id,chat_id,project_id,prompt,files,status,created,next_mode) "
                         "VALUES(?,?,?,?,'[]','DONE',?,'chat')", (uid, str(room), project, msg, f"{count:05d}"))
            index_turn(conn, project, uid)

        for room, messages in enumerate(sequence, 1):
            for msg in messages[:-1] if room == len(sequence) else messages:
                store("demo", room, msg)
        store("neighbor", "other", case["history"].split("//")[0] + " 此為隔離標記 NX981。")
    elapsed = []
    for _ in range(6):
        started = time.perf_counter_ns()
        matches = recall(hub, "demo", case["question"], omit_chat=str(len(sequence)))
        elapsed.append((time.perf_counter_ns()-started) / 1e6)
    evidence = " / ".join(r["excerpt"] for r in matches)
    missing, excess = grade(case, evidence)
    return [n, case["topic"], int(not (missing or excess)), missing, excess, int("NX981" in evidence or any(
        r["source"] == "other" for r in matches)), round(elapsed[0], 4), round(statistics.median(elapsed[1:]), 4), evidence]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--extra", action="store_true", help="Use the 12 independent local probes")
    args = parser.parse_args()
    dataset = CASES
    if args.extra:
        with Path(__file__).with_name("extra.psv").open(encoding="utf-8", newline="") as src:
            dataset = list(csv.DictReader(src, delimiter="|"))
    with args.output.open("x", encoding="utf-8", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["id", "topic", "pass", "missing", "excess", "leak", "cold_ms", "median_ms", "evidence"])
        for i, row in enumerate(dataset, 1):
            with tempfile.TemporaryDirectory() as folder:
                sequence = None
                if args.extra:
                    sequence = [r.split("~~") for r in row["history"].split("//")] + [[row["question"]]]
                writer.writerow(replay(Path(folder), i, row, sequence))
