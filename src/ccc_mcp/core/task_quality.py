"""One-off engineering handoffs. Examples are untrusted hypotheses, never approvals or commands."""

import json
import re
from decimal import Decimal, localcontext

from ..infra.security import canonical, redact
from .flows import BUILDER_ROLES, VERIFYING_GATES


def review_report(report):
    """Omit only the analyst's unapproved art suggestions from the reviewer's wire copy."""
    if not isinstance(report, str):
        return report
    header, sep, body = report.partition("\n{")
    if not sep:
        return report
    try:
        obj = json.loads("{" + body)
    except (ValueError, RecursionError):
        return report
    if not isinstance(obj, dict) or not isinstance(obj.get("summary"), str):
        return report
    summary = re.sub(
        r"(?im)^[ \t]*(?:(?:[-*•]|\d+[.)、])\s*)?(?:設計方向|Design direction)[ \t]*[一二三123ABC]?[ \t]*[:：][^\n]*\n?",
        "", obj["summary"])
    if summary == obj["summary"]:
        return report
    return header + "\n" + canonical({**obj, "summary": summary}) + "\n"


def supported(flow):
    return bool(flow and flow.get("builtin") and not flow.get("focused_file")
                and flow["id"] in ("standard", "classic", "full"))


_LIMIT = re.compile(
    r"(?:上限|最多|超過|超出|容量|門檻|\b(?:capacity|ceiling|threshold|limit|at most|up to|more than)\b)"
    r"(?:為|是|可|處理|容納|供應| of| is|:|：|\s){0,6}(\d{1,9}(?:\.\d{1,6})?)(?![\d.%％,])", re.I)


def chart_limit(request):
    """Only compare against one explicit, unambiguous absolute threshold."""
    candidates = set(_LIMIT.findall(request))
    return next(iter(candidates)) if len(candidates) == 1 else None


def before_after(request):
    """A comparison against the original state needs a baseline as well as alternatives."""
    return bool(re.search(
        r"(?:比較|比较|對照|对照|呈現|顯示|畫出|画出|列出)[^。，；\n]{0,24}前[後后]|"
        r"前[後后][^。，；\n]{0,16}(?:比較|差異|變化|对比|對比|变化|差异)|"
        r"\bbefore\s*(?:and|vs\.?|&|/)\s*after\b", request, re.I))


_SECTION = re.compile(r"(?:剖[面視视]|切面)[圖图]|\b(?:cutaway|cross[- ]section(?:al)?)s?\b", re.I)
_PLAN = re.compile(r"俯視|俯视|平面圖|平面图|鳥瞰|鸟瞰|\b(?:top|plan|overhead) view\b", re.I)
_CONSEQUENCE = re.compile(
    r"(?:若|如果|只要|一旦|低於|超過|高於|低于|高于|超过)[^。！？\n]{1,60}(?:將|将|會|会|必然|一定)|"
    r"\b(?:if|whenever|below|above)\b[^.!?\n]{1,100}\b(?:will|must|always)\b", re.I)


_SYMBOL_UNIT = re.compile(
    r"每(?:一)?(?:個|個小|个|顆|颗|條|条|根|枚|格|支|粒|塊|块)?[^，。；、\n]{0,6}(?:代表|表示|相當於|等於|=|＝)\s*(?:[一二三四五六七八九十]|\d)|"
    r"\b(?:each|every) (?:[a-z-]+ ){1,3}(?:represents|stands for|equals|=)\s*(?:one|\d)", re.I)


