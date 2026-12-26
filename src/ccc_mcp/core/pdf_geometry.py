"""Read-only source hints for PDF makers using pypdf. No rendering or acceptance claims."""
import json
import sys
from bisect import bisect_right


def _point(matrix, x, y):
    a, b, c, d, e, f = map(float, matrix)
    return a * float(x) + c * float(y) + e, b * float(x) + d * float(y) + f


def inspect_page(page):
    """Flag long stroked rules intersecting the first glyph of horizontal text.

    The conservative start-point test needs no guessed string widths. A split
    glyph run can repeat the same origin, so group hits by rule and baseline.
    """
    starts, rules, path = [], [], []
    current = None
    rows = {}

    def text(value, cm, tm, font, size):
        if not value.strip() or cm[1] or cm[2] or tm[1] or tm[2]:
            return
        x, y = _point(cm, tm[4], tm[5])
        height = float(size) * float(cm[3]) * float(tm[3])
        if height > 0:
            starts.append((x, y, height))
            # Font switching may split one line into many runs. Never flag punctuation
            # fragments when any text shares their baseline.
            row = round(y, 1)
            if all(c in "。，、？；：！）》」』】！,.;:!?)" for c in value.strip()):
                rows.setdefault(row, True)
            else:
                rows[row] = False

    def draw(op, args, cm, tm):
        nonlocal current
        if op in (b"m", b"l"):
            point = _point(cm, *args)
            if op == b"l" and current and abs(point[1] - current[1]) < 0.1:
                path.append((point[1], min(point[0], current[0]), max(point[0], current[0])))
            current = point
        elif op in (b"re", b"c", b"v", b"y", b"h"):
            current = None
        elif op in (b"S", b"s", b"B", b"B*", b"b", b"b*", b"n", b"f", b"F", b"f*"):
            if op in (b"S", b"s", b"B", b"B*", b"b", b"b*"):
                rules.extend(path)
            path.clear()
            current = None

    page.extract_text(visitor_text=text, visitor_operand_before=draw)
    rules.sort()
    levels = [r[0] for r in rules]
    hits = set()
    for x, y, h in starts:
        for i in range(bisect_right(levels, y + 0.1 * h), len(rules)):
            level, left, right = rules[i]
            if level >= y + 0.75 * h:
                break
            if right - left >= 3 * h and left <= x and x + h / 2 <= right:
                hits.add((round(x, 1), round(y, 1), round(level, 1)))
                if len(hits) >= 20:
                    break
        if len(hits) >= 20:
            break
    return {key: value for key, value in (
        ("crossings_x_baseline_rule_y", sorted(hits)),
        ("punctuation_only_y", [y for y, alone in rows.items() if alone][:20]),
    ) if value}


if __name__ == "__main__":
    from pypdf import PdfReader

    pages = PdfReader(sys.argv[1]).pages
    print(json.dumps({"pages": len(pages), "possible_issues": {
        n: hits for n, page in enumerate(pages, 1) if (hits := inspect_page(page))}}))
