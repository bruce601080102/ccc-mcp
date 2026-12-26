"""Read-only visual assessment. Neither generation nor acceptance consumes these scores."""

import json
import re
import unicodedata
from fractions import Fraction

from ..infra.security import redact

MODEL = "claude-haiku-5-5"
VERSION = "visual-review-1"
# Fit, appeal, distinction, communication, craft, usefulness. Never weight by
# subject, tool, workflow, cost, maker's rationale or previous preferences.
PROFILES = {
    "identity": (25, 25, 20, 10, 15, 5),
    "decision": (15, 10, 10, 35, 15, 15),
    "learning": (20, 20, 15, 25, 15, 5),
    "interaction": (15, 15, 10, 15, 15, 30),
    "general": (20, 15, 15, 20, 15, 15),
}
PURPOSES = {
    "identity": r"品牌形象|品牌識別|宣傳|推廣|行銷|吸引|招募|招生|形象|留下印象|建立信任|感受到|"
                r"\b(?:brand(?:ing| identity)?|campaign|promot\w*|showcase|recruit\w*|attract|impress)\b",
    "decision": r"決策|決定|評估|建議量|做出選擇|分析|取捨|權衡|提案|比較方案|經營會議|"
                r"\b(?:decid\w*|decision\w*|evaluat\w*|recommend\w*|trade.offs?|choose between|analys\w*)\b",
    "learning": r"解說|解釋|教學|教會|認識|分清|訓練|學會|教導|科普|教材|手冊|指南|看懂|理解|"
                r"\b(?:teach\w*|learn\w*|explain\w*|understand|guide|manual|tutorial|how to|training)\b",
    "interaction": r"互動|試算|填寫|操作介面|可操作|點擊|按鈕|表單|篩選|拖曳|切換|遊戲|即時|結帳|"
                   r"\b(?:interactiv\w*|calculator|dashboard|click|form|filter|drag|toggle|game|checkout|book online)\b",
}

# Do not disclose weights. Ask for evidence before the mark, in the same
# image-bearing turn, outside of actionable findings.
AXES = ("契合", "焦點", "辨識", "傳達", "細節", "目的")
FIELD = ',"visual":' + json.dumps(
    dict.fromkeys(AXES, ["圖序", "具體位置和效果", "分數"]), ensure_ascii=False, separators=(",", ":")
)
RUBRIC = """
visual 六項鍵名不變，各給一筆，不逐頁給分。先看實際畫面的第一眼焦點，再對照需求的對象、目的、感受與限制。
每項選一張代表圖，按附圖順序從 1 編號。圖序和分數都填整數，分數從 0 到 10。每筆引用畫面特徵，勿照抄欄位名。
六個短句各寫出具體位置和效果，依序是
①主題與受眾契合 ②視覺吸引力與焦點 ③原創辨識度（換掉標題還能認出特色嗎）④資訊層級與可讀性 ⑤排版與細節 ⑥畫面是否幫人完成目的。
0完全妨礙、3明顯不足、5基本可用、7成熟、9出色、10典範。依證據獨立給分；無法看圖回 null。
克制、留白、不對稱或沿用既有風格本身不扣分，裝飾多不加分。喜好只寫在 visual，不當成缺陷。確實違反明示要求或影響使用的問題仍照原規則列出。
"""


def weights(request):
    """Give each distinct purpose one vote. Largest remainders keep the sum at 100."""
    text = unicodedata.normalize("NFKC", request).casefold()
    active = [key for key, regex in PURPOSES.items() if re.search(regex, text)] or ["general"]
    sums = [sum(column) for column in zip(*(PROFILES[key] for key in active))]
    parts = [divmod(value, len(active)) for value in sums]
    result = [whole for whole, _ in parts]
    for i in sorted(range(len(parts)), key=lambda i: -parts[i][1])[:100 - sum(result)]:
        result[i] += 1
    return active, result


def _observation(raw, pictures):
    """Reject the optional score alone on malformed, ungrounded or partial input."""
    if not pictures or not isinstance(raw, list) or len(raw) != 6:
        return None
    rows = []
    for row in raw:
        if not isinstance(row, list) or len(row) != 3:
            return None
        index, note, mark = row
        # The JSON example uses strings for placeholders. Accept decimal
        # strings losslessly, never coerce floats, booleans or percentages.
        if isinstance(index, str) and re.fullmatch(r"[1-9][0-9]?", index):
            index = int(index)
        if isinstance(mark, str) and re.fullmatch(r"10|[0-9]", mark):
            mark = int(mark)
        if (type(index) is not int or not 1 <= index <= len(pictures)
                or type(mark) is not int or not 0 <= mark <= 10
                or not isinstance(note, str) or len(note.strip()) < 4 or note.strip() == "具體位置和效果"):
            return None
        rows.append({"picture": pictures[index - 1], "note": redact(note.strip())[:160], "mark": mark})
    return {"count": len(pictures), "rows": rows}


def observations(raw, pictures):
    """Accept one set for the batch, or one complete, ordered set per image."""
    if isinstance(raw, dict):
        if raw.keys() != set(AXES):
            return [None]
        raw = [raw[key] for key in AXES]
    if pictures and len(pictures) > 1 and isinstance(raw, list) and len(raw) == len(pictures) * 6:
        batches = []
        for index in range(len(pictures)):
            part = _observation(raw[index * 6:index * 6 + 6], pictures)
            if not part or any(row["picture"] != pictures[index] for row in part["rows"]):
                return [None]
            batches.append(dict(part, count=1))
        return batches
    return [_observation(raw, pictures)]


def score(request, batches):
    """Count pages once, not extra pairwise comparisons. Round only at display precision."""
    if not batches or not all(batches):
        return None
    active, limits = weights(request)
    count = sum(batch["count"] for batch in batches)
    items = []
    for i, limit in enumerate(limits):
        marks = sum(batch["rows"][i]["mark"] * batch["count"] for batch in batches)
        # Keep the weakest batch's example visible when the file spans many batches.
        example = min((batch["rows"][i] for batch in batches), key=lambda row: row["mark"])
        items.append({"points": round(Fraction(marks * limit, count)) / 10, "limit": limit,
                      "picture": example["picture"], "note": example["note"]})
    return {"version": VERSION, "model": MODEL, "purposes": active, "count": count,
            "total": round(sum(item["points"] for item in items), 1), "items": items}