def slide_probes(shapes, request, quantitative):
    """Locate claims to challenge without copying slide text into the handoff."""
    section = _SECTION.search(request)
    if not (quantitative or section):
        return {}
    result = {}
    for index, shape in enumerate(shapes, 1):
        for number, para in enumerate(shape.iterfind(".//{*}p"), 1):
            text = "".join(t.text or "" for t in para.iterfind(".//{*}t"))[:1200]
            if section and _PLAN.search(text):
                result["check_viewpoint"] = True
            if quantitative and len(result.get("check_symbol_scale", [])) < 3 and _SYMBOL_UNIT.search(text):
                result.setdefault("check_symbol_scale", []).append([index, number])
            if quantitative and len(result.get("check_conditions", [])) < 4 and _CONSEQUENCE.search(text):
                # Keep separate claims in the same shape distinct. No slide prose in the prompt.
                bound = re.search(r"(?:低於|高於|低于|高于|超過|超过|below|above|less than|more than)\s*"
                                  r"(\d{1,8}(?:\.\d{1,4})?)(?![\d.,]\d|\d)", text, re.I)
                result.setdefault("check_conditions", []).append(
                    [index, number, bound[1] if bound else None])
    return result


def baseline_labels(chart):
    """Count candidate baseline labels on both axes, without exposing any file text."""
    labels = {
        (node.text or "").strip().lower()[:100]
        for part in ("cat", "tx")
        for node in chart.iterfind(f".//{{*}}ser/{{*}}{part}//{{*}}v")
        if node.text and node.text.strip()
    }
    return sum(bool(re.search(
        r"原本|原先|原有|現況|现状|目前|基準|基线|^(?:不|未)(?:變|改|調|增|實施|採用|導入)|前(?:$|[\s（(])|"
        r"\b(?:original|current|before|baseline|unchanged|no change|status quo|without)\b", label))
        for label in labels)


def _chart_values(chart, axis="val"):
    """Small contiguous numeric series only. Never resolve linked workbook references."""
    series = chart.findall(".//{*}ser")
    if not 1 <= len(series) <= 4:
        return []
    rows = []
    for item in series:
        data = item.find("./{*}" + axis + "/{*}numRef/{*}numCache")
        if data is None:
            data = item.find("./{*}" + axis + "/{*}numLit")
        if data is None:
            return []
        points = data.findall("./{*}pt")
        count = data.find("./{*}ptCount")
        if not 2 <= len(points) <= 12 or count is None or count.get("val") != str(len(points)):
            return []
        values = []
        for i, pt in enumerate(points):
            value = pt.findtext("./{*}v") or ""
            if pt.get("idx") != str(i) or not re.fullmatch(r"-?\d{1,16}(?:\.\d{1,12})?", value):
                return []
            values.append(Decimal(value))
        rows.append(values)
    return rows


def shared_points(chart):
    """Exact ties on a common increasing XY grid. Never extrapolate between data points."""
    from itertools import combinations

    groups = list(chart.iterfind(".//{*}scatterChart"))
    if len(groups) != 1:
        return []
    xs = _chart_values(chart, "xVal")
    ys = _chart_values(chart, "yVal")
    if not 2 <= len(xs) == len(ys) == len(groups[0].findall("./{*}ser")):
        return []
    grid = xs[0]
    if (any(row != grid for row in xs) or any(len(row) != len(grid) for row in ys)
            or any(a >= b for a, b in zip(grid, grid[1:]))):
        return []
    common = []
    for a, b in combinations(range(len(ys)), 2):
        if ys[a] == ys[b]:
            continue
        for x, y1, y2 in zip(grid, ys[a], ys[b]):
            if y1 == y2:
                common.append([a + 1, b + 1, format(x, "f"), format(y1, "f")])
    return common[:6]


def chart_positions(chart, limit):
    """One-based point positions only. Never pass arbitrary chart text or follow workbook links."""
    rows = []
    for values in _chart_values(chart):
        high = max(values)
        rows.append({"above": [i for i, v in enumerate(values, 1) if v > Decimal(limit)],
                     "peak": [i for i, v in enumerate(values, 1) if v == high]})
    return rows


