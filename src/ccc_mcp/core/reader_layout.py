"""Locate visible defects on the rendered page. Coordinates are fractions from the top left."""

import re
from collections import Counter
from statistics import median

from .reader_checks import box
from .reader_locations import excerpts, normalized

MISSING = re.compile(r"找不到|看不到|無法|讀不到|未顯示|#{3,}")
CLIPPED = re.compile(
    # Text split across lines is still readable. Keep any independent evidence of clipping.
    r"超出|越界|邊界外|邊緣外|延伸到.{0,6}外|切掉|切斷|切到|切去|被切(?!成\s*[數多兩二三四\d]+\s*行)|"
    r"裁切|裁掉|被裁|截斷|截掉|被截|"
    r"遮[擋住蔽蓋]|蓋住|重疊|看不[到見]|看不全|只看得到|只顯示一部[份分]|顯示不完整|"
    r"欄寬|#{3,}|井字|井號|欄.{0,3}(?:過窄|太窄)|顯示不下"
)
CONTROL = re.compile(r"按鈕|按鍵|按紐|操作鍵|送出鍵|button", re.I)
ACTION = re.compile(
    r"^(?:確認|確定|送出|傳送|提交|登入|註冊|預約|儲存|下載|下一步|繼續|立即|開始|submit|confirm|save|next)",
    re.I,
)
IMPORTANT = re.compile(
    r"步驟|第\s*\d+\s*步|標題|關鍵數字|重要數字|合計|總額|營收|結算|金額|成長率|截止|"
    r"\d[\d,.]*\s*(?:%|元|萬|億)|[$€£]\s*\d|heading|title|step\s*\d",
    re.I,
)
SECONDARY = re.compile(r"裝飾|頁尾|頁腳|頁碼|浮水印|角落小字|footer|decoration", re.I)


def family(message):
    if re.search(r"對比|字色|顏色太淡|字太淡|與背景太接近", message):
        return "contrast"
    if re.search(r"字[型體級].{0,5}小|點，投影|字太小|字過小|小字難", message):
        return "size"
    if re.search(r"看不[到見].{0,8}(?:解釋|說明|定義|單位)", message) and not re.search(
        "遮|裁|切|邊界", message
    ):
        return None
    if CLIPPED.search(message):
        return "clip"


def near(a, b):
    # Allow one short line of imprecision at the edges of a text run.
    return all(max(a[i], b[i]) <= min(a[i + 2], b[i + 2]) + 0.018 for i in (0, 1))


def control(line):
    name = normalized(line["text"])
    return len(name) <= 22 and (CONTROL.search(name) or ACTION.match(name))


def lines_on(page):
    return [
        t
        for t in (*page.get("text", []), *page.get("ocr_lines", []))
        if {"x", "y", "end"} <= t.keys()
    ]


def locate(lines, quote, position, message):
    """A unique printed label beats prose such as 'the button on the right'."""
    keys = [quote, *excerpts(position), *excerpts(message), position]
    for label in keys:
        key = normalized(label)
        if len(key) < 2:
            continue
        matches = [t for t in lines if key in normalized(t["text"])]
        if matches and all(near(box(matches[0]), box(t)) for t in matches):
            return matches[0]
    if CONTROL.search(position + message):
        buttons = [t for t in lines if control(t)]
        if len(buttons) == 1:
            return buttons[0]


CUT_SENTENCE = "文字被切斷，讀者看不到完整內容"


def cut_sentence(position, message, quote, affected):
    # A quoted label in the report may itself have been abbreviated. Only look
    # for running text when there is independent evidence of clipping.
    if SECONDARY.search(position + message):
        return False
    if re.search(r"句子.{0,8}(?:沒|未|不完整|被切|截斷)|句中|半句|文字被切斷", message):
        return True
    samples = [quote, *excerpts(message)]
    samples.extend(t["text"] for t in affected if t["end"] > 1 or t["x"] < 0)
    return any(
        not SECONDARY.search(text)
        and (
            len(normalized(text)) >= 8 or re.search(r"[\w][，,；;。！？][\w]|請|務必|必須|需", text)
        )
        for text in samples
    )


