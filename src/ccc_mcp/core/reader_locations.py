"""Match reader claims to printed evidence, independently of the model's page counters."""

import re

from .reader_checks import plain

UNKNOWN = "位置未確認"


def normalized(text):
    return re.sub(r"[^\w%#]", "", plain(text).casefold())


def page_text(info):
    return plain("".join(t["text"] for t in info["text"]))


def excerpts(value):
    """Keep quoted strings, labels with units, and short names tied to a quantity."""
    value = plain(str(value))
    yield from re.findall(r'[「『“"《]([^」』”"》]+)[」』”"》]', value)
    yield from re.findall(r"[一-鿿]{2,8}\([元人張件次日年月時分秒%]{1,4}\)", value)
    # Prose can add a verb between the name and count printed together on a card.
    for name, count in re.findall(
        r"([一-鿿](?:小姐|先生|女士|同學))(?:同行|共計|合計|共|一行)?(\d+人)", value
    ):
        yield name + count


def locate(data, item, other=False):
    """Use an actual excerpt. A guessed page alone is never enough to attach a picture."""
    # A scanned card can be embedded between two perfectly searchable paragraphs.
    # Keep the text layers separate so a match cannot straddle their boundary.
    pages = {
        k: normalized(page_text(info)) + "\n" + normalized(info.get("ocr", ""))
        for k, info in data.items()
    }
    quote = item.get("other_quote" if other else "quote")
    matched = set()
    if isinstance(quote, str) and len(key := normalized(quote)) >= 2:
        matched = {k for k, text in pages.items() if key in text}
        if len(matched) == 1:
            return next(iter(matched))
    if not other and not item.get("other"):
        # A short quote may occur on several pages. Resolve it only when another
        # literal excerpt in the answer/observation independently identifies one.
        for field in ("position", "answer", "observed"):
            for excerpt in excerpts(item.get(field, "")):
                key = normalized(excerpt)
                if len(key) < 2:
                    continue
                hits = {k for k, text in pages.items() if key in text}
                if hits:
                    if matched and not matched.intersection(hits):
                        return None
                    matched = matched.intersection(hits) if matched else hits
    if matched:
        return next(iter(matched)) if len(matched) == 1 else None
    phrase = " ".join(str(item.get(key, "")) for key in ("position", "observed", "answer", "task"))
    # The text of a button inside a bitmap isn't in the text layer. Its clipping is
    # independently observable where the renderer drew an image across the boundary.
    if re.search(r"按鈕|截圖|圖片|圖像|插圖|卡片", phrase) and re.search(
        r"切|裁|超出|截斷|邊界外|遮|看不[到見]", phrase
    ):
        clipped = [k for k, v in data.items() if v.get("images")]
        if len(clipped) == 1:
            return clipped[0]
    if quote and not other and not item.get("other"):
        # Never substitute a different detail from the question for missing evidence.
        phrase = str(quote) + " " + str(item.get("position", ""))
    phrase = re.sub(r"第\s*\d+\s*頁", "", phrase)
    if item.get("other") is not None:
        values = re.findall(r"\d+(?:\.\d+)?%", phrase)
        if len(values) == 2:
            hits = [k for k, text in pages.items() if values[int(other)] in text]
            if len(hits) == 1:
                return hits[0]
        return None
    keys = re.findall(r"[「『“\"]([^」』”\"]{2,90})[」』”\"]|([A-Za-z]{3,}|步驟\s*\d+)", phrase)
    hits = set()
    for a, b in keys:
        key = normalized(a or b)
        if len(key) < 2:
            continue
        matches = [k for k, text in pages.items() if key in text]
        if len(matches) == 1:
            hits.add(matches[0])
    if len(hits) == 1:
        return hits.pop()
    if hits:
        return None
    # A short printed heading at the start of a location can be sufficient.
    for token in re.findall(r"[一-鿿]{3,}", str(item.get("position", ""))):
        for key in (token[:3], token[-3:]):
            found = [k for k, text in pages.items() if key in text]
            if len(found) == 1:
                hits.add(found[0])
    if hits:
        return hits.pop() if len(hits) == 1 else None
    # Unquoted phrases in older answers. Ignore common short fragments.
    parts = re.findall(r"[\w%]{4,}", plain(phrase))
    for size in range(12, 3, -1):
        chunks = {normalized(s[i : i + size]) for s in parts for i in range(len(s) - size + 1)}
        matches = [k for k, text in pages.items() if any(c in text for c in chunks)]
        if matches:
            return matches[0] if len(matches) == 1 else None


def align(item, data):
    page = locate(data, item)
    other = locate(data, item, True) if item.get("other") is not None else None
    if page == other:
        other = None
    corrected = {}
    if isinstance(item.get("page"), int):
        corrected[item["page"]] = page
    if isinstance(item.get("other"), int):
        corrected[item["other"]] = other
    for field in ("answer", "position", "observed", "expected", "task"):
        if isinstance(item.get(field), str):

            def reference(match):
                # An exact, verified quote outweighs a few similar words elsewhere.
                number = int(match[1])
                if number in corrected:
                    n = corrected[number]
                    return f"第 {n} 頁" if n else "另一頁（沒能確認是哪一頁）"
                # Additional references need their own evidence.
                tail = re.split(r"[，。；、]|第\s*\d+\s*頁", match.string[match.end() :])[0]
                if tail:
                    verified = locate(data, {"answer": tail})
                    if verified is not None:
                        return f"第 {verified} 頁"
                return "另一頁（沒能確認是哪一頁）"

            item[field] = re.sub(r"第\s*(\d+)\s*頁", reference, item[field])
    return page, other


def step_gaps(data):
    """Read actual PDF lines. Do not mistake decimal values or numbered page footers for steps."""
    previous = {}
    for page, info in data.items():
        if page - 1 not in data:
            previous.clear()
        lines = []
        last_y = None
        for part in info["text"]:
            y = part.get("y")
            if not lines or y is None or last_y is None or abs(last_y - y) > 0.005:
                lines.append("")
            lines[-1] += part["text"]
            last_y = y
        text = "\n".join(lines)
        text = re.sub(
            r"(步驟[ \t]*\d+(?:[、，,][ \t]*\d+)+)(?![.．\d])",
            lambda m: re.sub(r"[、，,]", "、步驟 ", m[1]),
            text,
        )
        # Some fonts split even the number into a separate text run.
        for match in re.finditer(
            r"步驟\s*(\d{1,3})|第\s*(\d{1,3})\s*步|(?:^|[、，,]|(?<=\s))\s*(\d{1,3})[.．、](?!\d)(?=\s*\S)",
            text,
            re.M,
        ):
            style = "number" if match[3] else "step"
            number = int(match[1] or match[2] or match[3])
            prior = previous.get(style)
            if prior and prior[0] + 1 < number and (style == "step" or prior[2] >= 2):
                yield page, prior[1], prior[0], number
            previous[style] = (number, page, prior[2] + 1 if prior and prior[0] < number else 1)