def paired_differences(chart):
    """Signed gaps in plot order. Skip mixed axes, stacking, gaps and mismatched categories."""
    rows = _chart_values(chart)
    if len(rows) != 2 or len(rows[0]) != len(rows[1]):
        return []
    group = next((node for node in chart.iter() if node.tag.split("}")[-1] in ("barChart", "lineChart")
                  and len(node.findall("./{*}ser")) == 2), None)
    if group is None:
        return []
    grouping = group.find("./{*}grouping")
    if grouping is None or grouping.get("val") not in ("standard", "clustered"):
        return []
    categories = []
    for series in group.findall("./{*}ser"):
        points = series.findall("./{*}cat//{*}pt")
        if len(points) != len(rows[0]) or any(pt.get("idx") != str(i) for i, pt in enumerate(points)):
            return []
        labels = [(pt.findtext("./{*}v") or "").strip() for pt in points]
        if not all(labels) or len(set(labels)) != len(labels):
            return []
        categories.append(labels)
    if categories[0] != categories[1]:
        return []
    with localcontext() as ctx:
        ctx.prec = 30
        return [format(a - b, "f") for a, b in zip(*rows)]


_PERSISTENCE = re.compile(
    r"資料庫|交易|寫入|寫成|匯出|匯入|持久|儲存|存檔|同步|重送|覆寫|寫檔|"
    r"\b(?:db|sqlite\w*|database|transactions?|writes?|exports?|imports?|save|persist|sync)\b", re.I)
_NUMERIC = re.compile(
    r"四捨五入|小數|整數|精度|售價|小計|總計|金額|換算|"
    r"\b(?:rounding|decimal|integer|currency|precision|subtotal|conversion)\b", re.I)


_FIELD = r"`?[a-zA-Z_][a-zA-Z_0-9]{0,47}`?"
_FIELD_SEPARATOR = r"[ \t]*(?:、|,|，|及|和|與|与|\b(?i:and)\b)[ \t]*"
_FIELD_GROUP = re.compile(
    rf"(?<![a-zA-Z0-9_])({_FIELD}(?:{_FIELD_SEPARATOR}{_FIELD}){{1,11}})"
    r"[ \t]*[（(]([^()（）\n]{1,100})[）)]")
_FIELD_RULE = re.compile(
    r"字串|字符串|非空|整數|整数|布林|大小寫|必填|去除|空白|"
    r"\b(?:strings?|integers?|nonempty|required|trim(?:med)?|bool(?:ean)?s?)\b", re.I)
_BOTH_ENDS = re.compile(
    r"(?:去除|去掉|移除|刪除|忽略)(?:首尾|前後|頭尾|兩端|两端|前后|头尾)的?(?:空白|空格)|"
    r"\btrim(?:med)?\b", re.I)
_TRIM_EXCEPTION = re.compile(
    r"不|勿|只|僅|例外|分別|各自|除外|保留|"
    r"\b(?:not|never|no|only|except|respectively|leading|trailing|preserve|without)\b|n['’]t\b", re.I)


def field_checks(requirement, role):
    """Flag likely shared constraints. Never infer the type of an unrelated preceding field."""
    groups, probes = [], []
    for match in _FIELD_GROUP.finditer(requirement):
        if not _FIELD_RULE.search(match[2]):
            continue
        names = re.split(_FIELD_SEPARATOR, match[1])
        if len(names) >= 2:
            keys = [name.strip("`") for name in names]
            groups.append(", ".join(keys))
            rule = match[2]
            if _BOTH_ENDS.search(rule) and not _TRIM_EXCEPTION.search(rule):
                probes.append(" ".join(f'{name}=" V " → {name}="V".' for name in keys))
        if len(groups) == 3:
            break
    if not groups:
        return ""
    prefix = (" Check the grouped fields in the original request (" + " / ".join(groups) +
              "). Apply each shared type and normalization rule to EVERY member, including the first, "
              "before comparison, storage or lookup. Respect explicit exceptions. ")
    if probes:
        prefix += ("Check the shared trim constraint independently, holding other fields valid: "
                   + " ".join(probes) + " Compare with the unpadded value at the point of use. "
                   "Check against the original request even if an earlier report says otherwise. ")
    if role == "SA":
        return prefix + "Show a counterexample varying just the first field."
    if role == "SD":
        return prefix + "Challenge any broadened type or invented exception in the analysis."
    if role in BUILDER_ROLES:
        return prefix + "Parameterize invalid and equivalent inputs over all affected positions."
    return prefix + "Trace each field independently through validation and reuse. Test the first against the last."


