"""Compare paired, independently verified direct and MemoWagon runs from a CSV file."""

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


def _usage_present(pair):
    return all(run["tokens"] > 0 and run["launches"] > 0 for run in pair.values())


def _within_token_target(pair):
    return _usage_present(pair) and pair["ccc"]["tokens"] <= pair["direct"]["tokens"]


def _gaps(pair):
    """Explain each decision without ranking a failed or unmeasured delivery by speed."""
    gaps = []
    for name, run in pair.items():
        if not run["passed"]:
            gaps.append(name + "_failed")
        if not run["timing_valid"]:
            gaps.append(name + "_invalid_time")
        if not run["tokens"] or not run["launches"]:
            gaps.append(name + "_missing_usage")
        if run["interventions"]:
            gaps.append(name + "_assisted")
    if gaps:
        return sorted(gaps)
    if pair["ccc"]["tokens"] >= pair["direct"]["tokens"]:
        gaps.append("tokens")
    if pair["ccc"]["seconds"] >= pair["direct"]["seconds"]:
        gaps.append("seconds")
    return gaps


def _wins_both(pair):
    return not _gaps(pair)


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
        if row.get("timing_valid", "1") not in {"0", "1"}:
            raise ValueError("timing_valid must be 0 or 1")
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
                                 timing_valid=row.get("timing_valid", "1") == "1",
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
    timed = [p for p in successful if all(r["timing_valid"] for r in p.values())]
    result["timed_successes"] = len(timed)
    measured = [p for p in successful if _usage_present(p)]
    result["measured_successes"] = len(measured)
    for route in ("direct", "ccc"):
        result[route] = {"passed": sum(pair[route]["passed"] for pair in pairs.values())}
        if successful:
            for k in ("tokens", "cached", "seconds", "launches", "interventions"):
                subset = successful
                if k == "seconds":
                    subset = timed
                elif k in ("tokens", "cached"):
                    subset = measured
                result[route][k] = statistics.median(pair[route][k] for pair in subset) if subset else None
    result["ccc_within_token_target"] = sum(map(_within_token_target, successful))
    result["strict_wins"] = sum(_wins_both(p) for p in pairs.values())
    result["misses"] = [
        dict(task=task, revision=revision, model=model, checks=checks, environment=env, trial=trial,
             reasons=gaps, direct=pair["direct"], ccc=pair["ccc"])
        for (task, revision, model, checks, env, trial), pair in sorted(pairs.items())
        if (gaps := _gaps(pair))
    ]
    # Medians can hide an expensive retry. Keep every failed delivery in total spend.
    for route in ("direct", "ccc"):
        result[route]["all_trials"] = _totals(pairs.values(), route)
        result[route]["matched_successes"] = _totals(successful, route)
        result[route]["timed_successes"] = _totals(timed, route)
    groups = defaultdict(list)
    for key, pair in pairs.items():
        groups[key[:-1]].append(pair)
    result["groups"] = []
    for (task, revision, model, checks, env), trials in sorted(groups.items()):
        complete = [p for p in trials if all(r["passed"] for r in p.values())]
        within = sum(map(_within_token_target, complete))
        result["groups"].append(dict(task=task, revision=revision, model=model, checks=checks, environment=env,
                                     trials=len(trials), both_passed=len(complete), within_target=within,
                                     strict_wins=sum(_wins_both(p) for p in trials),
                                     repeated_strict_win=len(trials) >= 2 and all(map(_wins_both, trials)),
                                     repeated_success_within_target=len(trials) >= 2 and within == len(trials),
                                     direct=_totals(trials, "direct"), ccc=_totals(trials, "ccc")))
    return result


def compare_four_way(rows, *, originals, same_prompt=False):
    """Require a complete direct/ccc × off/on matrix before separating Skill variants."""
    if not originals:
        raise ValueError("Four-way comparison needs original prompts")
    variants = {"off": [], "on": []}
    requests = {}
    trials = defaultdict(set)
    for row in rows:
        skill = row.get("skill")
        if skill not in variants:
            raise ValueError("Expected skill off or on")
        task = row["task"].strip()
        digest = row.get("request_sha256", "").strip()
        if requests.setdefault(task, digest) != digest:
            raise ValueError(f"Different user requests for {task}")
        key = tuple(row[k].strip() for k in ("task", "revision", "model", "checks", "environment", "trial"))
        trials[key].add(skill)
        variants[skill].append(row)
    if any(len(seen) != 2 for seen in trials.values()):
        raise ValueError("Each trial needs both Skill variants")
    return {skill: compare(data, same_prompt=same_prompt, originals=originals)
            for skill, data in variants.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_file")
    parser.add_argument("--same-prompt", action="store_true",
                        help="Require matching SHA-256 for the request and first CLI input.")
    parser.add_argument("--four-way", action="store_true", help="Validate Skill off/on pairs together.")
    parser.add_argument("--prompts", help="Include verified benchmark text from a SHA-256 to text JSON object.")
    options = parser.parse_args()
    originals = None
    if options.four_way and not options.prompts:
        parser.error("--four-way requires --prompts with all original inputs")
    if options.same_prompt and not options.prompts:
        parser.error("--same-prompt requires --prompts with all original inputs")
    if options.prompts:
        with open(options.prompts, encoding="utf-8") as source:
            originals = json.load(source)
        if not isinstance(originals, dict):
            parser.error("--prompts requires a JSON object")
    with open(options.csv_file, encoding="utf-8-sig", newline="") as source:
        report = compare_four_way if options.four_way else compare
        print(json.dumps(report(csv.DictReader(source), same_prompt=options.same_prompt, originals=originals),
                         ensure_ascii=False, indent=2))
