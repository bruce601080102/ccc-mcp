"""Report possible text collisions from PPTX source without modifying or rendering it."""

import json
import re
import sys
import unicodedata
import zipfile
from itertools import combinations
from xml.etree import ElementTree as ET


def line_label_risk(chart):
    """Default/centred data labels can sit on the line. Only a render proves overlap."""
    for line in chart.findall(".//{*}lineChart"):
        for labels in line.findall(".//{*}dLbls"):
            visible = labels.find("{*}showVal")
            if visible is None or visible.get("val", "1") not in {"1", "true"}:
                continue
            pos = labels.find("{*}dLblPos")
            if pos is None or pos.get("val") == "ctr":
                return True
    return False


def repeated_fact(shape):
    """Compare neighbouring paragraphs in one text box, never labels across cards or table rows."""
    last = ""
    for paragraph in shape.findall("./{*}txBody/{*}p"):
        line = "".join(t.text or "" for t in paragraph.iterfind(".//{*}t")).strip()
        key = re.sub(r"\s+", "", unicodedata.normalize("NFKC", line)).rstrip("。.")
        # 每期 10 堂 and 每期共 10 堂課 express the same duration.
        key = re.sub(r"^(每期|每週|每月|全期)(?:共|共有|有)?(\d+)堂課?$", r"\1\2堂", key)
        if len(key) >= 5 and key == last:
            return line
        last = key


def wrap_risks(doc):
    """Estimate single-line collisions and stranded punctuation, without asserting a render."""
    for sp in doc.findall("./{*}cSld/{*}spTree/{*}sp"):
        body = sp.find("./{*}txBody/{*}bodyPr")
        size = sp.find("./{*}spPr/{*}xfrm/{*}ext")
        label = sp.find("./{*}nvSpPr/{*}cNvPr")
        if body is None or size is None or label is None or body.get("wrap") == "none":
            continue
        paras = sp.findall("./{*}txBody/{*}p")
        if body.find("{*}normAutofit") is not None:
            continue
        try:
            width = (int(size.get("cx")) - int(body.get("lIns", 91440)) - int(body.get("rIns", 91440))) / 12700
            height = (int(size.get("cy")) - int(body.get("tIns", 45720)) - int(body.get("bIns", 45720))) / 12700
            number = int(label.get("id"))
            for para in paras:
                if para.find("{*}br") is not None:
                    continue
                advance = largest = 0
                for run in para.findall("{*}r"):
                    prop = run.find("{*}rPr")
                    if prop is None or not prop.get("sz"):
                        advance = 0
                        break
                    points = int(prop.get("sz")) / 100
                    largest = max(largest, points)
                    for char in run.findtext("{*}t", ""):
                        if not unicodedata.combining(char):
                            advance += points * (1 if unicodedata.east_asian_width(char) in "WF"
                                                 else .3 if char.isspace() else .6)
                if width <= 0 or height <= 0 or advance <= width:
                    continue
                risk = {"shape_id": number, "available_pt": round(width), "estimated_pt": round(advance)}
                if len(paras) == 1 and height < 2 * largest:
                    yield risk
                    break
                # Do not treat normal multiline paragraphs as short captions.
                # A CJK line may strand a word, or both a bracket and a full stop.
                text = "".join(t.text or "" for t in para.iterfind(".//{*}t")).rstrip()
                closing = re.search(r"[。！？，、：；）】」』》)]{1,2}$", text)
                if closing and round(advance - width, 2) <= len(closing[0]) * largest:
                    yield {**risk, "possible_orphan": True}
                    break
                # A date with spaces and digits can make a short headline longer
                # than 18 code points. Use the measured width in ems instead.
                if (advance - width <= largest and advance <= 18 * largest
                        and re.search(r"[一-龥]{4,}$", text)):
                    yield {**risk, "possible_orphan": True}
                    break
        except (TypeError, ValueError, OverflowError):
            continue