_ILLUSTRATE_EACH = re.compile(
    r"(?:每[一個张張]*[頁页張张]|逐頁|逐页|(?:every|each) (?:slide|page))"
    r"[^。！？.!?\n]{0,38}(?:圖解|圖示|示意圖|图解|示意图|圖表|diagram|illustrat|visual explan)|"
    r"(?:圖解|图解|示意圖|diagram|illustrat)[^。！？.!?\n]{0,30}(?:每[一個]*[頁页]|(?:every|each) (?:slide|page))", re.I)


def diagram_check(role, request):
    if not _ILLUSTRATE_EACH.search(request) or re.search(
            r"(?:不用|不必|不要|無須|无需|不需要|不要求|no need to)\s*(?:每|逐|illustrate)", request, re.I):
        return ""
    if role in BUILDER_ROLES:
        return (" For each requested explanatory graphic, including the opening, choose one fact "
                "that the audience can infer from the marks themselves. Make the subject's visual "
                "language carry that fact through scale, motion or relationships. If replacing the "
                "drawing with unrelated decoration would lose no information, redesign the drawing.")
    if role in VERIFYING_GATES:
        return (" Verify the brief's per-page diagram requirement on each page, including the opening. "
                "State what each drawing explains and which marks convey it. A decorative motif beside "
                "independent text cannot explain a relationship. Report any actual omission with its page.")
    return ""


def shared_updates(request):
    """Relevant when independent writers can update the same durable state."""
    if re.search(r"單一寫入者|單一程序限定|不需(?:要)?(?:支援)?(?:並行|併發)|"
                 r"\bsingle[- ]writer\b|\bno concurrent (?:writes|access)\b", request, re.I):
        return False
    return bool(re.search(r"共用|共享|多人|多程序|同時寫|併發|並行|"
                          r"\b(?:shared|multi[- ](?:user|process)|concurrent|parallel)\b", request, re.I)
                and re.search(r"記錄|寫入|持久化|存檔|新增紀錄|儲存資料|更新資料|修改紀錄|"
                              r"\b(?:(?:persist|record|append)(?:s|ing)?|(?:sav|stor|writ|updat)(?:es?|ing))\b",
                              request, re.I))