def describe(item, page, request, quote="", bounds=None):
    """Decide from the affected element, never the severity proposed by the reader."""
    message = item["observed"]
    defect = family(message)
    if not defect:
        return
    item.update(layout=defect, type="外觀瑕疵")
    lines = lines_on(page)
    pos = item["position"]
    if bounds and len(bounds) == 4:
        item["bounds"] = bounds
    else:
        line = locate(lines, quote, pos, message)
        if line:
            item["bounds"] = box(line)
    region = item.get("bounds")
    affected = []
    if region:
        affected = [t for t in lines if near(region, box(t))]
        if message.startswith("圖片超出"):
            # Only inspect the clipped edge, not every label in the screenshot.
            affected = [
                t
                for t in affected
                if any(
                    (region[i] < 0 and box(t)[i] < 0.035)
                    or (region[i + 2] > 1 and box(t)[i + 2] > 0.965)
                    for i in (0, 1)
                )
            ]
    labels = [t["text"] for t in affected]
    labels.extend(excerpts(pos + message))
    name = " ".join([pos, *labels])
    button = CONTROL.search(pos + message) or any(control(t) for t in affected)
    item["title"] = {
        "clip": "部分內容看不到",
        "size": "字太小",
        "contrast": "文字和背景不容易分辨",
    }[defect]
    if button:
        item["title"] = {
            "clip": "按鈕被切掉或遮住",
            "size": "按鈕上的字太小",
            "contrast": "按鈕上的字不容易看清楚",
        }[defect]
        if affected and message.startswith("圖片超出"):
            item["position"] = "圖片右側的按鈕" if region[2] > 1 else "圖片邊緣的按鈕"
    elif defect == "clip" and cut_sentence(pos, message, quote, affected):
        item["title"] = CUT_SENTENCE
    required = bool(
        button
        or item["title"] == CUT_SENTENCE
        or any(t.get("heading") for t in affected)
        or IMPORTANT.search(name)
        or (not SECONDARY.search(pos) and IMPORTANT.search(message))
        or any(len(key := normalized(s)) >= 2 and key in normalized(request) for s in labels)
    )
    item["severity"] = "must" if required else "note"
    line = next((t for t in affected if box(t) == region), None)
    if not line:
        return
    if defect in ("contrast", "size"):
        item["printed"] = normalized(line["text"])
    if defect == "contrast" and line.get("ratio") and line.get("size"):
        from .reader_checks import contrast_limit

        # A repeating folio is one typographic element, even as the page counter changes.
        if line["y"] < .25 or line["y"] > .85:
            folio = re.fullmatch(r"\s*(?:·\s*([a-zA-Z ]+)\s*\d+|\d+\s*/\s*\d+)\s*", line["text"])
            if folio:
                item["printed"] = "folio:" + (folio[1] or "").strip().lower()
                item["observed"] = re.sub("「[^」]+」", "頁碼", item["observed"], count=1)
        item.update(contrast=line["ratio"], minimum=contrast_limit(line))
        item["severity"] = "must" if item["contrast"] < item["minimum"] else "note"
    if defect == "size" and line.get("size"):
        for spec in re.finditer(r"(\d+(?:\.\d+)?)\s*(?:點|pt\b|磅)", request, re.I):
            if abs(float(spec[1])-line["size"]) > .05:
                continue
            context = re.split(r"[。；\n]", request[spec.end():])[0][:90]
            before = re.split(r"[。；\n]", request[:spec.start()])[-1][-60:]
            if (len(item["printed"]) >= 2 and item["printed"] in normalized(before+context)
                    or re.search(r"(?:全文|所有文字|全篇|全部文字)",before)
                    or line["y"] > .8 and re.search(r"頁尾|底部|頁腳|footer",before+context,re.I)
                    and not list(excerpts(before+context))):
                item["observed"] = (f"你指定用 {line['size']:g} 點小字，投影時可能不容易看清楚。"
                                    "如果想放大，可以改用 14 點並多留一點空間。")
                item.update(severity="note", specified=f"{line['size']:g}")
                break


def same_place(a, b):
    if a.get("bounds") and b.get("bounds"):
        return near(a["bounds"], b["bounds"])
    # A screenshot can span both halves of the page. If OCR is unavailable,
    # intersect its real extent with the region described by the reader.
    for target, description in ((a, b), (b, a)):
        if bounds := target.get("bounds"):
            pos = description["position"]
            if re.search("右側|偏右|右邊|右上|右下", pos) and bounds[2] < 0.48:
                return False
            if re.search("左側|偏左|左邊|左上|左下", pos) and bounds[0] > 0.52:
                return False
            if re.search("上方|上半|上角", pos) and bounds[1] > 0.52:
                return False
            if re.search("下方|下半|下角", pos) and bounds[3] < 0.48:
                return False
            return True
    # Without printed coordinates, don't join two explicitly distinct regions.
    for left, right in (("左", "右"), ("上", "下")):
        if any(left in x["position"] and right in y["position"] for x, y in ((a, b), (b, a))):
            return False
    return True


def combine(local, reader):
    if reader["shot"] != local["shot"] and reader["shot"] not in [
        s["shot"] for s in local.get("also", [])
    ]:
        local.setdefault("also", []).append({k: reader[k] for k in ("shot", "flow", "steps")})
    if reader["severity"] == "must" and not (local.get("specified") or local.get("minimum")):
        local["severity"] = "must"
    if (
        reader.get("title")
        and not CONTROL.search(local.get("title", ""))
        and (local.get("title") != CUT_SENTENCE or CONTROL.search(reader["title"]))
    ):
        local["title"] = reader["title"]
    pos = reader["position"]
    if not reader.get("from_reader"):
        if local.get("printed") and local["printed"] == reader.get("printed") and local["shot"] != reader["shot"]:
            return
        if reader["observed"] != local["observed"]:
            local["observed"] += " " + reader["observed"]
        return

    def specificity(place):
        return (
            bool(re.match(r"^[A-Z]{1,3}(?:\d+| 欄)", place)),
            bool(CONTROL.search(place)),
            len(place),
        )

    if reader["shot"] == local["shot"] and specificity(pos) > specificity(local["position"]):
        local.update(position=pos, steps=reader["steps"])
    note = local.get("reader_note", "")
    if reader["observed"] not in note:
        local["reader_note"] = (note + " " + reader["observed"]).strip()
    if reader.get("expected"):
        local["expected"] = reader["expected"]


