"""Workflow definitions and review-gate rules.

A workflow is an ordered list of steps; each step runs one role. A *producer* step (SA, SD,
RD, SD/RD) makes something; a *gate* step (CR, SR, AR, SEC, QA) judges it. When a gate sends
work back, the nearest earlier producer redoes it and every later step runs again, so a
reviewer never judges a stale artifact.

A project may set a review limit. Without one, repeated identical feedback
or a fundamental flaw goes to the PM.

Only pure rules live here. Dispatching and persistence are in ``core/flow_engine.py``.
"""

import re

from ..infra.errors import BridgeError
from ..infra.security import redact
from .platform_checks import foreign_check
from .roles import AGENT_ROLES, GENERAL_PRODUCERS, GENERAL_ROLES

PRODUCER_ROLES = frozenset({"SA", "SD", "RD", "SD/RD", "SW", *GENERAL_PRODUCERS})
# Producers that change the working tree and therefore get host tests afterwards.
BUILDER_ROLES = frozenset({"RD", "SD/RD"})
GATE_ROLES = frozenset(AGENT_ROLES) - PRODUCER_ROLES


def goal_blocker(flow):
    """Why this workflow cannot run a Goal phase, or None when it can.

    A phase is accepted only on a host-run test of files a developer step changed, and a failed
    step is repaired by sending the work back to that developer step. A team with no RD or SD/RD
    step (for example the everyday teams, whose roles only write reports) has neither, so a phase on
    it could never be verified. It still runs ordinary tasks. A custom role counts by the built-in
    role it works like, which is what `step["role"]` holds."""
    if any(step["role"] in BUILDER_ROLES for step in flow["steps"]):
        return None
    return (
        f"The {flow['name']} workflow has no developer step (RD or SD/RD), so goal phases cannot "
        "run on it: a phase is accepted on host-run tests of what a developer changed, and a "
        "failed step is repaired by sending it back to that developer"
    )


# Gates that judge the finished implementation, so failing host tests always fail them.
VERIFYING_GATES = frozenset({"REVIEW", "QA"})
# Told to the next steps when a person skipped a failing test, so a reviewer does not send the work back for it.
SKIPPED_TEST_NOTE = ("The person looked at this host test failure, decided it is a problem of this computer and not of "
                     "the code, and skipped it. Do not block on it; judge the code, and name what stays untested in "
                     "risks with [env].")

STRICTNESS_LEVELS = ("normal", "strict", "extreme")
GATE_ESCALATIONS = {"ask_user", "auto_pm"}
DEFAULT_REVIEW_GATE = {"ar_strictness": "normal", "max_rounds": 0, "escalation": "ask_user"}
DEFAULT_WORKFLOW = "classic"
# What a project added through the CLI or the console starts with. A project that never
# chose keeps Classic, so existing projects behave exactly as before.
NEW_PROJECT_WORKFLOW = "standard"
MAX_FLOW_STEPS = 12

# Severity an AR finding carries, and the lowest one each strictness level lets block.
SEVERITY_RANK = {"blocker": 4, "major": 3, "minor": 2, "assumption": 1}
BLOCKING_RANK = {"normal": 3, "strict": 2, "extreme": 1}

BUILTIN_FLOWS = {
    "classic": {
        "name": "Classic",
        "summary": "SA analyses, SD/RD builds, CR reviews. The original workflow.",
        # The Classic workflow runs on the original state machine, not the step engine.
        "legacy": True,
        "steps": [{"role": "SA"}, {"role": "SD/RD"}, {"role": "REVIEW"}],
    },
    "standard": {
        "name": "Standard",
        "summary": "SA analyses, SD designs, RD builds, CR reviews. Design and development are separate steps.",
        "legacy": False,
        "steps": [{"role": "SA"}, {"role": "SD"}, {"role": "RD"}, {"role": "REVIEW"}],
    },
    "full": {
        "name": "Full",
        "summary": "SA, SD, adversarial and spec review, security review, then RD, CR, SEC and QA.",
        "legacy": False,
        "steps": [
            {"role": "SA"},
            {"role": "SD"},
            {"role": "AR"},
            {"role": "SR"},
            {"role": "SEC"},
            {"role": "RD"},
            {"role": "REVIEW"},
            {"role": "SEC"},
            {"role": "QA"},
        ],
    },
    "spec": {
        "name": "Specification team",
        "summary": "Analyst, designer, a developer who writes the document files, a specification "
                   "reviewer, then a final review. For writing a specification or design document "
                   "that lives in your repository.",
        "legacy": False,
        # The result is a document, not code: no code test judges it. Reviewers do, and a person
        # confirms each stage. See is_document_flow.
        "document": True,
        "steps": [{"role": "SA"}, {"role": "SD"}, {"role": "RD"}, {"role": "SR"}, {"role": "REVIEW"}],
    },
    "life": {
        "name": "Life planning team",
        "summary": "Trips, shopping comparisons, everyday decisions: assistant, researcher, analyst, planner, fact checker.",
        "legacy": False,
        "audience": "general",
        "steps": [{"role": role} for role in ("PA", "RS", "AN", "PL", "VC")],
    },
    "business": {
        "name": "Business planning team",
        "summary": "Proposals, market research, business analysis: assistant, researcher, analyst, consultant, writer, reviewer.",
        "legacy": False,
        "audience": "general",
        "steps": [{"role": role} for role in ("PA", "RS", "AN", "CS", "WR", "RV")],
    },
    "content": {
        "name": "Content creation team",
        "summary": "Articles, posts, reports, stories: assistant, researcher, writer, editor, fact checker.",
        "legacy": False,
        "audience": "general",
        "steps": [{"role": role} for role in ("PA", "RS", "WR", "ED", "VC")],
    },
    "decision": {
        "name": "Decision team",
        "summary": "Big choices and risk checks: assistant, researcher, analyst, consultant, strict reviewer.",
        "legacy": False,
        "audience": "general",
        "steps": [{"role": role} for role in ("PA", "RS", "AN", "CS", "AR")],
    },
}


