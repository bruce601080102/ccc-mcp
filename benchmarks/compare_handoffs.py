"""Score one independently graded role handoff against one frozen competitor run.

Inputs are real execution receipts. Keep rejected pairs in the denominator of
the overall report, but never award them a saving or extrapolate a winner.
"""

import math
import re


def _tokens(run):
    total = 0
    for _, _, inputs, cached, outputs in run["usage"]:
        if (not all(type(n) is int for n in (inputs, cached, outputs))
                or not 0 <= cached <= inputs or outputs < 0 or not inputs + outputs):
            raise ValueError("Invalid role counters")
        total += inputs + outputs
    if (not total or total != run["tokens"] or not math.isfinite(run["seconds"])
            or run["seconds"] <= 0 or run.get("alerts")):
        raise ValueError("Incomplete metering")
    return total


def _handoff(run):
    targets = [item for item in run.get("links", ()) if item.get("to")]
    if not all(x.get("confirmed") is True and x.get("chars", 0) > 0 and
               re.fullmatch("[0-9a-f]{64}", x.get("hash", "")) for x in targets):
        return False
    stages = {"sa": "sa", "sd/rd": "builder", "rd": "builder", "builder": "builder", "review": "review"}
    roles = [role.lower() for role, status, *_ in run["usage"]
             if role.lower() in stages and status.lower() in ("done", "succeeded")]
    path = [stages[role] for role in roles]
    if not path or path[0] != "sa" or path[-1] != "review" or "builder" not in path:
        return False
    if [x["to"] for x in targets] != path[1:]:
        return False
    if run["pinned"]:
        guides = [(name.lower(), skill) for name, skill, mode in run["proof"] if mode in ("全文", "讀檔")]
        if any((role, run["guide"]) not in guides for role in roles):
            return False
    return True


def compare_handoff(ours, other):
    """Compare matched, completed runs. Include all attempts, including failed ones."""
    for field in ("topic", "trial", "prompt_sha", "initial_sha", "checks_sha", "models", "effort",
                  "pinned", "guide", "guide_sha"):
        if (field != "pinned" and not ours.get(field)) or ours[field] != other[field]:
            raise ValueError(f"Mismatched {field}")
    a, b = _tokens(ours), _tokens(other)
    gaps = []
    for label, run in (("ccc", ours), ("reference", other)):
        if run["passed"] is not True:
            gaps.append(label + "_failed")
        if not _handoff(run):
            gaps.append(label + "_handoff")
        if run["interventions"]:
            gaps.append(label + "_assisted")
    return dict(gaps=gaps, tokens=a, baseline=b, saved=None if gaps else 1 - a / b,
                cheaper=not gaps and a < b, target=not gaps and a * 10 <= b * 7,
                faster=not gaps and ours["seconds"] < other["seconds"])