def guidance(role, *, requirement, retry=False):
    from .visual_delivery import (
        decision_graphics,
        formats,
        original_deck,
    )

    media = set(formats(requirement))
    visual = bool(media & {"ui", "slides", "word", "pdf", "graphic"})
    instruction = _assignment(role, retry, visual)
    if not instruction:
        return instruction
    if not visual and not retry:
        instruction += field_checks(requirement, role)
        if not media and shared_updates(requirement):
            if role in BUILDER_ROLES:
                instruction += (" Protect the full read-modify-write transaction. Test overlapping independent "
                                "updates from separate processes and reopen to verify every acknowledged change.")
            elif role in VERIFYING_GATES:
                instruction += (" Check for lost updates between reading and committing shared state. "
                                "Atomic replacement alone does not serialize writers.")
        if re.search(r"\.(?:py|js|ts|go|rs|java|cs|cpp|rb|php|kt)(?![a-z0-9])", requirement, re.I):
            instruction += (" Start with the named files. Group independent reads in one turn. "
                            "Check related callers and tests as needed. Report conclusions once.")
    if visual and role in VERIFYING_GATES:
        instruction += (
            " For explicit visual requirements cite a visible feature of the actual work as evidence. "
            "If a requested subject, medium or diagram is absent, treat the omission as a major gap "
            "even on recheck. Request one targeted fix, preserving sound work. Never enforce optional ideas.")
    deck = media == {"slides"} and original_deck(requirement)
    analytical = "slides" in media and decision_graphics(requirement)
    if deck and role == "SD" and not retry:
        instruction = (
            "Independently audit the single most fragile inference. "
            + ("Recalculate from the user's inputs. Name the changed variable and the fixed ones. "
               "Test a value on each side of any boundary and equality. State units. "
               if analytical else
               "Identify what the audience must see in the picture to verify the explanation. "
               "Give one plausible but incorrect rendition and a visual test that distinguishes it. ")
            + "Use one line 「例：input → observable result」. Don't choose a layout, copy, "
              "tools or new deliverables. Keep summary short. Only escalate unresolved blockers.")
    if deck and role in BUILDER_ROLES and not retry:
        instruction = (
            "Follow the approved scope. The user is the client. Analyst visual suggestions are optional. "
            "Construct the central visual first. Translate each explicit style detail into a visible "
            "feature where requested. Draw physical subjects with identifying contours and working "
            "parts. Cover labels and ignore palette: can you recognize the objects and medium? "
            "Inspect the draft at reading size and refine it "
            "before review. Use captions for insights the picture doesn't already state. "
            "When a structure or mechanism repeats, generate its drawing from the rule and check "
            "each exception against the normal case. Read the result backwards: cover the captions, "
            "trace the diagram and independently recover each answer. For scaled graphics use one "
            "coordinate transform from the source values for marks, labels and units. "
            "Let the reader solve the closing question using reference points already taught. "
            "Leave room for font substitution. Break longer captions at meaning boundaries. "
            "Keep values and units together, use short headlines, "
            "and keep axis labels horizontal when rotating text could stack glyphs. "
            "Keep scratch work private inside the workspace. "
            "Remove only your own scratch files.")
    if deck and not retry:
        instruction += diagram_check(role, requirement)
        if role in BUILDER_ROLES and re.search(
                r"後排|后排|遠距離|遠處|投影|大禮堂|\b(?:back row|projected|projection|auditorium)\b",
                requirement, re.I):
            instruction += (
                " At small preview size, read the least prominent essential step, including units. "
                "For distant viewers aim for 24pt or larger for essential explanations unless specified. "
                "Remove duplicate prose to make room. Preserve the reasoning.")
    if "slides" in media and role in VERIFYING_GATES:
        instruction += (
            " For each explicitly requested design detail, identify its visible treatment on the "
            "rendered page. Palette alone cannot prove a particular medium or technique. "
            "If an explicit feature is visibly absent, name it and the affected pages as a major "
            "defect on first review. Do not demand a specific font or implementation. "
            "Check the rendered line endings. Ordinary CJK wrapping in readable prose is allowed. "
            "For a line-break finding cite the visible harm (e.g. clipped text, stranded punctuation "
            "or unit, a broken label, ambiguity) or the explicit requirement it violates. "
            "Keep harmless alternative breaks in the summary only.")
    if "slides" in media and _SECTION.search(requirement):
        instruction += (
            " For a requested cross-section show a cut through the subject, its exposed layers "
            "and how the working parts meet. A top view alone cannot show depth. Verify the "
            "viewpoint from the drawing itself, not its caption.")
    if deck and re.search(r"為什麼|为何|為何|为什么|成因|原理|如何運作|機制|機理|\b(?:why|causes?|how .{1,40} works?)\b",
                          requirement, re.I):
        instruction += (
            " Explain the mechanism: what changes, what remains fixed and how that produces the "
            "observed result. A sequence of named outcomes alone cannot answer why. Check technical "
            "terms against the picture. Resolve an ambiguous word by context without copying it into "
            "a factually wrong label. Preserve any explicitly required verbatim copy.")
    if deck and role == "SD" and not retry:
        return instruction
    if analytical and (role in BUILDER_ROLES or role in VERIFYING_GATES):
        instruction += (
            " For every hypothetical change, name the affected input AND its owner. Change that alone. "
            "Keep all other inputs, groups and time periods fixed. Recalculate both alternatives from "
            "the same source, verify equality and check the nearest valid values around each cutoff. "
            "Do not claim an outcome must change just because an input did. Check visual encodings "
            "with the labels hidden. A metaphor implying the opposite direction misleads readers. "
            "If each symbol represents a quantity, count them and reconcile with the stated total. "
            "Avoid assigning units to decoration. Each plotted group needs a visible, distinct key "
            "or direct label. Reserve space for the longest label and verify the count in the rendering.")
        if retry and role in BUILDER_ROLES:
            instruction += (
                " If a chart label or legend was missing in a rendered draft, count the visible "
                "entries in the NEW rendered image against the plotted series. Metadata is insufficient. "
                "If automatic placement still drops entries, switch to explicit native labels in "
                "reserved space, clear of all marks. Preserve the data and chart editability.")
    if retry:
        return instruction
    if "slides" in media and before_after(requirement):
        instruction += (
            " For before/after comparisons, independently derive and show the unchanged starting "
            "state alongside the new state on the requested page. Two different proposed outcomes "
            "are both AFTER. Verify the actual labels, units and magnitudes for both time points.")
    if visual and role in BUILDER_ROLES:
        # The maker already gets the same domain playbook as project chat.
        # Put extra requirements in verification, not another layer of art direction.
        if "ui" in media:
            instruction += (
                " For live interactions fit the changing subject, action and status together at first use "
                "on a 375x667 phone and 1280x720 laptop. Recompose for narrow screens. Keep hints secondary. "
                "Check control contrast against actual fills and preserve physical proportions when resizing.")
        if analytical:
            instruction += (
                " Let the visual itself carry the decision. Put the action on the affected subject, "
                "and make its consequence stand out from the alternatives. Give decisive references "
                "a visual weight distinct from gridlines. Use a consistent meaning for emphasis. "
                "Spend space on the evidence, not repeated headers or production notes.")
        return instruction
    if analytical:
        if role in {"SA", "SD"}:
            return instruction + (
                " In the design direction, specify which difference changes the decision and how a reader "
                "could see its magnitude. Independently calculate a plausible alternative to the recommendation.")
        return instruction + (
            " Recompute each alternative from source facts. Verify common baselines, proportional marks, "
            "direct labels, consistent terms and that the highlighted alternative matches the conclusion. "
            "Check the requested visual reference is recognizable in the rendered output.")
    if not visual and _NUMERIC.search(requirement):
        instruction += (
            " Separate valid inputs from output representation. Derive a boundary case where intermediate "
            "precision, ambient settings or narrowing conversion changes the answer. Verify exact results "
            "under a different caller configuration without changing it or inventing limits. If a valid "
            "value exceeds the storage type, first apply any business rule decidable without storing it. "
            "Do not silently redefine a valid value as malformed to suit the chosen representation.")
    if visual and role == "SD":
        return instruction + (
            " Make that example a visual test: what should this audience understand from the actual picture "
            "without reading the explanation? Name two distinguishing details grounded in the brief.")
    if visual and role in VERIFYING_GATES:
        if "ui" in media:
            instruction += (
                " Trace a mobile interaction visually. Where is its result relative to the active control? "
                "Check feedback after scrolling and narrow-screen line breaks. Separate inconveniences from "
                "incorrect or unreachable outcomes.")
        return instruction + (
            " Check visual meaning without labels: can the audience recognize the requested subject, "
            "relationships and decision from the actual shapes, proportions and scene? If an explicit visual "
            "requirement fails, identify the specific misleading detail and preserve the rest.")
    if not visual and _PERSISTENCE.search(requirement):
        if role == "SD":
            return instruction + (
                " Make the extra example a fault injection where the storage API returns normally but the "
                "effect is incomplete. Describe a feasible trigger in the user's environment and exact state.")
        if role in BUILDER_ROLES:
            return instruction + (
                " Establish the postcondition of EACH write before reporting success. For mutable records "
                "check affected rows or read back exact values, including inserts. For streams check completion "
                "before publish. Simulate the first operation failing (including setup) and a silent no-op. "
                "Apply the same failure policy at setup as during processing unless explicitly different. Preserve "
                "caller-owned transactions and data. Check numeric range at storage boundaries without adding "
                "input limits. Use isolated tests within scope.")
        if role in VERIFYING_GATES:
            return instruction + (
                " Audit each success exit against each persistent effect. Locate unchecked write results. "
                "Trace setup failures outside the main loop too. If the caller expects a status for write "
                "failure, can initialization instead throw? Can a write silently do nothing? Show an "
                "actual minimal reproducer with prior state and outcome if it violates the user's contract.")
        return instruction + (
            " Include the failure of the first side effect, even setup, before any normal item can run. "
            "Derive the caller-visible response and preserved state from the original contract.")
    return instruction


