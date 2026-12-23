"""Deterministic checks. Keep references to evidence, never expose extracted content to a model."""

import itertools
import posixpath
import re
import unicodedata
import zipfile
from collections import defaultdict
from xml.etree import ElementTree as ET

from .slide_geometry import suspect_boxes


def expected_result(item):
    """Provide a concrete next step even when the reader gives no suggestion."""
    text = item["observed"]
    if missing := re.search(r"漏掉了上一列的 ([A-Z]+\d+)", text):
        return f"把合計範圍改成包含 {missing[1]}。"
    if "步驟" in text and re.search("跳|缺|漏|不連續", text):
        return "補上缺少的步驟，或把編號改成連續。"
    if "欄寬" in text or "###" in text:
        return "加寬這一欄，讓內容完整顯示。"
    if "公式用到空白" in text:
        return "補上缺少的數字，或讓公式引用正確的儲存格。"
    if "這個結果無法使用" in text or "#DIV/0!" in text:
        return "修正公式，讓結果顯示數字。"
    if "方框或問號" in text:
        return "換成能完整顯示這些字的字型。"
    if "標題從第" in text:
        return "依序安排標題層級，讓讀者看得出段落關係。"
    layout = item.get("layout")
    if layout == "clip":
        if "按鈕" in item.get("title", ""):
            return "把按鈕完整放回頁面內，讓按鈕上的字都看得見。"
        if "遮住" in text or "重疊" in text:
            return "移開互相遮住的內容，讓兩邊都能完整看見。"
        if "文字" in text or "文字" in item.get("title", ""):
            return "把文字完整放回頁面內，讓讀者看得到整句話。"
        if "圖片" in text:
            return "把圖片完整放回頁面內。"
        return "把這項內容完整放回頁面內，讓它不被遮住。"
    if layout == "size":
        if "投影" in text:
            return "把字放大到至少 14 點，投影時也能看清楚。"
        return "把字放大，讓讀者看得清楚。"
    if layout == "contrast":
        return "拉開文字和背景的明暗差別，讓字更清楚。"
    if "單位" in text:
        return "在圖表標明數字的單位。"
    if re.search("名詞|解釋|縮寫", text):
        return "第一次提到這個名詞時，用白話說明它的意思。"
    if re.search("不一致|矛盾", text):
        return "核對原始資料，讓同一個數字在各頁都一致。"
    return "在這裡補上必要的說明，讓讀者能照著完成操作。"


def sample(total, limit=30):
    if total <= limit:
        return list(range(1, total + 1))
    if limit < 30:
        return [1 + round(i * (total - 1) / max(limit - 1, 1)) for i in range(limit)]
    return [
        *range(1, 11),
        *(10 + round(k * (total - 14) / 16) for k in range(1, 16)),
        *range(total - 4, total + 1),
    ]


def ranges(numbers):
    parts = []
    for _, group in itertools.groupby(enumerate(numbers), lambda v: v[1] - v[0]):
        values = [v for _, v in group]
        parts.append(str(values[0]) if len(values) == 1 else f"{values[0]}–{values[-1]}")
    return "、".join(parts)


