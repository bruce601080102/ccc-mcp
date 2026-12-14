"""Route implementation-only findings to a builder and a subsequent code review."""

import re

from .flows import BUILDER_ROLES, VERIFYING_GATES, parse_findings

# Older reports have no explicit tag. Recognise only a standalone absence statement.
# A mixed report, a design omission or a security objection must still go through the gate.
_ARTIFACT = r"(?:routes?|screens?|endpoints?|tests?|files?|pages?|handlers?|implementation|protections?)"
_ABSENT = re.compile(
    rf"(?:[\w ,/-]+\b{_ARTIFACT} (?:(?:is|are) (?:still )?(?:missing|absent|not (?:yet )?implemented)"
    r"|ha(?:s|ve) not been implemented)"
    rf"|(?:there (?:is|are)|[\w ,/-]+ ha(?:s|ve)) no [\w ,/-]+\b{_ARTIFACT}"
    r"|[\w、，與及 /-]+(?:路由|畫面|頁面|測試|檔案|端點)(?:仍然|仍|還)?(?:缺少|缺失|不存在|尚未實作|尚未建立))"
    r"(?:, (?:including |leaving no |so (?:the host|the repository|the required) )[^.;!?]+)?[.。]?",
    re.I)
_DESIGN = re.compile(
    r"\b(?:design|plan|specification|spec|proposal|architecture|contract|proposed|contradiction|unsafe|"
    r"insecure|attack|bypass|vulnerable|but|however)\b|設計|規格|計畫|漏洞|繞過", re.I)
_FOLLOW_UP = re.compile(r"\. (?:The AI needs to (?:implement|add) |There is no implementation of )", re.I)


def missing_artifact(claim):
    if _DESIGN.search(claim):
        return False
    if claim.startswith("[implementation] "):
        return True
    # A call to add the absent files can follow the observation. Do not swallow another objection.
    parts = _FOLLOW_UP.split(claim, maxsplit=1)
    if len(parts) > 1 and re.search(r"[;!?]|\.\s", parts[1]):
        return False
    return bool(_ABSENT.fullmatch(parts[0]))


_UNAVAILABLE = re.compile(
    r"(?:[\w ,/-]+ (?:is|are) unavailable|users cannot [\w ,/-]+ because the (?:app|application|server) "
    r"(?:exposes|offers|has) only [\w /-]+ (?:route|endpoint|page))\.?", re.I)


def implementation_only(gate):
    # Unavailability alone could be a runtime bug. Require a separate, concrete missing artifact.
    concrete = False
    for item in gate.get("blocking") or []:
        claim = parse_findings([item.get("claim")])[0][1]
        if missing_artifact(claim):
            concrete = True
        elif _DESIGN.search(claim) or not _UNAVAILABLE.fullmatch(claim):
            return False
    return concrete


def can_handoff(steps, index):
    """Only before the first builder, with an independent check still to come."""
    builder = next((i for i, step in enumerate(steps) if step["role"] in BUILDER_ROLES), None)
    return (builder is not None and index < builder
            and any(step["role"] in VERIFYING_GATES for step in steps[builder + 1:]))


def build_checklist(history, steps):
    """Keep each design step's latest outstanding points, including older runs already past design."""
    latest = {g["step_index"]: g for g in history}
    return {g["source_execution_id"]: [item["claim"] for item in g["detail"]["blocking"]]
            for index, g in latest.items() if can_handoff(steps, index) and g["detail"].get("blocking")
            and (g["verdict"] == "NEEDS_REVISION" or
                 (g["role"] == "AR" and implementation_only(g["detail"])))}


def checked_design_points(history):
    """Only an actual passing review that received these specific findings can settle them."""
    latest = {g.get("step_index"): g for g in history if g["role"] in VERIFYING_GATES}
    return {source for gate in latest.values() if gate["verdict"] == "PASS"
            for source in gate.get("detail", {}).get("checked_design", [])}


_PRIOR = re.compile(r"^(\s*(?:\[\w+\]\s*)?\[prior\]\s*)(?:\[#(\d{1,4})\]\s*)?", re.I)


def link_recheck(report, previous):
    """A reviewer can reword a finding. Only link an explicit, unambiguous prior reference."""
    findings, origins = [], {}
    for text in report.get("findings") or []:
        match = _PRIOR.match(text)
        if match:
            number = int(match[2]) if match[2] else (1 if len(previous) == 1 else 0)
            if 1 <= number <= len(previous):
                prior = previous[number - 1]
                rest = text[match.end():]
                text = match[1] + rest
                claim = parse_findings(["[major] " + rest])[0][1]
                origins[claim] = prior.get("original_claim") or prior["claim"]
        findings.append(text)
    return {**report, "findings": findings}, origins
