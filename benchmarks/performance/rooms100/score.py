"""Validate all billed turns against the frozen input sequence, then report the pre-run gate."""
import argparse
import csv
import math
import statistics
from pathlib import Path

from cases import CASES, grade, rooms


def read_runs(path):
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    expected = [(n, i, j, prompt, i == len(rooms(n)) and j == len(messages))
                for n in range(1, len(CASES) + 1) for i, messages in enumerate(rooms(n), 1)
                for j, prompt in enumerate(messages, 1)]
    if len(rows) != len(expected):
        raise ValueError(f"Expected {len(expected)} sends. Found {len(rows)}.")
    for row, (n, i, j, prompt, final) in zip(rows, expected, strict=True):
        actual = tuple(int(row[k]) for k in ("id", "room", "turn"))
        if actual != (n, i, j) or row["prompt"] != prompt or int(row["final"]) != int(final):
            raise ValueError(f"Different workload at {actual}")
        if row["status"] != "done" or not row["reported"].startswith("claude-haiku-5-5"):
            raise ValueError(f"Missing result or wrong model at {actual}")
        if (int(row["input"]) <= 0 or int(row["output"]) <= 0
                or not 0 <= int(row["cached"]) <= int(row["input"])) or int(row["tokens"]) != (
                int(row["input"]) + int(row["output"])):
            raise ValueError(f"Bad usage at {actual}")
        if not 0 < float(row["seconds"]) < math.inf:
            raise ValueError(f"Bad time at {actual}")
        exact = str(int(row["answer"].strip() == CASES[n-1]["expected"])) if final else ""
        if row["exact"] != exact:
            raise ValueError(f"Check grade at {actual}")
    return rows


def summary(rows):
    finals = [r for r in rows if r["final"] == "1"]
    times = sorted(float(r["seconds"]) for r in rows)
    return {
        "n": len(finals), "exact": sum(int(r["exact"]) for r in finals),
        "sends": len(rows), "tools": sum(bool(r["tools"]) for r in rows),
        **{k: sum(int(r[k]) for r in rows) for k in ("input", "cached", "output", "tokens")},
        "seconds": round(sum(times), 4), "median": round(statistics.median(times), 4),
        "p95": times[math.ceil(.95 * len(times))-1],
    }


def write_table(rows, evidence, path):
    """Join independently captured inputs for diagnosis without changing the verdict."""
    with evidence.open(encoding="utf-8", newline="") as stream:
        contexts = list(csv.DictReader(stream))
    if [r["id"] for r in contexts] != [str(i) for i in range(1, 101)]:
        raise ValueError("Missing or duplicate context")
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["id", "level", "topic", "question", "expected", "actual", "exact", "sources",
                         "missing_in_user_quotes", "extra_in_user_quotes", "sends", "tokens", "seconds"])
        for n, (case, context) in enumerate(zip(CASES, contexts, strict=True), 1):
            turns = [r for r in rows if int(r["id"]) == n]
            last = turns[-1]
            missing, extra = grade(case, context["user_facts"])
            stats = summary(turns)
            writer.writerow([n, (n - 1) // 20 + 1, case["topic"], case["question"], case["expected"],
                             last["answer"], last["exact"], last["sources"], missing, extra,
                             stats["sends"], stats["tokens"], stats["seconds"]])


def report(rows, offline):
    groups = [summary([r for r in rows if start < int(r["id"]) <= start+20]) for start in range(0, 100, 20)]
    total = summary(rows)
    for i, group in enumerate(groups, 1):
        print(i, group)
    print("all", total)
    print("misses", [r["id"] for r in rows if r["exact"] == "0"])
    with offline.open(encoding="utf-8", newline="") as stream:
        local = list(csv.DictReader(stream))
    gate = {
        "accuracy": total["exact"] >= 95 and all(g["exact"] >= 18 for g in groups),
        "isolation": [r["id"] for r in local] == [str(i) for i in range(1, 101)]
        and all(r["leak"] == "0" for r in local) and all("other" not in r["sources"] for r in rows),
        "time": total["seconds"] * 24 <= 48.8263 * total["sends"],
        "tokens": total["tokens"] * 24 <= 188116 * total["sends"],
    }
    print(gate)
    return all(gate.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("replay", type=Path)
    parser.add_argument("--table", nargs=2, type=Path, metavar=("EVIDENCE", "OUTPUT"))
    args = parser.parse_args()
    rows = read_runs(args.results)
    if args.table:
        write_table(rows, *args.table)
    print("eligible" if report(rows, args.replay) else "hold")
