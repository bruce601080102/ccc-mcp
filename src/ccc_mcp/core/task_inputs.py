"""Ask for essential user facts, not routine review or implementation notes."""

import json
import re

_MISSING = re.compile(
    r"未提供|未給|尚未確認|未定|待確認|待補|缺少|欠缺|缺乏|缺漏|沒有提供|"
    r"(?:請|需要?|須).{0,12}(?:確認|提供|補充)|missing|not (?:supplied|provided)|needs? confirmation",
    re.I,
)
_PRICES = re.compile(r"售價|價格|定價|價錢|幣別|金額|prices?|currency", re.I)


def _missing_price(sentence, request):
    # A report can describe missing validation, rather than missing business data.
    # Remove only the noun phrase. A second request for actual amounts still counts.
    sentence = re.sub(
        r"(?:金額|價格|售價|幣別|定價|價錢)(?:、[^，,。；;：:]{1,40})?(?:的)?"
        r"(?:檢查|驗證|檢核|校驗|判斷|限制|防呆)|"
        r"\b(?:amount|price|currency)\s+(?:checks?|validation|validators?|guards?)\b", "", sentence, flags=re.I)
    # A pending decision about parsing a price field is not a request for product prices.
    if not _PRICES.search(sentence) or not _MISSING.search(sentence):
        return False
    field = r"欄位|小數|格式|科學記號|解析|四捨五入|\b(?:field|decimal|format|parse|rounding)\b"
    if (re.search(r"匯入|匯出|讀取|解析|轉檔|程式|\.py\b|\b(?:import|export|parse|function|csv)\b", request, re.I)
            and re.search(field, sentence, re.I)):
        return bool(re.search(
            r"(?:未提供|待補|缺少|請提供).{0,10}(?:實際|各項|每(?:件|項|款))?(?:售價|價格|幣別)|"
            r"(?:售價|價格|幣別)(?:與幣別)?(?:尚未提供|未提供|待補)|missing (?:actual )?prices?\b",
            sentence, re.I))
    return True


def question(report, request):
    action = str(report.get("next_action") or "")
    marked = re.search(r"(?:^|\n)需要補充[：:]\s*([^\n]+)", action)
    text = "\n".join(
        str(report.get(k) or "") for k in ("next_action", "summary", "reason", "blocking")
    )
    missing_price = any(
        _missing_price(s, request) for s in re.split(r"[。！？；;\n]", text)
    )
    if (
        _PRICES.search(request)
        and missing_price
        and not re.search(r"(?:NT[$＄]|[$＄])\s*\d|\d\s*(?:元|圓|TWD|USD)", request, re.I)
        and not re.search(r"示例價|自行(?:決定|設定|訂價|定價)|假資料|範例價格|佔位即可", request)
    ):
        group = re.search(
            r"[（(]([^()（）,，\n]{1,120}、[^()（）,，\n]{1,120})[,，][^()（）]*價", request
        )
        if group:
            return {"prompt": "Please give the prices and currency for {items}.", "items": group[1]}
        return {"prompt": "Please give the missing prices and currency."}
    if marked:
        return {
            "prompt": "Please provide the missing information: {items}",
            "items": marked[1][:400],
        }
    return None


def repeated_question(store, project, task, index, request):
    rows = store.all(
        "SELECT detail,verdict FROM flow_gate_results WHERE project_id=? AND task_id=? AND step_index=? "
        "AND created>=(SELECT created FROM tasks WHERE project_id=? AND id=?) "
        "ORDER BY created DESC,rowid DESC LIMIT 2",
        (project, task, index, project, task),
    )
    questions = [
        question(json.loads(row["detail"]), request) for row in rows if row["verdict"] != "PASS"
    ]
    if len(questions) == 2 and questions[0] == questions[1]:
        return questions[0]