def _assignment(role, retry, visual):
    """Assign distinct work in existing calls. The maker owns unspecified design choices."""
    if role == "SA":
        return (
            "Derive up to three high-value acceptance examples BEFORE implementation. Put each on its own "
            "line as 「例：situation → expected outcome」 in the user language. Include a boundary or failed action "
            "followed by normal use when relevant. Compute concrete results from supplied facts independently. "
            "Keep summary short. No speculative features, layout prescriptions or restating the request.")
    if role == "SD":
        return (
            "Challenge the analyst's examples against the original request. Add one distinct case combining "
            "rules that could each pass separately. Include it on one line as 「例：input → expected result」 or 「Example: input → expected result」. "
            "Identify the invariant and how to preserve it on failure. Do not duplicate "
            "analysis or dictate aesthetics. Keep it to one paragraph plus the example. "
            "A catch you resolved in your design is a decision. Request revision only for an unresolved "
            "blocker that prevents implementation.")
    if role in BUILDER_ROLES:
        scratch = (" Keep all scratch work, including previews and browser profiles, in a private folder "
                   "inside the authorized workspace. Remove only your own scratch files. "
                   "When the host supplies previews, use its evidence instead of a second browser.")
        if retry:
            return (
                "Make a minimal correction for the evidenced defects only. Preserve all unaffected behavior, "
                "user edits and visual identity. Recheck the failure and its closest previously working case. "
                "Never weaken tests to pass. Report the actual before/after observations. "
                "If reviewer images are attached they show the failure as delivered. When your preview "
                "differs, fix the rendering dependency. Never dismiss visible evidence based on source alone." + scratch)
        if visual:
            return ("Start with the user's words. Treat the team's proposed examples as hypotheses to test "
                    "after designing. Verify every headline, chart and interaction against the source facts. "
                    "Distinguish peaks from all qualifying cases. Preserve every approved constraint." + scratch)
        return (
            "Derive the solution from the original request. Check the examples independently. If inconsistent "
            "follow the user. Verify the delivered artifact, including the hardest combination and recovery, "
            "using focused checks within permissions. Record expected vs observed in tests, label unrun cases. "
            "Where relevant check state after partial failure, retry, invalid input and preservation of prior "
            "work. Keep meaningful regression tests within scope." + scratch)
    if role in VERIFYING_GATES:
        if retry:
            return ("Trace each returned defect and adjacent behavior through the corrected artifact. "
                    "Check changed tests still enforce the original result. Put resolved items in summary only. "
                    "Keep the stated recheck scope.")
        return (
            "Independently derive a counterexample from the request before trusting the author's report. "
            "Trace it through the actual delivered files. Compare each earlier example to implementation and "
            "host evidence. Report expected vs observed with a specific file or location in summary. "
            "Distinguish a static trace from execution. A reproduced or provable violation of the explicit "
            "contract (including error behavior) is major: set needs_revision=true and give its evidence. "
            "In findings group each proven defect with its missing test. Keep speculative risks, "
            "optional improvements and passed checks in summary. Do not turn unsupported input "
            "types into requirements. "
            "Do not block for optional examples, absent extras or personal taste.")
    return ""