SELECTION_MODES = ("fixed", "pm", "auto")
DEFAULT_SELECTION = "fixed"
MAX_CUSTOM_WORKFLOWS = 20
WORKFLOW_NAME_MAX = 40


def validated_workflow(value, custom=None):
    """A workflow id: a built-in one or one of the project's own (`custom`)."""
    known = {**BUILTIN_FLOWS, **(custom or {})}
    if not isinstance(value, str) or value not in known:
        raise BridgeError(f"workflow must be one of {sorted(known)}")
    return value


def validated_selection(value):
    if value not in SELECTION_MODES:
        raise BridgeError(f"workflow_selection must be one of {list(SELECTION_MODES)}")
    return value


def validated_workflow_name(name):
    if not isinstance(name, str):
        raise BridgeError("Workflow name must be text")
    cleaned = " ".join(name.split())
    if not cleaned or len(cleaned) > WORKFLOW_NAME_MAX:
        raise BridgeError(f"Workflow name must be 1 to {WORKFLOW_NAME_MAX} characters")
    if any(not char.isprintable() for char in cleaned):
        raise BridgeError("Workflow name contains unsupported characters")
    return cleaned


def validated_steps(steps, custom_roles=None):
    """A workflow's steps as [{"role": ...}], or [{"role": ..., "role_ref": ...}] for a step
    that runs one of the project's own roles.

    `custom_roles` maps the ids of the project's *active* custom roles to their base role. A
    step may name a custom role only when the caller supplies that map, so the paths that must
    not create custom steps (a settings.json edited in the repository) simply don't pass one.
    The first step must make something (a gate needs an earlier producer to send work back to)
    and later steps may be anything. Whether a step is a producer or a gate is decided by its
    base role."""
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_FLOW_STEPS:
        raise BridgeError(f"A workflow needs 1 to {MAX_FLOW_STEPS} steps")
    validated = []
    for step in steps:
        role_ref = step.get("role_ref") if isinstance(step, dict) else None
        role = step.get("role") if isinstance(step, dict) else step
        if role_ref is not None:
            if custom_roles is None:
                raise BridgeError("Custom roles cannot be used in a workflow defined here")
            if not isinstance(role_ref, str) or role_ref not in custom_roles:
                raise BridgeError(f"Unknown or inactive custom role in workflow: {role_ref!r}")
            if role not in (None, custom_roles[role_ref]):
                raise BridgeError(f"{role_ref} is based on {custom_roles[role_ref]}, not {role}")
            role = custom_roles[role_ref]
        if not isinstance(role, str) or role not in AGENT_ROLES:
            raise BridgeError(f"Unknown role in workflow: {role!r}")
        validated.append(
            {"role": role, "role_ref": role_ref} if role_ref is not None else {"role": role}
        )
    if validated[0]["role"] not in PRODUCER_ROLES:
        raise BridgeError(
            "A workflow must start with SA, SD, RD or SD/RD: a reviewer needs something to review"
        )
    return validated


def validated_custom_workflows(value, custom_roles=None):
    """{id: {"name": str, "steps": [{"role": ...}]}}: the project's own workflows.

    Workflows already saved may name custom roles; `custom_roles` (ids to base roles, including
    roles that are now disabled) lets them be read back. Workflows arriving from a file in the
    repository pass none, so they cannot."""
    if not isinstance(value, dict) or len(value) > MAX_CUSTOM_WORKFLOWS:
        raise BridgeError(f"workflows must be an object of at most {MAX_CUSTOM_WORKFLOWS} entries")
    flows = {}
    for flow_id, flow in value.items():
        if (
            not isinstance(flow_id, str)
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", flow_id)
            or flow_id in BUILTIN_FLOWS
            or not isinstance(flow, dict)
        ):
            raise BridgeError("workflows contains an invalid entry")
        flows[flow_id] = {
            "name": validated_workflow_name(flow.get("name")),
            "steps": validated_steps(flow.get("steps"), custom_roles),
        }
    return flows


def next_custom_id(existing):
    number = 2
    while f"flow-{number}" in existing:
        number += 1
    return f"flow-{number}"


