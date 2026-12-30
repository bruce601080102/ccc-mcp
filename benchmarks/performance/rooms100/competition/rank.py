"""Rebuild the 100 matched comparisons using saved messages only."""
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from cases import CASES  # noqa: E402
from score import read_runs, summary  # noqa: E402

NAMES = {
    "memo": "MemoWagon",
    "native": "Claude Code",
    "orca": "Orca",
    "vk": "Vibe Kanban",
    "paper": "Paperclip",
    "hands": "OpenHands",
}


def export(path, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def sensitivity(pairs):
    with (ROOT / "controls.csv").open(encoding="utf-8", newline="") as f:
        signals = list(csv.DictReader(f))
    with (ROOT / "interruptions.csv").open(encoding="utf-8", newline="") as f:
        interruptions = list(csv.DictReader(f))
    results = []
    for key in NAMES.keys() - {"memo"}:
        # Native 41 has a reconstructed time. VK 30 includes a monitoring pause.
        special = {"native": {41}, "vk": {30}}.get(key, set())
        invalid = special | {int(r["id"]) for r in interruptions if r["setup"] == key}
        denied = {int(r["id"]) for r in signals if r["setup"] == key and r["fenced"] == "1"}
        memory = {int(r["id"]) for r in signals if r["setup"] == key and r["fenced"] == "1"
                  and r["memory_path"] == "1"}
        for scope, blocked in (("memory", memory), ("all", denied)):
            kept = [r for r in pairs if r["id"] not in blocked | invalid]
            values = dict(against=NAMES[key], exclude=scope, n=len(kept),
                          blocked_cases=len(blocked), excluded_ids="|".join(map(str, sorted(blocked | invalid))))
            for group, name in (("memo", "memo"), (key, "other")):
                for metric in ("exact", "tokens", "seconds"):
                    values[name + "_" + metric] = round(sum(r[group + "_" + metric] for r in kept), 4)
            results.append(values)
    return sorted(results, key=lambda r: (r["exclude"], r["against"]))


def compare(files):
    runs = {key: read_runs(path) for key, path in files.items()}
    scores = {key: summary(rows) for key, rows in runs.items()}
    with (ROOT / "interruptions.csv").open(encoding="utf-8", newline="") as f:
        stops = list(csv.DictReader(f))
    for k, values in scores.items():
        values["hit_rate_pct"] = round(100 * values["exact"] / values["n"], 2)
        finals = [r for r in runs[k] if r["final"] == "1"]
        values["spacing_only"] = sum(
            "".join(r["answer"].split()).removesuffix("。") == "".join(case["expected"].split())
            for r, case in zip(finals, CASES, strict=True)
        )
        values["interrupted"] = sum(r["setup"] == k for r in stops)
        values["completed_seconds"] = values["seconds"]
        values["completed_tokens"] = values["tokens"]
    stops = [item for item in stops if item["setup"] in scores]
    for stop in stops:
        total = scores[stop["setup"]]
        assert int(stop["tokens"]) == int(stop["input"]) + int(stop["output"])
        for field in ("input", "cached", "output", "tokens"):
            total[field] += int(stop[field])
        total["seconds"] = round(total["seconds"] + float(stop["seconds"]), 4)
    pairs = []
    for n, case in enumerate(CASES, 1):
        row = dict(id=n, level=(n - 1) // 20 + 1, topic=case["topic"], expected=case["expected"])
        for key, rows in runs.items():
            turns = [r for r in rows if int(r["id"]) == n]
            stats = summary(turns)
            row[key + "_answer"] = turns[-1]["answer"]
            for metric in ("exact", "tokens", "seconds"):
                row[key + "_" + metric] = stats[metric]
        for stop in stops:
            if int(stop["id"]) == n:
                k = stop["setup"]
                row[k + "_tokens"] += int(stop["tokens"])
                row[k + "_seconds"] = round(row[k + "_seconds"] + float(stop["seconds"]), 4)
        pairs.append(row)

    board = []
    for key, stats in scores.items():
        assert sum(r[key + "_tokens"] for r in pairs) == stats["tokens"]
        assert round(sum(r[key + "_seconds"] for r in pairs), 4) == stats["seconds"]
        rank = {}
        for metric in ("exact", "tokens", "seconds", "completed_tokens", "completed_seconds"):
            direction = -1 if metric == "exact" else 1
            rank[metric + "_rank"] = 1 + sum(
                other[metric] * direction < stats[metric] * direction for other in scores.values()
            )
        levels = {f"level_{k}": sum(r[key + "_exact"] for r in pairs if r["level"] == k)
                  for k in range(1, 6)}
        board.append(dict(name=NAMES[key], **stats, **rank, **levels))

    comparison = []
    for key in sorted(scores.keys() - {"memo"}):
        def less(row, metric, other=key):
            return row["memo_" + metric] < row[other + "_" + metric]

        def better(row, other=key):
            return (row["memo_tokens"] <= row[other + "_tokens"]
                    and row["memo_seconds"] <= row[other + "_seconds"]
                    and (less(row, "tokens", other) or less(row, "seconds", other)))

        both = [r for r in pairs if r["memo_exact"] and r[key + "_exact"]]
        lost = [r["id"] for r in pairs if not r["memo_exact"] and r[key + "_exact"]]
        comparison.append(dict(
            against=NAMES[key], both_exact=len(both), only_memo=scores["memo"]["exact"] - len(both),
            only_other=len(lost), neither=len(pairs) - scores["memo"]["exact"] - len(lost),
            other_only_ids="|".join(map(str, lost)),
            fewer_tokens=sum(less(r, "tokens") for r in pairs),
            faster=sum(less(r, "seconds") for r in pairs),
            efficient_and_correct=sum(better(r) and r["memo_exact"] for r in pairs),
            efficient_both_correct=sum(better(r) for r in both),
            saved_pct=round(100 * (1 - scores["memo"]["tokens"] / scores[key]["tokens"]), 2),
            time_reduction_pct=round(100 * (1 - scores["memo"]["seconds"] / scores[key]["seconds"]), 2),
        ))
    return sorted(board, key=lambda r: r["exact_rank"]), pairs, sorted(comparison, key=lambda r: r["against"])


if __name__ == "__main__":
    inputs = {k: ROOT / (k + ".csv") for k in NAMES}
    inputs["memo"] = ROOT.parent / "haiku2.csv"
    ranking, cases, comparisons = compare(inputs)
    invalid = list(csv.DictReader((ROOT / "vk-invalid.csv").read_text(encoding="utf-8").splitlines(keepends=True)))
    with (ROOT / "interruptions.csv").open(encoding="utf-8", newline="") as f:
        audits = [r for r in csv.DictReader(f) if r["setup"] == "vk"]
    assert len(invalid) == 20 and len(audits) == 9
    assert {r["id"] for r in audits} == {r["id"] for r in invalid}
    for item in audits:
        rows = [r for r in invalid if r["id"] == item["id"]]
        stats = summary(rows)
        for field in ("input", "cached", "output", "tokens", "seconds"):
            assert float(item[field]) == stats[field]
    export(ROOT / "sensitivity.csv", sensitivity(cases))
    export(ROOT / "ranking.csv", ranking)
    export(ROOT / "pairs.csv", cases)
    export(ROOT / "comparisons.csv", comparisons)