_EXAMPLE = re.compile(r"^(?:驗收)?(?:例|範例|案例|示例|例子|example|case)\s*[一二三四1-9]?(?:（[^）]{1,40}）)?\s*[:：]\s*", re.I)


def _cases(summary):
    """Keep only proposed outcomes. In particular 'A → B' is also common in diagrams."""
    lines = [s.strip(" -*\t") for s in summary.splitlines()]
    for i, line in enumerate(lines):
        if not line or len(line) > 320:
            continue
        if re.match(r"^(輸入|输入|input)[:：]", line, re.I) and i + 1 < len(lines):
            outcome = lines[i + 1]
            if re.match(r"^(預期|预期|expected)[:：]", outcome, re.I) and len(line + outcome) <= 320:
                yield line + " → " + outcome
                continue
        if _EXAMPLE.match(line) or re.match(r"^(?:\d+[.)、]|•)\s*", line):
            left, sep, right = line.replace("->", "→").partition("→")
            if sep and right.strip() and _EXAMPLE.sub("", left).strip():
                yield line


def examples(store, project, task):
    """Only the latest design and analysis from this round, even on restart."""
    rows = store.all(
        "SELECT e.role, json_extract(e.result,'$.report.summary') AS summary FROM agent_executions e "
        "JOIN task_flows f ON f.project_id=e.project_id AND f.task_id=e.task_id "
        "WHERE e.project_id=? AND e.task_id=? AND e.created>=f.created AND e.role IN ('SA','SD') "
        "AND e.status='SUCCEEDED' AND e.role_ref IS NULL AND NOT coalesce(json_extract(e.result,'$.report.simulated'),0) "
        "ORDER BY e.rowid DESC", (project, task))
    design = None
    cases = []
    for row in rows:
        if row["role"] == "SA":
            cases = list(dict.fromkeys(_cases(row["summary"] or "")))[:3]
            break
        if design is None:
            design = next(_cases(row["summary"] or ""), "")
    if design and design not in cases:
        cases.append(design)
    return redact(json.dumps(cases, ensure_ascii=False)) if cases else ""