def _luminance(node):
    color = node.find("./{*}solidFill/{*}srgbClr") if node is not None else None
    if color is None or len(color) or not re.fullmatch("[a-fA-F0-9]{6}", color.get("val", "")):
        return None  # alpha, transforms, inherited and theme colors require the render
    channels = (v / 255 for v in bytes.fromhex(color.get("val")))
    linear = (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in channels)
    return sum(a * b for a, b in zip(linear, (.2126, .7152, .0722)))


def contrast_risks(doc):
    """Check explicit solid colors during authoring. Defer ambiguous layers to the reader."""
    background = _luminance(doc.find("./{*}cSld/{*}bg/{*}bgPr"))
    layers = []
    for shape in doc.findall("./{*}cSld/{*}spTree/*"):
        if shape.tag.split("}")[-1] in ("nvGrpSpPr", "grpSpPr"):
            continue
        # Drawing groups use a separate, slide-relative transform. Defer text
        # touching the artwork, but keep the known background elsewhere.
        if shape.tag.split("}")[-1] == "grpSp" and shape.find(".//{*}xfrm[@rot]") is None:
            bounds = shape_bounds(shape, properties="grpSpPr")
            if bounds and bounds[2] > bounds[0] and bounds[3] > bounds[1]:
                layers.append((bounds, None))
                continue
        props = shape.find("{*}spPr")
        rect = shape_bounds(shape)
        if props is None or rect is None or shape.find(".//{*}xfrm[@rot]") is not None:
            # Unknown stacking order or coverage invalidates earlier backgrounds.
            background = None
            layers.clear()
            continue
        bg = _luminance(props)
        if props.find("{*}noFill") is not None:
            x, y, end, base = rect
            bg = background
            for (lft, top, right, bottom), paint in reversed(layers):
                if end > lft and x < right and base > top and y < bottom:
                    bg = paint if lft <= x and top <= y and right >= end and bottom >= base else None
                    break
        else:
            # Resolve only an opaque, flat rectangle fully behind the text.
            flat = (props.find('./{*}prstGeom[@prst="rect"]') is not None
                    and shape.find('.//{*}t') is None and shape.tag.split("}")[-1] == "sp")
            layers.append((rect, bg if flat else None))
        label = shape.find("./{*}nvSpPr/{*}cNvPr")
        if bg is None or label is None:
            continue
        for run in shape.findall("./{*}txBody/{*}p/{*}r"):
            style = run.find("{*}rPr")
            fg = _luminance(style)
            if fg is None or not (run.findtext("{*}t") or "").strip() or not style.get("sz"):
                continue
            limit = 3 if int(style.get("sz")) >= (1400 if style.get("b") in ("1", "true") else 1800) else 4.5
            ratio = (max(fg, bg) + .05) / (min(fg, bg) + .05)
            if ratio < limit:
                yield {"shape_id": int(label.get("id")), "ratio": round(ratio, 3), "minimum": limit}
                break


