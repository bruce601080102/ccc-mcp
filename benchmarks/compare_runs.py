"""Compare paired, independently verified direct and ccc-mcp runs from a CSV file."""

import argparse
import csv
import hashlib
import json
import math
import re
import statistics
from collections import defaultdict


def _totals(pairs, route):
    return {k: round(sum(p[route][k] for p in pairs), 6)
            for k in ("tokens", "seconds", "launches", "interventions", "cached")}


def compare(rows, *, same_prompt=False, originals=None):
    prompts = {}
    verified = {}
    runs = []
    pairs = defaultdict(dict)
    for row in rows:
        key = tuple(row[k].strip() for k in ("task", "revision", "model", "checks", "trial"))
        environment = row.get("environment", "").strip() if "environment" in row else "unspecified"
        key = (*key[:-1], environment, key[-1])
        route = row["route"]
        if not all(key) or route not in {"direct", "ccc"} or route in pairs[key]:
            raise ValueError(f"Missing key or unexpected duplicate route for {key}")
        for field in ("request_sha256", "prompt_sha256"):
            digest = row.get(field, "").strip()
            if not digest and not same_prompt and originals is None and field not in row:
                continue
            if not re.fullmatch("[a-f0-9]{64}", digest):
                raise ValueError(f"Invalid {field} for {key}")
            # All trials of a task share the user request. The wire prompt may contain per-trial IDs.
            group = key[:-1] if field == "request_sha256" else key
            if field == "prompt_sha256" and not same_prompt and originals is not None:
                continue
            if prompts.setdefault((field, group), digest) != digest:
                raise ValueError(f"Mismatched {field} for {group}")
        if row["passed"] not in {"0", "1"}:
            raise ValueError("passed must be 0 or 1")
        seconds = float(row["seconds"])
        counts = [int(row[k]) for k in ("input", "cached", "output", "launches", "interventions")]
        if not math.isfinite(seconds) or seconds <= 0 or min(counts) < 0 or counts[1] > counts[0]:
            raise ValueError(f"Invalid counters for {key}")
        if originals is not None:
            request = row["request_sha256"].strip()
            calls = [row["prompt_sha256"].strip(), *row.get("followup_sha256", "").split()]
            if len(calls) != counts[3]:
                raise ValueError(f"Expected one prompt per launch for {key} {route}")
            for digest in (request, *calls):
                text = originals.get(digest)
                if (not isinstance(text, str) or not text.strip()
                        or hashlib.sha256(text.encode("utf-8")).hexdigest() != digest):
                    raise ValueError(f"Missing or altered prompt for {key} {route}")
                verified[digest] = text
            runs.append(dict(task=key[0], revision=key[1], model=key[2], checks=key[3], environment=environment,
                             trial=key[-1], route=route, request=request, calls=calls))
        pairs[key][route] = dict(passed=int(row["passed"]), seconds=seconds,
                                 tokens=counts[0] + counts[2], cached=counts[1],
                                 launches=counts[3], interventions=counts[4])
    if not pairs or any(len(pair) != 2 for pair in pairs.values()):
        raise ValueError("Provide both direct and ccc for each trial")
    result = {"pairs": len(pairs)}
    if originals is not None:
        result.update(prompt_scope="request_and_first_call" if same_prompt else "request",
                      prompts=verified, prompt_runs=runs)
    successful = [p for p in pairs.values() if all(run["passed"] for run in p.values())]
    result["both_passed"] = len(successful)
    for route in ("direct", "ccc"):
        result[route] = {"passed": sum(pair[route]["passed"] for pair in pairs.values())}
        if successful:
            for k in ("tokens", "cached", "seconds", "launches", "interventions"):
                result[route][k] = statistics.median(pair[route][k] for pair in successful)
    result["ccc_within_token_target"] = sum(p["ccc"]["tokens"] <= p["direct"]["tokens"] for p in successful)
    # Medians can hide an expensive retry. Keep every failed delivery in total spend.
    for route in ("direct", "ccc"):
        result[route]["all_trials"] = _totals(pairs.values(), route)
        result[route]["matched_successes"] = _totals(successful, route)
    groups = defaultdict(list)
    for key, pair in pairs.items():
        groups[key[:-1]].append(pair)
    result["groups"] = []
    for (task, revision, model, checks, env), trials in sorted(groups.items()):
        complete = [p for p in trials if all(r["passed"] for r in p.values())]
        within = sum(p["ccc"]["tokens"] <= p["direct"]["tokens"] for p in complete)
        result["groups"].append(dict(task=task, revision=revision, model=model, checks=checks, environment=env,
                                     trials=len(trials), both_passed=len(complete), within_target=within,
                                     repeated_success_within_target=len(trials) >= 2 and within == len(trials),
                                     direct=_totals(trials, "direct"), ccc=_totals(trials, "ccc")))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_file")
    parser.add_argument("--same-prompt", action="store_true",
                        help="Require matching SHA-256 for the request and first CLI input.")
    parser.add_argument("--prompts", help="Include verified benchmark text from a SHA-256 to text JSON object.")
    options = parser.parse_args()
    originals = None
    if options.same_prompt and not options.prompts:
        parser.error("--same-prompt requires --prompts with all original inputs")
    if options.prompts:
        with open(options.prompts, encoding="utf-8") as source:
            originals = json.load(source)
        if not isinstance(originals, dict):
            parser.error("--prompts requires a JSON object")
    with open(options.csv_file, encoding="utf-8-sig", newline="") as source:
        print(json.dumps(compare(csv.DictReader(source), same_prompt=options.same_prompt, originals=originals),
                         ensure_ascii=False, indent=2))
