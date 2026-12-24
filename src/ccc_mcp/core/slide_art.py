"""Optional standalone drawing primitive for PPTX authors. No theme or slide template.

Coordinates in the path are absolute, on a 100 x 100 local canvas. Each fill or stroke
is a separate editable shape in the same group. Only the caller saves a deck.
"""
import math
import re

_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_COMMANDS = {"M": ("moveTo", 2), "L": ("lnTo", 2), "C": ("cubicBezTo", 6),
             "Q": ("quadBezTo", 4), "Z": ("close", 0)}
_TOKEN = re.compile(r"[MLCQZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?|[\s,]+|.")


def _parse(path):
    """Accept repeated coordinate sets, but never silently drop unknown commands."""
    tokens = [t for t in _TOKEN.findall(path) if not t[0].isspace() and t[0] != ","]
    if not tokens or tokens[0] != "M":
        raise ValueError("Start each drawing path with M x y")
    i, op, commands = 0, None, []
    while i < len(tokens):
        if tokens[i] in _COMMANDS or tokens[i] == "z":
            op = tokens[i].upper()
            i += 1
        if not op:
            raise ValueError("Expected a path command")
        name, n = _COMMANDS[op]
        values = list(map(float, tokens[i:i+n]))
        if len(values) != n or not all(math.isfinite(v) for v in values):
            raise ValueError(f"Expected {n} finite coordinates after {op}")
        commands.append((name, list(zip(values[::2], values[1::2]))))
        i += n
        if op == "M":
            op = "L"
        elif op == "Z":
            op = None
    return commands


def _geometry(parent, commands, w, h):
    """Use each layer's own bounds so the editor's selection box fits that layer."""
    def add(node, tag, **attrs):
        child = node.makeelement(_NS + tag, {k: str(v) for k, v in attrs.items()})
        node.append(child)
        return child

    xs, ys = zip(*(p for _, points in commands for p in points))
    left, top = min(xs), min(ys)
    width, height = max(1, round((max(xs)-left)*w)), max(1, round((max(ys)-top)*h))
    geom = parent.makeelement(_NS + "custGeom", {})
    for tag in ("avLst", "gdLst", "ahLst", "cxnLst"):
        add(geom, tag)
    add(geom, "rect", l="l", t="t", r="r", b="b")
    path = add(add(geom, "pathLst"), "path", w=width, h=height)
    for name, points in commands:
        cmd = add(path, name)
        for x, y in points:
            add(cmd, "pt", x=round((x-left)*w), y=round((y-top)*h))
    return geom, round(left*w), round(top*h), width, height


def _layer(layer):
    """A two-tuple fills a contour. A third item draws an open stroke in points."""
    if len(layer) not in (2, 3):
        raise ValueError("Use (color, path) or (color, path, stroke_pt)")
    color, path = layer[:2]
    stroke = None
    if len(layer) == 3:
        stroke = float(layer[2])
        if not math.isfinite(stroke) or not 0 < stroke <= 1584:
            raise ValueError("Give a positive stroke width in points")
    return color.lstrip("#").upper(), _parse(path), stroke


def scene(slide, x, y, width, height, layers):
    """Draw a grouped illustration in inches, with editable fills and strokes."""
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Inches, Pt

    if width <= 0 or height <= 0 or not layers:
        raise ValueError("Give the illustration an area and at least one layer")
    artwork = []
    for layer in layers:
        color, commands, stroke = _layer(layer)
        geometry = _geometry(slide._element, commands, Inches(width)/100, Inches(height)/100)
        artwork.append((RGBColor.from_string(color), stroke, *geometry))
    group = slide.shapes.add_group_shape()
    for color, stroke, geom, left, top, w, h in artwork:
        shape = group.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x)+left, Inches(y)+top, w, h)
        props = shape._element.spPr
        props.replace(props.find(_NS + "prstGeom"), geom)
        if stroke is None:
            shape.fill.solid()
            shape.fill.fore_color.rgb = color
            shape.line.fill.background()
        else:
            shape.fill.background()
            shape.line.width = Pt(stroke)
            shape.line.color.rgb = color
        shape.shadow.inherit = False
    return group