def artwork_hint(doc, canvas=None, *, material=False):
    """An inspection hint for requested illustrations, never a pass/fail decision."""
    parts = 0
    primitives = {}
    for sp in doc.iterfind(".//{*}sp"):
        if any((t.text or "").strip() for t in sp.iterfind(".//{*}t")):
            continue
        if canvas and (rect := shape_bounds(sp)):
            w, h = canvas
            x, y, right, bottom = rect
            # A row of ornamental edge marks and the background can otherwise
            # outnumber all the parts of the actual subject.
            if (bottom <= .10 * h or y >= .90 * h or right <= .06 * w or x >= .94 * w
                    or (right - x >= .95 * w and bottom - y >= .95 * h)):
                continue
            preset = sp.find("./{*}spPr/{*}prstGeom")
            if (preset is not None and preset.get("prst") in {"rect", "roundRect"}
                    and right - x >= .8 * w and bottom - y >= .35 * h):
                continue  # Large nested panels can surround a paragraph without depicting anything.
        parts += 1
        preset = sp.find("./{*}spPr/{*}prstGeom")
        if preset is not None and preset.get("prst") in {
                "rect", "roundRect", "ellipse", "leftArrow", "rightArrow", "triangle", "line"}:
            kind = preset.get("prst")
            primitives[kind] = primitives.get(kind, 0) + 1
        elif (path := sp.find("./{*}spPr/{*}custGeom/{*}pathLst")) is not None:
            if (len(path.findall(".//{*}pt")) <= 4 and path.find(".//{*}cubicBezTo") is None
                    and path.find(".//{*}quadBezTo") is None):
                primitives["polygon"] = primitives.get("polygon", 0) + 1
    if doc.find(".//{*}pic") is not None:
        return
    if material and parts and parts == sum(primitives.values()):
        return {"unlabelled_shapes": parts, "basic_shapes_only": True, "primitive_counts": primitives,
                "inspect": "Check the requested medium on the main subject at reading size. Even many flat "
                           "primitives can look like a placeholder. If the material is missing, build the "
                           "subject with distinctive contours, tonal variation and marks following its form. "
                           "Do not add noise over labels or obscure meaningful geometry. Keep deliberate stylization."}
    if 2 <= parts == sum(primitives.values()) and parts < 12:
        return {"unlabelled_shapes": parts, "basic_shapes_only": True, "primitive_counts": primitives,
                "inspect": "Only simple polygons, arrows or ellipses. Can the requested subject be identified "
                           "without its label? If absent, replace the decoration with an original close-up "
                           "showing how the subject works. Preserve intentional minimalism."}
    if parts < 2 and doc.find(".//{*}custGeom") is None:
        return {"unlabelled_shapes": parts,
                "inspect": "Look past borders and backgrounds. If the subject is absent, draw its recognizable "
                           "parts working together in the main area. A lone basic shape needs context."}


def shape_bounds(shape, *, properties="spPr"):
    prefix = "./{*}" + properties + "/{*}xfrm/"
    pos = shape.find(prefix + "{*}off")
    size = shape.find(prefix + "{*}ext")
    if pos is None or size is None:
        return None
    x, y = int(pos.get("x")), int(pos.get("y"))
    return x, y, x + int(size.get("cx")), y + int(size.get("cy"))


def _line_centres(shape, bounds):
    """Conservative ink samples for simple horizontal single-line text, in slide EMU."""
    body = shape.find("./{*}txBody/{*}bodyPr")
    lines = shape.findall("./{*}txBody/{*}p")
    if (body is None or len(lines) != 1 or body.get("vert", "horz") != "horz"
            or body.find("{*}normAutofit") is not None or lines[0].find("{*}br") is not None):
        return
    line = lines[0]
    paragraph = line.find("{*}pPr")
    align = paragraph.get("algn", "l") if paragraph is not None else "l"
    if align not in ("l", "ctr", "r") or body.get("anchor", "t") not in ("t", "ctr", "b"):
        return
    x, y, right, bottom = bounds
    x += int(body.get("lIns", 91440))
    y += int(body.get("tIns", 45720))
    right -= int(body.get("rIns", 91440))
    bottom -= int(body.get("bIns", 45720))
    samples = []
    advance = height = 0
    for run in line.findall("{*}r"):
        prop = run.find("{*}rPr")
        if prop is None or not prop.get("sz") or prop.get("spc", "0") != "0":
            return
        em = int(prop.get("sz")) * 127
        height = max(height, em)
        for char in run.findtext("{*}t", ""):
            if unicodedata.combining(char):
                continue
            size = em * (1 if unicodedata.east_asian_width(char) in "WF" else .3 if char.isspace() else .55)
            if not char.isspace():
                samples.append(advance + size / 2)
            advance += size
            if x + advance > right or len(samples) > 120:
                return
    if height <= 0 or bottom - y < height:
        return
    x += (right - x - advance) * {"l": 0, "ctr": .5, "r": 1}[align]
    cy = {"t": y + .65 * height, "b": bottom - .55 * height, "ctr": (y + bottom) / 2}[body.get("anchor", "t")]
    for sample in samples:
        for dy in (-.22, 0, .22):
            yield x + sample, cy + dy * height