def next_custom_name(existing, language):
    """"工作流 2", "工作流 3", ...: the default workflow is number 1, so the first one a
    person saves is 2. Numbers already taken, even by a renamed workflow, are skipped."""
    prefix = "Workflow" if language == "en" else "工作流"
    taken = {flow["name"] for flow in existing.values()}
    number = 2
    while f"{prefix} {number}" in taken:
        number += 1
    return f"{prefix} {number}"


def flow_definition(flow_id, custom=None):
    """A copy of a workflow with `id` filled in."""
    flow_id = validated_workflow(flow_id, custom)
    if flow_id in BUILTIN_FLOWS:
        flow = {"audience": "software", **BUILTIN_FLOWS[flow_id], "builtin": True}
    else:
        flow = {
            "name": custom[flow_id]["name"], "summary": "", "legacy": False, "builtin": False,
            "audience": "custom",
            "steps": custom[flow_id]["steps"],
        }
    return {"id": flow_id, **flow, "steps": [dict(step) for step in flow["steps"]]}


DOCUMENT_FLOW_IDS = frozenset(flow_id for flow_id, flow in BUILTIN_FLOWS.items() if flow.get("document"))


def is_document_flow(flow):
    """A team whose result is a document. The project's code test command does not apply to it: that
    command checks code, and no code is being written. What judges the work instead is its reviewers
    and the person who confirms each stage. A goal stage that itself lists a host test is the exception,
    whatever team does it: see skips_code_test."""
    return bool(flow and (flow.get("document") or flow.get("id") in DOCUMENT_FLOW_IDS))


def skips_code_test(phase):
    """Only approved host-test criteria request automatic execution."""
    return not any(
        item["verify"]["kind"] == "host_test" for item in phase["acceptance"])


# What a task's text asks for, used by the "auto" selection mode.
_SECURITY = re.compile(
    r"auth(?!or(?:s|ing|ed)?\b)|login|log in|password|token|secret|permission|encrypt|payment|oauth|session|csrf|xss|"
    r"security|登入|登錄|密碼|權限|加密|付款|資安|安全|驗證",
    re.IGNORECASE,
)
_BIG = re.compile(
    r"refactor|migrat|architect|redesign|rewrite|schema|database|new module|from scratch|"
    r"重構|遷移|架構|重新設計|重寫|資料庫|從零",
    re.IGNORECASE,
)
# Require the edit itself to be small. Mentioning a README as a source is not a docs edit.
_SMALL = re.compile(
    r"(?:please\s+)?(?:"
    r"(?:fix|correct|edit|update|change|improve|add|write|clarify)\s+(?:(?:a|the|an|this|minor|small)\s+)*"
    r"(?:typos?|comments?|wording|copy|readme(?:\.md)?|docs?|documentation)\b(?:\s+(?:in|of|for|to|on|about)\s+.+)?"
    r"|rename\s+.+|(?:typos?|wording|copy|docs?|readme)\s+(?:fix|change|update))"
    r"|(?:請|麻煩|幫我|把|將|只|一下)*(?:"
    r"(?:更新|修改|修正|更正|補上|補充|新增|編輯|調整|改善|整理|改寫|撰寫|寫)(?:一下)?"
    r"(?:.{0,28}的)?(?:文件|(?:安裝|使用|操作)?說明文件|文案|註解|格式|錯字|readme(?:\.md)?)"
    r"|(?:修正|修改|更正|調整)?[^。，,]{0,28}(?:錯字|註解|文案)(?:改掉|修正)?"
    r"|(?:重新命名|改名).+|.{1,24}(?:改名|重新命名)為.{1,24})",
    re.IGNORECASE,
)
_WIDER_CHANGE = re.compile(
    r"\b(?:delete|drop|purge|remove|truncate|overwrite|deploy|release|export|import|install|"
    r"implement|build|create|enable|disable|feature|endpoint|api|modules?|across|bulk|batch|crash|bug)\b|"
    r"\badd\b(?!\s+(?:a\s+)?(?:comments?|docs?|documentation)\b)|"
    r"刪除|清空|移除|覆寫|部署|上線|發布|匯[入出]|批次|跨模組|多個模組|功能|實作|開發|串接|"
    r"新增(?!註解|文件)|建立|支援|同時|順便|另外|根據|依照|依文件|完成|處理|修好|(?:以及|並且|並|然後)|\b(?:and|then|also|plus)\b|[+;&；，,\n]",
    re.IGNORECASE,
)
_LOGIN_COPY = re.compile(
    r"(?:請|幫我|把|將|修正|修改|更正)*登入按鈕(?:上)?的?(?:錯字|文案)(?:改掉|修正)?[。！!]?|"
    r"(?:fix|correct) (?:a |the )?typo (?:in|on) (?:the )?login button(?: (?:text|label))?\.?",
    re.IGNORECASE,
)


def small_change(text):
    """Only single, low-risk edits qualify. A UI typo never waives workflow security checks."""
    text = text.strip()
    if len(text) >= 160 or _WIDER_CHANGE.search(text) or _BIG.search(text) or not _SMALL.fullmatch(text.rstrip("。.!！")):
        return False
    return not _SECURITY.search(text) or bool(_LOGIN_COPY.fullmatch(text))


