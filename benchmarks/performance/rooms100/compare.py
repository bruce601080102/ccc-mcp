"""Join two verified runs by scenario. Time and tokens include every send."""
import argparse
import csv
from pathlib import Path

from cases import CASES
from score import read_runs, summary


def compare(first, second, output):
    runs = [read_runs(path) for path in (first, second)]
    with output.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["id", "topic", "expected", "first_answer", "second_answer", "first_exact",
                         "second_exact", "first_tokens", "second_tokens", "first_seconds", "second_seconds",
                         "token_reduction_pct", "time_reduction_pct"])
        pairs = []
        for i, case in enumerate(CASES, 1):
            a, b = ([r for r in data if r["id"] == str(i)] for data in runs)
            x, y = summary(a), summary(b)
            writer.writerow([i, case["topic"], case["expected"], a[-1]["answer"], b[-1]["answer"],
                             x["exact"], y["exact"], x["tokens"], y["tokens"], x["seconds"], y["seconds"],
                             round(100 * (1 - y["tokens"] / x["tokens"]), 2),
                             round(100 * (1 - y["seconds"] / x["seconds"]), 2)])
            pairs.append((i, x, y))
    print("now exact", [i for i, x, y in pairs if y["exact"] > x["exact"]])
    print("no longer exact", [i for i, x, y in pairs if y["exact"] < x["exact"]])
    for k in ("tokens", "seconds"):
        print(k, "less", sum(y[k] < x[k] for _, x, y in pairs), "more", sum(y[k] > x[k] for _, x, y in pairs))
    both = [(x, y) for _, x, y in pairs if y["tokens"] < x["tokens"] and y["seconds"] < x["seconds"]]
    print("both lower", len(both), "also exact in both runs", sum(x["exact"] and y["exact"] for x, y in both))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    compare(args.first, args.second, args.output)