def divider_risks(doc):
    """Long thin rules can strike through a caption even when drawn behind a transparent text box."""
    rules, labels = [], []
    for shape in doc.findall("./{*}cSld/{*}spTree/{*}sp"):
        meta = shape.find("./{*}nvSpPr/{*}cNvPr")
        rect = shape_bounds(shape)
        if (not rect or meta is None or not meta.get("id") or meta.get("hidden") in ("1", "true")
                or shape.find("./{*}spPr/{*}xfrm[@rot]") is not None):
            continue
        left, top, right, bottom = rect
        number = int(meta.get("id"))
        props = shape.find("{*}spPr")
        if (0 < bottom - top <= 3 * 12700 and right - left >= 40 * 12700
                and props.find("./{*}prstGeom[@prst='rect']") is not None and _luminance(props) is not None):
            rules.append((number, left, (top + bottom) / 2, right))
            continue
        body = shape.find("./{*}txBody/{*}bodyPr")
        run = shape.find("./{*}txBody/{*}p/{*}r")
        if (body is None or body.get("anchor", "t") != "t" or body.get("vert", "horz") != "horz"
                or body.find("{*}normAutofit") is not None or props.find("{*}noFill") is None
                or run is None or not (run.findtext("{*}t") or "").strip()):
            continue
        font = run.find("{*}rPr")
        if font is None or not font.get("sz"):
            continue
        em = int(font.get("sz")) * 127
        y = top + int(body.get("tIns", 45720))
        labels.append((number, left, right, y + .2 * em, y + em))
    for label, left, right, start, end in labels:
        for line, x, y, x2 in rules[:160]:
            if start <= y <= end and min(x2, right) - max(x, left) >= .9 * (right - left) > 0:
                yield {"text_id": label, "rule_id": line}


def foreground_risks(doc):
    """Look for later opaque objects over likely glyphs. Never infer occlusion from empty box space."""
    labels = []
    for shape in doc.findall("./{*}cSld/{*}spTree/{*}sp"):
        meta = shape.find("./{*}nvSpPr/{*}cNvPr")
        bounds = shape_bounds(shape)
        if (meta is None or not meta.get("id") or meta.get("hidden") in ("1", "true") or not bounds
                or shape.find("./{*}spPr/{*}xfrm[@rot]") is not None):
            continue
        number = int(meta.get("id"))
        if shape.find(".//{*}t") is not None:
            points = tuple(_line_centres(shape, bounds))
            if points:
                labels.append((number, bounds, points))
            continue
        props = shape.find("{*}spPr")
        geometry = props.find("{*}prstGeom")
        if geometry is None or geometry.get("prst") not in ("rect", "roundRect", "ellipse") or _luminance(props) is None:
            continue
        x, y, right, bottom = bounds
        if min(right - x, bottom - y) < 6 * 12700:
            continue
        # An inset ellipse also lies inside a rectangle or rounded rectangle.
        for label, (left, top, end, base), points in labels[-160:]:
            if end <= x or base <= y or left >= right or top >= bottom:
                continue
            if any(((2 * px - x - right) / (right - x)) ** 2 +
                   ((2 * py - y - bottom) / (bottom - y)) ** 2 < .80 for px, py in points):
                yield {"text_id": label, "foreground_id": number}