# Asking for a written specification (not for code that follows one).
_SPEC = re.compile(
    r"規格書|規格文件|需求規格|系統規格|開發規格|設計文件|"
    r"spec(ification)? (document|doc)\b|(write|draft|produce) (a |the )?(system |software )?spec(ification)?\b|"
    r"\bsrs\b|\bprd\b|requirements? (document|doc)\b",
    re.IGNORECASE,
)

# Building from a specification that already exists, as opposed to writing one.
_IMPLEMENT = re.compile(
    r"實作|實現|實做|開發出|依(?:照|據)|根據|按照|照著|implement|build (?:it|this|the|what)|according to|based on|"
    r"from (?:the|this) spec",
    re.IGNORECASE,
)
_WRITE_SPEC = re.compile(
    r"(?:寫|撰寫|產出|產生|製作|編寫|草擬|整理|write|draft|produce|create)\s*(?:一份|份|個|a |the )?\s*.{0,12}?(?:規格|spec)",
    re.IGNORECASE,
)

_CODE = re.compile(
    r"\bcode\b|\bbug\b|\bapi\b|function|repo|refactor|database|test(s|ing)?\b|deploy|程式|函式|程式碼|資料庫|部署|測試",
    re.IGNORECASE,
)
_EVERYDAY = {
    "life": re.compile(
        r"trip|travel|itinerary|vacation|holiday|shopping|recipe|budget|move house|旅遊|旅行|行程|"
        r"自由行|購物|日常|預算|食譜|搬家",
        re.IGNORECASE,
    ),
    "business": re.compile(
        r"proposal|market research|business plan|competitor|pitch|企劃|提案|市場|商業|競品|簡報",
        re.IGNORECASE,
    ),
    "content": re.compile(
        r"article|blog|caption|story|essay|newsletter|social post|文章|貼文|文案|故事|社群|部落格",
        re.IGNORECASE,
    ),
    "decision": re.compile(
        r"should i|which (one|option)|decide|decision|pros and cons|該不該|要不要|選哪|決定|取捨|比較",
        re.IGNORECASE,
    ),
}


def change_matches(text):
    """Strip narrow display-only phrases, leaving any second, sensitive operation intact."""
    words = re.sub(r"token\s*(?:用量|消耗|統計|usage|count)|(?:用量|消耗)\s*token|"
                   r"資料庫(?:的)?(?:大小|容量)|database size|驗證(?:圖片|檔案)(?:大小|尺寸)|驗證\s*(?:排版|畫面|結果|功能|wheel\b|雜湊|容量|文件數|及發行|套件|安裝|項)|未驗證(?=[。，、 ]|$)|"
                   r"登入按鈕(?:上)?的?(?:文字|文案|錯字)|login button (?:text|copy|label)|"
                   r"重新設計(?:首頁|網頁|介面|版面|排版)|redesign (?:the )?(?:layout|homepage|ui)\b",
                   "", text, flags=re.I)
    return _SECURITY.search(words), _BIG.search(words)


def change_signals(text):
    sensitive, design = change_matches(text)
    return bool(sensitive), bool(design)


def choose_workflow(requirement, catalog, default_id):
    """Pick a workflow for a task from its text. Returns (workflow id, reason).

    A security-flavoured task needs a workflow with SEC; a large one needs design plus AR;
    a small one gets the shortest workflow; anything else keeps the project's own choice.
    Among workflows that qualify the shortest wins, so a task never pays for review it
    does not need."""
    text = requirement or ""
    builds_from_spec = _IMPLEMENT.search(text) and not _WRITE_SPEC.search(text)
    if "spec" in catalog and _SPEC.search(text) and not builds_from_spec:
        return "spec", "The request is to write a specification document"
    if not _CODE.search(text):
        for flow_id, pattern in _EVERYDAY.items():
            if flow_id in catalog and pattern.search(text):
                return flow_id, "The request is everyday work, not software"
    needs = set()
    security, design = change_signals(text)
    if security:
        needs.add("SEC")
    if design:
        needs |= {"SD", "AR"}
    ids = list(catalog)

    def roles(flow_id):
        return {step["role"] for step in catalog[flow_id]["steps"]}

    if needs:
        covering = [i for i in ids if needs <= roles(i)]
        if covering:
            pick = min(covering, key=lambda i: len(catalog[i]["steps"]))
            return pick, f"The task mentions {'/'.join(sorted(needs))}-level work"
        best = max(ids, key=lambda i: (len(needs & roles(i)), -len(catalog[i]["steps"])))
        return best, "No workflow covers everything the task needs; used the closest one"
    if small_change(text):
        pick = min((i for i in ids if roles(i) & BUILDER_ROLES), key=lambda i: len(catalog[i]["steps"]), default=default_id)
        return pick, "A small change needs only the shortest workflow"
    return default_id, "No special requirement detected; used the project's workflow"