# Compare printed coordinates, never the widths of individual words or PDF font IDs.
DESIGN_LIMITS = dict(fonts=2, sizes=5, margin=.015, repeats=3, tolerance=.025)


def design_findings(data, slides=False, titles=()):
    from .reader_checks import intentional_blank, plain

    families, sizes, margins = {}, {}, {}
    counts = {"fonts": Counter(), "sizes": Counter()}
    previous, streak, last = None, 0, 0
    level = 0
    for n, info in sorted(data.items()):
        if intentional_blank(info):
            continue
        lines = [t for t in info["text"] if t.get("upright", True) and t.get("size", 0) > 0]
        if not lines:
            continue
        for t in lines:
            font = re.sub(r"^[A-Z]{6}\+", "", t.get("family", ""))
            font = re.sub(r"[-, ]?(?:BoldItalic|Italic|Bold|Regular|Medium|Light|Semibold|Roman|PS)?(?:MT)?$", "", font, flags=re.I)
            if font and not re.search("symbol|dingbat|emoji", font, re.I):
                families.setdefault(font.casefold(), (n, t))
                counts["fonts"][font.casefold()] += 1
            size = round(t["size"] * 2) / 2
            sizes.setdefault(size, (n, t))
            counts["sizes"][f"{size:g} pt"] += 1
            if not slides and t.get("level"):
                current = t["level"]
                if level and current > level + 1:
                    yield n, "headings", t, current, level + 1
                level = current
        if not slides:
            for title, old, new in titles:
                line = next((t for t in lines if title and title in plain(t["text"])), None)
                if line:
                    yield n, "headings", line, new, old+1
        # Only use repeated text edges. Short last lines do not define a right margin.
        # A centred interlude between mirrored pages is a third layout. Classify
        # by the body column, never by the outermost caption or page footer.
        body = [t for t in lines if .12 <= t["y"] <= .85] or lines
        centre = median((t["x"] + t["end"]) / 2 for t in body)
        column_side = "left" if centre < .4 else "right" if centre > .6 else "center"
        for edge in ("x", "end"):
            anchors = sorted(lines, key=lambda t: t[edge], reverse=edge == "end")
            a = anchors[0]
            if len({round(t["y"], 2) for t in anchors if abs(t[edge]-a[edge]) < .012}) < 2:
                continue
            value = a[edge]
            # Compare repeated edges within the same column. A switch to the other
            # half of the page or a new column is a layout choice.
            key = (edge, column_side if slides else None, value >= .5)
            column = margins.setdefault(key, [])
            # Use the same precision for the comparison and the evidence. PDF
            # coordinates can put a nominal 1.5% offset just over the limit.
            delta = round(min((abs(value - ref) for ref in column), default=1), 4)
            if delta >= .20:
                column.append(value)
            elif delta > DESIGN_LIMITS["margin"]:
                yield n, "margins", a, f"{delta:.2%}", f"{DESIGN_LIMITS['margin']:.1%}"
        if slides:
            symbols = r"[★✓✔◆✦⚡☀🌀-🫿]"
            icons = list(info.get("icons", []))
            icons.extend((t["x"],t["y"]) for t in lines if re.fullmatch(symbols, t["text"].strip()))
            for line in lines:
                if not re.match(r"^[•●▪‣◦·]", line["text"].strip()):
                    continue
                if any(abs(y-line["y"]) <= .035 and abs(x-line["x"]) <= .09
                       for x, y in icons) or re.match(r"^[•●▪‣◦·]\s*"+symbols, line["text"]):
                    yield n, "icons", line, 1, 0
            # Use line starts, ignoring varying lengths and splits into font runs.
            anchors = {}
            for t in lines:
                row = round(t["y"], 2)
                anchors[row] = min(t["x"], anchors.get(row, 1))
            shape = sorted(anchors.items())
            same = previous and n == last+1 and len(shape) == len(previous) and all(
                max(abs(y-v), abs(x-u)) <= DESIGN_LIMITS["tolerance"]
                for (y, x), (v, u) in zip(shape, previous, strict=True))
            streak = streak+1 if same else 1
            if len(shape) >= 2 and streak == DESIGN_LIMITS["repeats"]:
                yield n, "layouts", lines[0], streak, DESIGN_LIMITS["repeats"]-1
            previous, last = shape, n
    for kind, values in [("fonts", families), ("sizes", sizes)]:
        limit = DESIGN_LIMITS[kind]
        if len(values) > limit:
            n, t = list(values.values())[limit]
            yield n, kind, {**t, "values": [k for k, _ in counts[kind].most_common(4)]}, len(values), limit
