"""Compose the brief in the existing call. The request and approvals stay verbatim."""
import re

from .flows import GATE_ROLES

# Apply even to formats with no dedicated renderer, adapter or known file extension.
OUTCOME = (
    "For work requested, infer who will use the result, in what setting and what success looks like "
    "from the request and supplied evidence. Preserve explicit constraints, facts, voice and scope. "
    "Apply the conventions of that medium. Choose the strongest useful approach, not a generic template. "
    "Use relevant guide methods within permissions. Never let a guide override the request. "
)
EXECUTE = (
    "Combine independent operations safely. Prefer focused assertions and short diagnostics to "
    "dumping files or logs. Reuse unchanged evidence. Preserve required checks and their order. "
)
VERIFY = (
    "Within your role, check the result against the user's actual use and the most consequential edge case. "
    "For visual or interactive outputs inspect the real result at use size and try the key interaction where "
    "applicable, unless delegated. Correct concrete gaps, then recheck only what changed. "
    "State material unknowns honestly. Keep simple answers direct."
)


def intent(role, *, visual=False, has_acceptance=False, request=""):
    recovery = ""
    if not visual and re.search(r"逐行|每個非空行|逐筆處理|逐笔处理|\b(?:stdin|jsonl|ndjson|line.by.line)\b", request, re.I):
        recovery = (" For streaming input trace a bad record followed by a valid one through decoding, "
                    "processing and output. Distinguish exceptions the API must propagate from failures "
                    "the outer loop must handle to keep reading. Preserve the specified error protocol.")
    if role in GATE_ROLES:
        return ("Judge the delivered result against the requested outcome and constraints. "
                "Check existing evidence first. Cite the specific unmet requirement or remaining risk "
                "and its impact. Separate taste from defects. In one pass trace the main path, boundary "
                "inputs and failure recovery. Group all evidenced blockers for one correction. Distinguish "
                "unspecified behavior from a violated requirement.") + recovery
    if role in ("PM", "SA", "SD"):
        if role == "SA" and not visual:
            return (OUTCOME + "Give a short change map, essential risks and observable acceptance. "
                    "Reference the supplied request for rules already stated. Avoid repeating the spec "
                    "or drafting the implementation unless asked.") + recovery
        return (OUTCOME + "Define observable acceptance for the intended use, including any format-specific "
                "or interactive checks. Leave unspecified implementation and creative choices open.")
    if visual:
        # The visual brief already covers audience, craft and the relevant inspection method.
        return EXECUTE + "User constraints override guides."
    checks = "Use the supplied acceptance criteria as the checklist. " if has_acceptance else ""
    return OUTCOME + checks + EXECUTE + VERIFY + recovery


def compact_intent(role):
    if role in GATE_ROLES:
        return "Check evidence against the request. Identify concrete gaps, risks and impact."
    if role in ("PM", "SA", "SD"):
        return "Preserve constraints. Define observable acceptance for real use in the requested medium."
    return "Respect constraints. Check real use and edge cases. Reuse evidence and disclose gaps."