def validated_review_gate(value):
    """{"ar_strictness": str, "max_rounds": int, "escalation": str}."""
    if not isinstance(value, dict):
        raise BridgeError("review_gate must be an object")
    merged = {**DEFAULT_REVIEW_GATE, **value}
    if merged["ar_strictness"] not in STRICTNESS_LEVELS:
        raise BridgeError(f"review_gate.ar_strictness must be one of {list(STRICTNESS_LEVELS)}")
    rounds = merged["max_rounds"]
    if not isinstance(rounds, int) or isinstance(rounds, bool):
        raise BridgeError("review_gate.max_rounds must be an integer")
    if rounds < 0:
        raise BridgeError("review_gate.max_rounds must be nonnegative")
    if merged["escalation"] not in GATE_ESCALATIONS:
        raise BridgeError(f"review_gate.escalation must be one of {sorted(GATE_ESCALATIONS)}")
    return {key: merged[key] for key in DEFAULT_REVIEW_GATE}


def bounce_index(steps, index):
    """The producer step a failing gate at `index` sends work back to (None when no producer
    precedes it, so there is nobody to ask for a fix)."""
    for earlier in range(index - 1, -1, -1):
        if steps[earlier]["role"] in PRODUCER_ROLES:
            return earlier
    return None


_FINDING = re.compile(r"^\s*\[(blocker|major|minor|assumption)\]\s*(.+)$", re.IGNORECASE | re.DOTALL)
_EVIDENCE = re.compile(r"evidence\s*[:：]\s*(\S.{6,})", re.IGNORECASE | re.DOTALL)


# A finding tagged [env] cannot be fixed or checked from here (another system, network, account or tool):
# it never holds the work, and the person is shown how urgent it is. Two more tags say that nothing is left for
# anybody to fix: [host] is what ccc-mcp itself does (installing packages, running the tests) and [note] is
# a remark or a limit of a check, with nothing to change. None of the three is a card to solve.
_ENV_TAG = re.compile(
    r"^(\s*(?:\[(?:blocker|major|minor|assumption)\]\s*)?)\[(env|environment|host|note|later)\]\s*", re.IGNORECASE)

# The same, said without the tag. A step often cannot run the tests or install the packages itself (its own
# policy or sandbox) and says so as a problem; ccc-mcp runs the tests and installs the packages itself, so it is not.
_HANDLED_BY_HOST = tuple(re.compile(pattern, re.IGNORECASE | re.DOTALL) for pattern in (
    r"\b(?:operator|role|sandbox)\b.{0,40}\bpolic(?:y|ies)\b.{0,60}\b(?:prohibit|forbid|not allow|disallow)",
    r"\bhost\s+(?:can|will|should|runs?)\s+(?:run|install|execute|verif|the)",
    r"\b(?:dependenc\w+|packages?|requirements?)\b.{0,80}\b(?:could not|cannot|can't|unable to|were not|was not|not been)\b.{0,20}\binstall",
    r"\b(?:tests?|test suite|suite)\b.{0,60}\b(?:were|was|have|has|is|are)?\s*not\s+(?:been\s+)?(?:executed|run)\b",
))
_JUST_A_NOTE = tuple(re.compile(pattern, re.IGNORECASE | re.DOTALL) for pattern in (
    r"\b(?:cannot|can't|can not)\s+(?:prove|guarantee)\b.{0,60}\b(?:random|secure|safe|strong)",
))


def finding_kind(text):
    """"env", "host" or "note" for a finding nobody has to fix, else None."""
    text = text or ""
    tag = _ENV_TAG.match(text)
    word = tag.group(2).lower() if tag else None
    if word in ("host", "note", "later"):
        return word
    if foreign_check(text):
        return "env"
    bare = _ENV_TAG.sub(r"\1", text)
    # even a finding tagged [env] is not one of this computer's when it says ccc-mcp does the thing itself
    if any(pattern.search(bare) for pattern in _HANDLED_BY_HOST):
        return "host"
    if any(pattern.search(bare) for pattern in _JUST_A_NOTE):
        return "note"
    return "env" if tag else None


def is_environment(text):
    return finding_kind(text) is not None


# "[accepted <code>]": the person said they accept that item. Only a code they really accepted counts.
_ACCEPTED_TAG = re.compile(
    r"^(\s*(?:\[(?:blocker|major|minor|assumption)\]\s*)?)\[accepted\s+([0-9a-f]{12})\]\s*", re.IGNORECASE)


def is_accepted(text, accepted):
    """Whether a finding is about something the person accepted ({code: claim}): it cites the code of one,
    or says it in the same words."""
    if not accepted:
        return False
    if tag := _ACCEPTED_TAG.match(text or ""):
        return tag.group(2).lower() in accepted
    return redact(parse_findings([text])[0][1]).strip()[:600] in accepted.values()


def environment_items(findings):
    return [
        {"severity": severity or "major", "claim": claim, "evidence": evidence, "kind": finding_kind(text)}
        for text, (severity, claim, evidence) in (
            (t, parse_findings([t])[0]) for t in findings or [] if is_environment(t))
    ]


def parse_findings(findings):
    """Split AR findings into (severity, claim, evidence-or-None) triples; anything not
    written as `[severity] claim | evidence: ...` is returned with severity None."""
    parsed = []
    for text in findings or []:
        text = _ENV_TAG.sub(r"\1", text or "")
        match = _FINDING.match(text or "")
        if not match:
            parsed.append((None, (text or "").strip(), None))
            continue
        severity, rest = match.group(1).lower(), match.group(2)
        found = _EVIDENCE.search(rest)
        claim = rest[: found.start()].rstrip(" |-—–").strip() if found else rest.strip()
        parsed.append((severity, claim, found.group(1).strip() if found else None))
    return parsed


