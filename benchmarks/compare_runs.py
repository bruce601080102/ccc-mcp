"""Compare paired, independently verified direct and ccc-mcp runs from a CSV file."""

import csv
import json
import math
import statistics
import sys
from collections import defaultdict


def compare(rows):
    pairs = defaultdict(dict)
    for row in rows:
        key = tuple(row[k].strip() for k in ("task", "revision", "model", "checks", "trial"))
        route = row["route"]
        if not all(key) or route not in {"direct", "ccc"} or route in pairs[key]:
            raise ValueError(f"Missing key or unexpected duplicate route for {key}")
        if row["passed"] not in {"0", "1"}:
            raise ValueError("passed must be 0 or 1")
        seconds = float(row["seconds"])
        counts = [int(row[k]) for k in ("input", "cached", "output", "launches", "interventions")]
        if not math.isfinite(seconds) or seconds <= 0 or min(counts) < 0 or counts[1] > counts[0]:
            raise ValueError(f"Invalid counters for {key}")
        pairs[key][route] = dict(passed=int(row["passed"]), seconds=seconds,
                                 tokens=counts[0] + counts[2], cached=counts[1],
                                 launches=counts[3], interventions=counts[4])
    if not pairs or any(len(pair) != 2 for pair in pairs.values()):
        raise ValueError("Provide both direct and ccc for each trial")
    result = {"pairs": len(pairs)}
    successful = [p for p in pairs.values() if all(run["passed"] for run in p.values())]
    result["both_passed"] = len(successful)
    for route in ("direct", "ccc"):
        result[route] = {"passed": sum(pair[route]["passed"] for pair in pairs.values())}
        if successful:
            for k in ("tokens", "cached", "seconds", "launches", "interventions"):
                result[route][k] = statistics.median(pair[route][k] for pair in successful)
    result["ccc_within_token_target"] = sum(p["ccc"]["tokens"] <= p["direct"]["tokens"] for p in successful)
    return result


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8-sig", newline="") as source:
        print(json.dumps(compare(csv.DictReader(source)), indent=2))