def _panel_shift(doc, panel_id, edges, caption_id):
    """Suggest centering a simple label/value pair. Never edit or resize the slide."""
    left, top, end, base = edges
    pair = []
    inside = False
    for item in doc.findall("./{*}cSld/{*}spTree/*"):
        label = item.find("./{*}nvSpPr/{*}cNvPr")
        if not inside:
            inside = label is not None and label.get("id") == str(panel_id)
            continue
        rect = shape_bounds(item)
        if not rect or item.find(".//{*}xfrm[@rot]") is not None:
            return {}
        x, y, right, bottom = rect
        if right <= left or x >= end or bottom <= top or y >= base:
            continue
        if (label is None or not left < x < right < end or y <= top or bottom <= y
                or item.find("./{*}spPr/{*}noFill") is None or item.find(".//{*}t") is None):
            return {}
        pair.append((y, bottom, int(label.get("id"))))
        if len(pair) > 2:
            return {}
    if len(pair) != 2:
        return {}
    (start, mid, first), (second, bottom, last) = sorted(pair)
    if last != caption_id or mid > second or start - top - (bottom - base) < 8 * 12700:
        return {}
    return {"move_together": [first, last], "up_pt": round((start - top + bottom - base) / 25400, 2)}


def panel_risks(doc):
    """Advisory only: deliberate bleed across a card can also be a design choice."""
    panels = []
    for sp in doc.findall("./{*}cSld/{*}spTree/{*}sp"):
        rect = shape_bounds(sp)
        geometry = sp.find("./{*}spPr/{*}prstGeom")
        label = sp.find("./{*}nvSpPr/{*}cNvPr")
        if not rect or geometry is None or label is None or sp.find(".//{*}xfrm[@rot]") is not None:
            continue
        x, y, right, bottom = rect
        number = int(label.get("id"))
        for parent, (left, top, end, base) in reversed(panels):
            # An illustration outside the panel can just graze its edge.
            # Distinguish it from a caption hanging out of the panel.
            if (left < x < right < end and top < y < base < bottom
                    and 2 * 12700 < base - y < (bottom - y) * .15
                    and sp.find("./{*}spPr/{*}solidFill") is not None
                    and sp.find(".//{*}t") is None):
                yield {"shape_id": number, "panel_id": parent, "overlap_pt": round((base - y) / 12700, 1)}
                break
            # Objects beginning inside a large round panel and extending
            # below its lower edge, e.g. a caption with room for only half a line.
            if (left < x < right < end and top < y < base < bottom and base - y >= (bottom - y) * .4
                    and bottom - base > 3 * 12700 and bottom - y < .6 * (base - top)):
                shift = _panel_shift(doc, parent, (left, top, end, base), number)
                yield {"shape_id": number, "panel_id": parent, "below_pt": round((bottom - base) / 12700), **shift}
                break
        if (geometry.get("prst") == "roundRect" and sp.find("./{*}spPr/{*}solidFill") is not None
                and bottom - y >= 72 * 12700 and right - x >= 72 * 12700 and sp.find(".//{*}t") is None):
            panels.append((number, rect))


def has_repeated_columns(doc):
    """Only a flag goes to the reviewer, never the slide text."""
    boxes = []
    for shape in doc.findall("./{*}cSld/{*}spTree/{*}sp"):
        label = "".join(n.text or "" for n in shape.iterfind(".//{*}t")).strip()
        if label and (rect := shape_bounds(shape)):
            boxes.append((*rect, label))
    return any(repeated_columns(boxes))


def repeated_columns(boxes):
    """Flag duplicated columns of copy, not a lone repeated label or a row of equal numbers."""
    columns = {}
    for x, y, end, _, label in boxes:
        columns.setdefault(x, []).append((y, end - x, " ".join(label.split())))
    seen = {}
    reported = set()
    for x, lines in sorted(columns.items()):
        if len(lines) < 2 or not all(any(c.isalpha() for c in text) for _, _, text in lines):
            continue
        signature = tuple(sorted(lines))
        if len({text for _, _, text in signature}) < 2 or sum(len(t) for _, _, t in signature) < 8:
            continue
        first = seen.setdefault(signature, x)
        if signature not in reported and first + max(width for _, width, _ in lines) <= x:
            reported.add(signature)
            yield [text for _, _, text in signature]