# A review that checks a fix is a closed one: the points it sent back, and what the fix itself broke. A reviewer
# that finds something new each time would never let a stage end, so anything else is kept to be read later.
REVIEW_EVERYTHING = (
    "This is the only full review of this work. List every problem that should block it, all in this report: "
    "later reviews only check the points you raise now.")
REVIEW_AGAIN = (
    "This is a re-check of a fix, not a new review. Decide only whether each point below is fixed, and whether the "
    "fix itself broke something. Start a finding that should still block with `[prior]` (a point below that is not "
    "fixed) or `[regression]` (broken by this fix), after its severity. Anything else you notice starts with "
    "`[later]` and does not block.\nThe points to check:\n")
_PRIOR_TAG = re.compile(r"^(\s*(?:\[(?:blocker|major|minor|assumption)\]\s*)?)\[(?:prior|regression)\]\s*", re.IGNORECASE)


def _same_claim(text):
    return " ".join(parse_findings([_PRIOR_TAG.sub(r"\1", text or "")])[0][1].casefold().split())


def only_what_is_rechecked(report, earlier):
    """The report of a re-check with anything it newly found marked `[later]`, so it holds nothing up."""
    known = {_same_claim(claim) for claim in earlier}
    findings = []
    for text in report.get("findings") or []:
        if _PRIOR_TAG.match(text):
            findings.append(_PRIOR_TAG.sub(r"\1", text))
        elif _same_claim(text) in known or is_environment(text):
            findings.append(text)
        else:
            findings.append("[later] " + text)
    return {**report, "findings": findings}


def judge_adversarial(report, strictness, accepted=None):
    """AR's verdict, decided here and not by the model: only findings that name their
    evidence and reach the strictness level's severity can block, so a hostile reviewer
    cannot hold the workflow up with unsupported claims. A [blocker] means the approach
    itself is unsound, which goes to the PM (REJECT) instead of back to the producer."""
    findings = report.get("findings") or []
    settled = [text for text in findings if is_accepted(text, accepted)]
    parsed = parse_findings([text for text in findings if not is_environment(text) and text not in settled])
    threshold = BLOCKING_RANK[strictness]
    supported = [(s, c, e) for s, c, e in parsed if s and e]
    blocking = [item for item in supported if SEVERITY_RANK[item[0]] >= threshold]
    discarded = len(parsed) - len(supported)
    if not blocking:
        verdict = "PASS"
    elif any(severity == "blocker" for severity, _, _ in blocking):
        verdict = "REJECT"
    else:
        verdict = "NEEDS_REVISION"
    return {
        "verdict": verdict,
        "blocking": [
            {"severity": s, "claim": c, "evidence": e} for s, c, e in blocking
        ],
        "environment": environment_items(findings),
        "accepted": settled,
        "discarded_unsupported": discarded,
        "reported_revision": bool(report.get("needs_revision")),
    }


def _missing_medium(text, medium, pages):
    """A concrete omission of an explicitly requested medium on a rendered page."""
    if not medium or medium.casefold() not in text.casefold():
        return False
    severity, claim, evidence = parse_findings([re.sub(r"證據[：:]|证据[：:]", "evidence:", text)])[0]
    if severity not in {"major", "blocker"} or not evidence:
        return False
    missing = (r"未見|看不出|未達|缺少|欠缺|沒有|缺乏|不符合|未呈現|未表现|未见|未达|没有|"
               r"\b(?:missing|absent|lacks?|omitted|not visible|no sign of)\b")
    if not any(medium.casefold() in phrase.casefold() and re.search(missing, phrase, re.I)
               for phrase in re.split(r"[。；;，,.!?！？\n]", claim)):
        return False
    numerals = "一 二 三 四 五 六 七 八 九 十 十一 十二".split()
    for page, numeral in enumerate(numerals[:pages], 1):
        if re.search(rf"第\s*(?:{page}|{numeral})\s*[頁页張张]|\b(?:slide|page)\s*#?{page}\b", text, re.I):
            return True
    return False


_EXCEPTION = r"[A-Z][A-Za-z0-9_]*(?:Error|Exception)"


