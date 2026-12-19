"""Report possible text collisions from PPTX source without modifying or rendering it."""

import json
import re
import sys
import zipfile
from itertools import combinations
from xml.etree import ElementTree as ET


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
                pos = shape.find("./{*}spPr/{*}xfrm/{*}off")
                size = shape.find("./{*}spPr/{*}xfrm/{*}ext")
                if pos is None or size is None:
                    continue
                x, y = int(pos.get("x")), int(pos.get("y"))
                right, bottom = x + int(size.get("cx")), y + int(size.get("cy"))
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
            for a, b in combinations(boxes, 2):
                dx = min(a[2], b[2]) - max(a[0], b[0])
                dy = min(a[3], b[3]) - max(a[1], b[1])
                if dx > 0 and dy > 0:
                    yield dict(page=name, pair=[a[4], b[4]], overlap_pt=[round(n / 12700, 2) for n in (dx, dy)])


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python -I slide_geometry.py FILE.pptx")
    try:
        result = list(suspect_boxes(sys.argv[1]))
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError, AttributeError, TypeError, ValueError):
        sys.exit("Could not inspect the deck. Check the file path and PPTX structure.")
    print(json.dumps(result, indent=2))