def suspect_boxes(path):
    """Inspect top-level editable boxes. Rendered pages are still needed for charts and groups."""
    with zipfile.ZipFile(path) as book:
        size = ET.fromstring(book.read("ppt/presentation.xml")).find("{*}sldSz")
        width, height = int(size.get("cx")), int(size.get("cy"))
        for name in book.namelist():
            if not re.fullmatch(r"ppt/slides/slide[0-9]+\.xml", name):
                continue
            boxes = []
            for shape in ET.fromstring(book.read(name)).findall("./{*}cSld/{*}spTree/{*}sp"):
                label = "".join(n.text or "" for n in shape.iterfind(".//{*}t")).strip()
                if repeated := repeated_fact(shape):
                    yield dict(page=name, repeated_text=repeated)
                rect = shape_bounds(shape)
                if rect is None:
                    continue
                x, y, right, bottom = rect
                if not label:
                    # A panel drawn later in the XML can hide a title even if text boxes never touch.
                    if shape.find("./{*}spPr/{*}solidFill") is not None:
                        for left, top, end, base, text in boxes:
                            if min(right, end) > max(left, x) and min(bottom, base) > max(top, y):
                                yield dict(page=name, possible_overlay=text)
                    continue
                if x < 0 or y < 0 or right > width or bottom > height:
                    yield dict(page=name, outside=label)
                boxes.append((x, y, right, bottom, label))
            for column in repeated_columns(boxes):
                yield dict(page=name, repeated_column=column)
            for a, b in combinations(boxes, 2):
                dx = min(a[2], b[2]) - max(a[0], b[0])
                dy = min(a[3], b[3]) - max(a[1], b[1])
                if dx > 0 and dy > 0:
                    yield dict(page=name, pair=[a[4], b[4]], overlap_pt=[round(n / 12700, 2) for n in (dx, dy)])


if __name__ == "__main__":
    material = sys.argv[2:] == ["--artwork", "--material"]
    check_art = material or sys.argv[2:] == ["--artwork"]
    if len(sys.argv) != 2 and not check_art:
        sys.exit("Usage: python -I slide_geometry.py FILE.pptx [--artwork [--material]]")
    try:
        result = list(suspect_boxes(sys.argv[1]))
        with zipfile.ZipFile(sys.argv[1]) as book:
            size = ET.fromstring(book.read("ppt/presentation.xml")).find("{*}sldSz")
            canvas = (int(size.get("cx")), int(size.get("cy")))
            for name in book.namelist():
                if re.fullmatch(r"ppt/charts/chart[0-9]+\.xml", name):
                    if line_label_risk(ET.fromstring(book.read(name))):
                        result.append(dict(chart=name, inspect="Check labels against plotted lines. "
                                           "Try above/below positions, or label key points separately."))
                if re.fullmatch(r"ppt/slides/slide[0-9]+\.xml", name):
                    doc = ET.fromstring(book.read(name))
                    result.extend(dict(page=name, check_divider=risk) for risk in divider_risks(doc))
                    result.extend(dict(page=name, check_foreground=risk) for risk in foreground_risks(doc))
                    result.extend(dict(page=name, possible_wrap=risk) for risk in wrap_risks(doc))
                    result.extend(dict(page=name, text_contrast=risk) for risk in contrast_risks(doc))
                    result.extend(dict(page=name, check_panel_edge=risk) for risk in panel_risks(doc))
                    if check_art and (hint := artwork_hint(doc, canvas, material=material)):
                        result.append(dict(page=name, **hint))
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError, AttributeError, TypeError, ValueError):
        sys.exit("Could not inspect the deck. Check the file path and PPTX structure.")
    print(json.dumps(result, indent=2))