def _exception_conflicts(report, requirement, accepted):
    """Only an evidenced, affirmative mismatch against one explicit error contract."""
    expected = set(re.findall(rf"(?<![A-Za-z0-9_])({_EXCEPTION})(?![A-Za-z0-9_])", requirement))
    if len(expected) != 1:
        return
    name = expected.pop()
    raises = r"(?:拋出?|抛出?|丟出|引發|raises?|throws?)"
    if not re.search(rf"{raises}\s*[\x60'\"]?{name}", requirement) or re.search(
            rf"(?:不要|不得|不能|不可|不應|不會|避免|avoid|never|not)\s*{raises}", requirement, re.I):
        return
    for text in [*(report.get("findings") or []), *(report.get("risks") or [])]:
        severity, claim, evidence = parse_findings([text])[0]
        statement = re.split(r"[。！？!?]|(?<=\.)\s", claim, maxsplit=1)[0]
        if (severity not in ("minor", "major", "blocker") or not evidence
                or is_environment(text) or is_accepted(text, accepted)
                or re.search(r"可能|也許|未確認|不會(?:拋|抛|丟|引發)|已修|曾經|\b(?:may|might|could|would|previously|never|not raise)\b",
                             statement, re.I)):
            continue
        locations = re.findall(r"([\w.-]+\.[a-zA-Z0-9]+):[1-9]\d*", evidence)
        mismatch = re.search(
            rf"{raises}\s*[\x60'\"]?({_EXCEPTION})[\x60'\"]?[，,]?\s*"
            rf"(?:而非|不是|而不是|instead of|rather than|not)\s*[\x60'\"]?{name}(?![a-zA-Z0-9_])", statement)
        if mismatch and mismatch[1] != name and any(
                re.search(rf"(?<![a-zA-Z0-9_.-]){re.escape(path)}(?![a-zA-Z0-9_.-])", requirement) for path in locations):
            yield text


def judge_gate(role, report, strictness, accepted=None, *, medium="", pages=0, requirement=""):
    """Keep the original verdict unless a first draft contradicts its own major evidence."""
    if role == "AR":
        return judge_adversarial(report, strictness, accepted)
    findings = report.get("findings") or []
    settled = [text for text in findings if is_accepted(text, accepted)]
    fixable = [text for text in findings if not is_environment(text) and text not in settled]
    revise = bool(report.get("needs_revision")) and not (findings and not fixable)
    if role == "REVIEW" and not revise and medium and pages:
        # Route only the supported discrepancy. Do not promote adjacent suggestions.
        fixable = [text for text in fixable if _missing_medium(text, medium, pages)]
        revise = bool(fixable)
    if role == "REVIEW" and not revise and requirement and not pages:
        conflicts = dict.fromkeys(_exception_conflicts(report, requirement, accepted))
        if conflicts:
            fixable = [re.sub(r"^\s*\[minor\]", "[major]", item, flags=re.I) for item in conflicts]
            revise = True
    return {
        "verdict": "NEEDS_REVISION" if revise else "PASS",
        "blocking": [
            {"severity": parse_findings([text])[0][0] or "major", "claim": text, "evidence": None}
            for text in fixable
        ]
        if revise
        else [],
        "environment": environment_items(findings),
        "accepted": settled,
        "discarded_unsupported": 0,
        "reported_revision": bool(report.get("needs_revision")),
    }


_FORMAT = (
    "Write every finding as `[blocker|major|minor|assumption] <claim> | evidence: <file:line, "
    "quoted text or observed fact>`. A finding without evidence is discarded. "
    "Set needs_revision=true only when at least one finding should block."
)

_AR_BRIEF = {
    "normal": (
        "Report only flaws that would plausibly cause wrong behaviour, data loss or a security "
        "problem. Do not raise style or preference points."
    ),
    "strict": (
        "Also report minor correctness and maintainability problems, ambiguous requirements and "
        "missing edge cases, each with evidence."
    ),
    "extreme": (
        "Challenge every assumption the work relies on and look for any way it can fail. "
        "Label an unverified assumption `[assumption]` and state what evidence would settle it."
    ),
}