def plain(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


def location(x, y):
    horizontal = "左側" if x < 1 / 3 else "右側" if x > 2 / 3 else ""
    vertical = "上方" if y < 1 / 3 else "下方" if y > 2 / 3 else ""
    return horizontal + vertical or "中間"


def text_location(line):
    left, top, right, bottom = box(line)
    # Use the centre of the visible run. A wide label may start in the
    # middle third while most of its ink lies on the right of the page.
    where = location((max(0, left) + min(1, right)) / 2, (max(0, top) + min(1, bottom)) / 2)
    text = re.sub(r"\s+", " ", line["text"]).strip()
    prefix = re.split(r"[，,。；;]", text, maxsplit=1)[0][:14]
    if not prefix or not re.search(r"[一-鿿a-zA-Z]", prefix):
        return where
    label = prefix + ("…" if len(prefix) < len(text) else "")
    return f"{where}的說明文字「{label}」"


def slides(path):
    with zipfile.ZipFile(path) as z:
        presentation = ET.fromstring(z.read("ppt/presentation.xml"))
        refs = {
            r.get("Id"): posixpath.normpath(posixpath.join("ppt", r.get("Target"))).lstrip("/")
            for r in ET.fromstring(z.read("ppt/_rels/presentation.xml.rels"))
        }
        names = [
            refs[next(v for k, v in s.attrib.items() if k.endswith("}id"))]
            for s in presentation.findall("./{*}sldIdLst/{*}sldId")
        ]
        info = {}
        for number in sample(len(names)):
            doc = ET.fromstring(z.read(names[number - 1]))
            info[number] = {
                "chart": doc.find(".//{*}chart") is not None,
                "geometry": [],
                "source": "".join(t.text or "" for t in doc.iterfind(".//{*}t")),
            }
    for suspect in suspect_boxes(path):
        if suspect["page"] in names:
            number = names.index(suspect["page"]) + 1
            if number in info:
                info[number]["geometry"].append(suspect)
    return len(names), info


def headings(path):
    with zipfile.ZipFile(path) as book:
        doc = ET.fromstring(book.read("word/document.xml"))
    previous = 0
    for p in doc.iterfind(".//{*}p"):
        style = p.find("./{*}pPr/{*}pStyle")
        level = p.find("./{*}pPr/{*}outlineLvl")
        if level is not None:
            n = int(next(iter(level.attrib.values()))) + 1
        elif style is not None and (
            m := re.fullmatch(
                r"(?:Heading|標題|标题)\s*([1-9])", next(iter(style.attrib.values())), re.I
            )
        ):
            n = int(m[1])
        else:
            continue
        if previous and n > previous + 1 and n <= 9:
            yield plain("".join(t.text or "" for t in p.iterfind(".//{*}t"))), previous, n
        previous = n


def sheet_data(path):
    with zipfile.ZipFile(path) as z:
        doc = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        names = {
            r.get("Id"): posixpath.normpath(posixpath.join("xl", r.get("Target"))).lstrip("/")
            for r in rels
        }
        areas = {
            int(r.get("localSheetId")): r.text
            for r in doc.iterfind(".//{*}definedName")
            if r.get("name") == "_xlnm.Print_Area" and r.get("localSheetId", "").isdigit()
        }
        result = []
        for i, s in enumerate(doc.findall("./{*}sheets/{*}sheet")):
            if s.get("state", "visible") != "visible":
                continue
            ref = next(v for k, v in s.attrib.items() if k.endswith("}id"))
            result.append(dict(name=s.get("name"), index=i, xml=names[ref], area=areas.get(i)))
        return result


def single_sheet(src, dest, index):
    """Keep hidden dependencies and their formulas. Only the intended tab may print."""
    with zipfile.ZipFile(src) as z, zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as out:
        for name in z.namelist():
            data = z.read(name)
            if name == "xl/workbook.xml":
                doc = ET.fromstring(data)
                for n, s in enumerate(doc.findall("./{*}sheets/{*}sheet")):
                    if n != index:
                        s.set("state", "hidden")
                for view in doc.iterfind(".//{*}workbookView"):
                    view.set("activeTab", str(index))
                    view.set("firstSheet", str(index))
                data = ET.tostring(doc, encoding="utf-8", xml_declaration=True)
            out.writestr(name, data)


def column(key):
    value = 0
    for c in key:
        if not c.isalpha():
            break
        value = value * 26 + ord(c) - 64
    return value


def worksheet(path, sheet):
    with zipfile.ZipFile(path) as z:
        doc = ET.fromstring(z.read(sheet["xml"]))
        strings = []
        if "xl/sharedStrings.xml" in z.namelist():
            strings = ["".join(s.itertext()) for s in ET.fromstring(z.read("xl/sharedStrings.xml"))]
    pane = doc.find(".//{*}pane")
    sheet["frozen"] = pane is not None and pane.get("state", "").startswith("frozen")
    cols = [
        (int(c.get("min")), int(c.get("max")))
        for c in doc.iterfind(".//{*}col")
        if c.get("hidden") in ("1", "true")
    ]
    hidden = set()
    cells = {}
    for row in doc.iterfind(".//{*}row"):
        if row.get("hidden") in ("1", "true"):
            hidden.update(c.get("r") for c in row.findall("{*}c"))
            continue
        for c in row.findall("{*}c"):
            key = c.get("r", "")
            if not key or any(a <= column(key) <= b for a, b in cols):
                continue
            val = c.findtext("{*}v", "") or c.findtext(".//{*}t", "")
            if c.get("t") == "s" and val.isdigit():
                val = strings[int(val)]
            cells[key] = (val, c.findtext("{*}f", ""), c.get("t"))
    sheet["visible"] = cells
    problems = []
    for cell, (val, formula, kind) in cells.items():
        if kind == "e" and val:
            problems.append((cell, f"{cell} 的公式顯示 {val}，這個結果無法使用。"))
        if not formula:
            continue
        formula = formula.upper().replace("$", "")
        if m := re.fullmatch(r"SUM\(([A-Z]+)(\d+):\1(\d+)\)", formula):
            col, start, end = m[1], int(m[2]), int(m[3])
            last = col + str(end + 1)
            row_label = cells.get("A" + str(end + 2), ("",))[0]
            if (
                end >= start
                and cell == col + str(end + 2)
                and cells.get(last, ("",))[0]
                and re.search(r"合計|總計|total", row_label, re.I)
            ):
                problems.append((cell, f"{cell} 的合計只加到 {col}{end}，漏掉了上一列的 {last}。"))
        if re.fullmatch(r"[A-Z0-9.+*/() -]+", formula):
            for ref in re.findall(r"\b[A-Z]{1,3}[1-9]\d*\b", formula):
                if (
                    ref not in hidden
                    and not any(a <= column(ref) <= b for a, b in cols)
                    and not any(cells.get(ref, ("", ""))[:2])
                ):
                    problems.append(
                        (cell, f"{cell} 的公式用到空白的 {ref}，請確認這裡是否應該有數字。")
                    )
                    break
    return problems


def metrics(items):
    """Return pairs of page numbers only. A reader compares the meaning from the images."""
    values = defaultdict(list)
    for page, data in items.items():
        # Keep independent lines separate. Only join adjacent runs when the number
        # itself was split from its label by the PDF text extractor.
        previous = ""
        for item in data["text"]:
            line = plain(item["text"])
            if re.match(r"^[：:]?-?\d", line):
                line = previous + line
            for label, value, unit in re.findall(
                r"([一-鿿a-zA-Z]{2,20})[：:]?(-?[\d,.]+)([%元人萬億]?)", line
            ):
                values[(label[-10:], unit)].append((page, value.replace(",", "")))
            previous = plain(item["text"])
    pairs = set()
    for rows in values.values():
        for (a, v), (b, w) in itertools.combinations(rows[:60], 2):
            if a != b and v != w:
                pairs.add((a, b))
    return sorted(pairs)[:40]


def intentional_blank(data):
    """Require a whole-page match. A note inside real instructions is not a separator."""
    page = "".join(t["text"] for t in data["text"])
    if not page.strip():
        page = data.get("ocr", "")
    label = plain(page).casefold().strip("。.,，!！:：()[]【】–—-「」")
    return not page.strip() or bool(
        re.fullmatch(
            r"(?:本頁|此頁|本页|此页|這一頁|这一页)?(?:刻意|特意|特地|故意|有意)?(?:保留空白|留白|空白|留空)"
            r"|(?:this)?page(?:is|was|hasbeen)?(?:intentionally)?(?:left)?blank|intentionally(?:left)?blank",
            label,
        )
    )


def box(line):
    return [line["x"], line.get("top", line["y"] - 0.015), line["end"], line["y"]]


def page_checks(data, slide=None, titles=(), sheet=None):
    text = data["text"]
    page = plain("".join(t["text"] for t in text))
    if intentional_blank(data):
        return
    missing = re.search(r"[□�]{2,}|[?？]{3,}|[一-鿿]?[□�][一-鿿]", page)
    if missing:
        yield "文字區", "有些字顯示成方框或問號，請確認字型是否齊全。", None
    for bounds in data["images"]:
        # The origin may be on the opposite side from the cropped edge.
        x, y = bounds[:2]
        if len(bounds) == 4:
            right, bottom = bounds[2:]
            x = 0 if x < 0 else 1 if right > 1 else (x + right) / 2
            y = 0 if y < 0 else 1 if bottom > 1 else (y + bottom) / 2
        yield location(x, y), "圖片超出頁面邊界，部分內容看不到。", bounds
    for name, old, new in titles:
        if name and name in page:
            yield (
                "標題「" + name[:16] + "」",
                f"標題從第 {old} 層跳到第 {new} 層，讀者難以辨認段落關係。",
                None,
            )
    if sheet is not None and re.search(r"#{3,}", page):
        # Printed headers let us associate the marks with a source column, even
        # when Excel right-aligns the values and the cells themselves aren't errors.
        labels = {
            plain(value): re.sub(r"\d+", "", cell)
            for cell, (value, _, _) in sheet.get("visible", {}).items()
            if value
        }
        headers = [t for t in text if plain(t["text"]) in labels]
        positions = {}
        for t in text:
            if "###" not in t["text"]:
                continue
            left = [
                h
                for h in headers
                if h["y"] < t["y"]
                and h["x"] <= t["x"] + 0.005
                and t["x"] - h.get("end", h["x"]) < 0.055
                and not h["text"].isnumeric()
            ]
            pos = text_location(t)
            if left:
                heading = max(left, key=lambda h: h["x"])["text"]
                pos = f"{labels[plain(heading)]} 欄「{heading}」"
            positions[pos] = None
        for position in positions or ["表格內"]:
            yield position, "欄寬不夠，數字或日期只顯示成一排 #。", None
    if slide:
        for g in slide["geometry"]:
            if "outside" in g:
                original = plain(g["outside"])
                label = original[:12]
                match = next((t for t in text if label[:4] in plain(t["text"])), None)
                # A text box can extend beyond the slide while its text still fits.
                # Compare the actual printed run to the source, not the shortened card label.
                if original and original in page and match and 0 <= match["x"] < match["end"] <= 1:
                    continue
                yield (
                    text_location(match) if match else "文字框",
                    f"「{label}…」的文字框超出頁面，內容可能被切掉。",
                    box(match) if match else None,
                )
            if g.get("possible_overlay") and plain(g["possible_overlay"]) not in page:
                yield "文字框", f"「{g['possible_overlay'][:14]}」可能被後面的圖形遮住了。", None
            if g.get("pair"):
                # Bounding boxes alone overlap on perfectly legible, dense slides.
                boxes = [
                    next((t for t in text if plain(s)[:6] in plain(t["text"])), None)
                    for s in g["pair"]
                ]
                a, b = boxes
                if (
                    a
                    and b
                    and a != b
                    and abs(a["y"] - b["y"]) < 0.016
                    and min(a["end"], b["end"]) - max(a["x"], b["x"]) > 0.01
                ):
                    yield text_location(a), "兩段文字互相遮住，讀者很難看清楚。", box(a)
    seen = set()
    for t in text:
        s = unicodedata.normalize("NFKC", t["text"].strip())
        pos = text_location(t)
        if (
            not slide
            and t["upright"]
            and (t["end"] > 1.004 or t["x"] < -0.004 or not -0.004 <= t["y"] <= 1.004)
        ):
            if "cut" not in seen:
                yield pos, f"「{s[:12]}」超出頁面邊界，部分文字看不到。", box(t)
                seen.add("cut")
        if slide and 0 < t["size"] < 14 and len(s) >= 6 and "size" not in seen:
            yield (
                pos,
                f"「{s[:14]}」約 {t['size']:.1f} 點，投影時不容易讀，建議至少 14 點。",
                box(t),
            )
            seen.add("size")
        if t["ratio"] and t["ratio"] < (3 if t["size"] >= 18 else 4.5) and "light" not in seen:
            yield (
                pos,
                f"「{s[:14]}」與背景太接近，對比約 {t['ratio']:.1f}:1，不容易看清楚。",
                box(t),
            )
            seen.add("light")