def repeat_count(store, project, task, index):
    """Follow explicit reviewer links across paraphrases. A new or resolved point resets the run."""
    rows = store.all(
        "SELECT g.verdict,g.detail FROM flow_gate_results g JOIN task_flows f "
        "ON g.project_id=f.project_id AND g.task_id=f.task_id "
        "WHERE g.project_id=? AND g.task_id=? AND g.step_index=? AND g.created>=f.created "
        "AND NOT EXISTS (SELECT 1 FROM flow_escalations e WHERE e.project_id=g.project_id "
        "AND e.task_id=g.task_id AND e.step_index=g.step_index AND e.created>=g.created) "
        "ORDER BY g.created DESC,g.rowid DESC LIMIT 3", (project, task, index))
    identities = None
    count = 0
    for row in rows:
        points = json.loads(row["detail"]).get("blocking") or []
        if row["verdict"] != "NEEDS_REVISION" or not points:
            break
        current = {p.get("original_claim") or p["claim"] for p in points}
        if identities is not None and identities != current:
            break
        identities = current
        count += 1
    return count


def correction_feedback(gate, repeats):
    from .flows import feedback_text

    feedback = feedback_text(gate)
    if repeats >= 2:
        feedback += (
            "\nThe same defects survived a correction. Reproduce the failure using the reviewer's "
            "evidence first. Identify why the previous fix failed, then change technique only at that "
            "point. Use a concrete check that would fail on the prior draft and verify the corrected "
            "output with it. Preserve the surrounding work and previously resolved items.")
    return feedback