ROLE_BRIEFS = {
    "SA": "Analyse the requirement and propose an implementation plan.",
    "SD": (
        "Produce the system design: architecture, APIs and data model, with the decisions and "
        "trade-offs behind them. Design only: do not change source files."
    ),
    "RD": "Implement the approved plan and the design. Keep changes within the planned scope.",
    "SD/RD": "Design and implement the approved plan.",
    "REVIEW": "Review the code changes for correctness, architecture soundness and code quality.",
    "SR": (
        "Review the specification and design for contradictions, omissions and whether it can "
        "actually be implemented."
    ),
    "AR": "You are the adversarial reviewer: your job is to find what the others missed.",
    "SEC": "Review for security: vulnerabilities, permission and trust boundaries, secrets and unsafe input handling.",
    "PA": (
        "You are the personal assistant. Work out what the person actually wants: restate the "
        "request in your own words, list what is known (dates, budget, people, preferences, limits) "
        "and what is missing, and make sensible assumptions for the gaps, naming each assumption. "
        "Say which questions the next steps need to answer. Put the brief in the `document` field."
    ),
    "RS": (
        "You are the researcher. Find the information the request needs. For every fact give where "
        "it came from (a link, a document or a source name) and when, and say plainly what you "
        "could not find or are unsure of. Do not invent sources or figures. Put your notes in the "
        "`document` field, organised by question."
    ),
    "AN": (
        "You are the analyst. Compare the options using the research: set out each option's "
        "advantages, disadvantages, costs and risks side by side, show any calculation, and state "
        "which option you would pick and why. Put the analysis in the `document` field."
    ),
    "PL": (
        "You are the planner. Turn what has been found into a concrete plan: ordered steps, who or "
        "what each needs, timing, cost, and a fallback for the parts most likely to go wrong. Check "
        "that the plan fits the stated limits (budget, time, people). Put the plan in the "
        "`document` field."
    ),
    "CS": (
        "You are the consultant. Give your expert judgement: is this workable, what are the real "
        "risks, what would you change, and what would you do first. Be direct and give reasons. "
        "Put your advice in the `document` field."
    ),
    "WR": (
        "You are the writer. Write the finished piece the request asks for (an article, proposal, "
        "report, post or story) from the research and analysis so far, in a clear structure and a "
        "tone that fits the reader. Use only facts that were established; mark anything uncertain. "
        "Put the complete text in the `document` field."
    ),
    "ED": (
        "You are the editor. Improve the draft: fix wording and grammar, tighten the structure, cut "
        "repetition and make it easy to read, without changing what it claims. Put the full "
        "edited text in the `document` field and list what you changed in `findings`."
    ),
    "VC": (
        "You are the fact checker. Check every claim, figure, date, name and source in the work "
        "against evidence. A claim you cannot support is a problem: report it, with the source you "
        "checked. Confirm what holds up."
    ),
    "RV": (
        "You are the reviewer. Check the result against what was asked: is anything missing, wrong, "
        "unclear or inconsistent, and does it actually answer the request?"
    ),
    "SW": (
        "Write the specification for this work from everything decided so far: the requirement, "
        "the analysis, the design, and what the reviewers raised and how it was resolved. Put the "
        "complete Markdown document in the `document` field; `summary` is one paragraph about it. "
        "Write for an AI that will implement from this text alone and cannot ask questions: "
        "(1) Purpose and scope, plus explicit non-goals. (2) Glossary of every term used. "
        "(3) Decisions, each with its reason and the alternatives that were rejected. "
        "(4) Requirements as short numbered statements (REQ-001, REQ-002, ...), each one testable, "
        "using MUST / SHOULD / MAY. (5) Interfaces and data shapes written out exactly (names, "
        "types, errors). (6) Acceptance criteria as Given / When / Then, each pointing at the "
        "requirement it checks. (7) Open questions, and anything the conclusions contradict, listed "
        "rather than guessed. No filler, no marketing language, no vague words such as 'appropriate'. "
        "Record only what was concluded; if the discussion never settled a point, put it under open "
        "questions."
    ),
    "QA": (
        "Check the result against the acceptance criteria, using the host test evidence and the "
        "code. State which criteria are met and which are not."
    ),
}


def step_instruction_parts(
    role, requirement, *, strictness="normal", max_rounds=None, feedback=None, brief=None, document=False,
    review_scope=None,
):
    """The pieces a flow step's instruction is made of, as (name, text) pairs in order.

    `brief` replaces the built-in role brief; a custom role passes its own so that everything
    else (strictness, gate format, round limit, feedback, language rule, requirement) is the
    same code for every role."""
    if document and role == "REVIEW" and brief is None:
        brief = (
            "Review the delivered document as its intended reader. Before trusting the handoff, try to "
            "extract the answer, action or distinction from the artifact itself. Verify that what is "
            "actually shown supports it. Prioritize consequential errors and concrete omissions."
        )
    parts = [("role_brief", ROLE_BRIEFS[role] if brief is None else brief)]
    if role == "AR":
        parts.append(("ar_strictness", _AR_BRIEF[strictness]))
    if role in GATE_ROLES:
        if role != "AR":
            parts.append(("gate_block_rule", "Block only on problems you can point to."))
        parts.append(("gate_report_format", _FORMAT))
        if max_rounds:
            parts.append(
                ("gate_round_limit", f"This gate can send work back at most {max_rounds} time(s).")
            )
    if document and role in GATE_ROLES:
        parts.append((
            "document_team",
            "This team writes a document, not code. Review the document itself against the requirement "
            "and its acceptance criteria. No code was written or run for this step, and the project's "
            "programming language, runtime and test command do not apply to it: never block because "
            "they are unset or missing. If the requirement names a language or toolchain, check that the "
            "document states it clearly.",
        ))
    if review_scope and role in GATE_ROLES:
        # only when given: what a built-in role is sent without it stays as it always was
        parts.append(("review_scope", review_scope))
    if feedback:
        parts.append(
            ("feedback", "The previous round was sent back. Address these points:\n" + feedback)
        )
    if role in GENERAL_ROLES:
        parts.append((
            "general_language",
            "Answer in the same language as the request, in plain words a non-specialist can follow.",
        ))
    if requirement:
        parts.append(("requirement", "Requirement:\n" + requirement))
    return parts


def step_instruction(role, requirement, *, strictness="normal", max_rounds=None, feedback=None, document=False,
                     review_scope=None):
    """The text a flow step sends its agent."""
    return "\n\n".join(
        text
        for _, text in step_instruction_parts(
            role, requirement, strictness=strictness, max_rounds=max_rounds, feedback=feedback,
            document=document, review_scope=review_scope,
        )
    )


def feedback_text(gate):
    """The blocking points of a gate result, ready to hand to the producer that redoes the work."""
    lines = []
    for item in gate.get("blocking") or []:
        evidence = f" (evidence: {item['evidence']})" if item.get("evidence") else ""
        lines.append(f"- [{item['severity']}] {item['claim']}{evidence}")
    if gate.get("reason"):
        lines.append("- " + gate["reason"])
    return "\n".join(lines) or "- The reviewer asked for a revision."
