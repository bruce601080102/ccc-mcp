"""Local design advice. Never mixed with blocking experience findings."""

import hashlib
import json
import os
import re
import zipfile
from collections import Counter
from pathlib import Path

from ..infra.errors import BridgeError
from ..infra.security import redact
from .workspace import DENIED, allowed_path

VERSION = "design-6"
WEB = {
    ".html",
    ".htm",
    ".css",
    ".scss",
    ".jsx",
    ".tsx",
    ".svelte",
    ".vue",
    ".astro",
    ".js",
    ".mjs",
    ".ts",
}
DOCUMENTS = {".pptx", ".docx", ".pdf", ".key", ".pages"}
ORDER = (
    "alignment",
    "margins",
    "spacing",
    "colors",
    "fonts",
    "sizes",
    "headings",
    "layouts",
    "icons",
    "cards",
    "gradient_text",
    "glass",
    "glow",
    "gradient",
    "emoji",
    "hero",
)
METRICS = set(ORDER[:6])
# Compare like with like. A copy edit must not cause a pre-existing style to be reported.
RULES = {
    "spacing": r"(?:margin|padding|(?:row-|column-)?gap)[\w-]*\s*:\s*[^;{}\"']+",
    "alignment": r"(?:left|margin|padding|transform|width|align-items)[\w-]*\s*:\s*[^;{}\"']+",
    "colors": r"(?:color|background|border)[\w-]*\s*:\s*[^;{}\"']+",
    "fonts": r"font(?:-family)?\s*:\s*[^;{}<>]+",
    "sizes": r"font(?:-size)?\s*:\s*[^;{}]+",
    "gradient": r"[\w-]*gradient\([^;{}]+",
    "gradient_text": r"background-clip\s*:\s*text",
    "glow": r"(?:box|text)-shadow\s*:\s*[^;{}]+",
    "glass": r"backdrop-filter\s*:\s*[^;{}]+",
    "emoji": r"[\U0001f300-\U0001faff]",
    "cards": r"<(?:article|div|section|li|svg|img|i|h[234]|p)\b[^>]*>",
    "hero": r"(?:text-align\s*:\s*center|<h1\b[^>]*>)",
}
OFFICE = {
    "fonts": r'(?:typeface|w:ascii|w:eastAsia)="[^"]+"',
    "sizes": r'(?:sz="[\d]+"|<w:sz [^>]+>)',
    "headings": r"<w:(?:pStyle|outlineLvl) [^>]+>",
    "layouts": r"<a:(?:off|ext) [^>]+>",
    "margins": r"<(?:a:off|w:(?:pgMar|ind)) [^>]+>",
    "icons": r"<(?:p:pic|a:buChar|w:drawing)\b",
}


def css_values(text):
    """Record only comparable style values, never page text or unrelated rules."""
    colors = set()
    for v in re.findall(r"#[a-f0-9]{3,8}\b", text.lower()):
        if len(v) in (4, 5):
            v = "#" + "".join(c * 2 for c in v[1:4])
        colors.add(v[:7])
    for rgb in re.findall(r"rgba?\(\s*(\d{1,3})[, ]+\s*(\d{1,3})[, ]+\s*(\d{1,3})", text, re.I):
        colors.add("#" + "".join(f"{int(v):02x}" for v in rgb))
    values = {"colors": colors}
    for kind in ("spacing", "sizes", "fonts"):
        items = set()
        for m in re.finditer(RULES[kind], text, re.I):
            value = m[0].lower().split(":", 1)[1].split(";")[0]
            if kind == "fonts":
                if "font-size" in m[0].lower():
                    continue
                family = (
                    re.sub(r"^.*?\d(?:px|em|rem)(?:/\S+)?\s+", "", value.strip())
                    .split(",")[0]
                    .strip(" '\"")
                )
                if re.fullmatch(r"[\w -]{1,60}", family):
                    items.add(family)
            else:
                items.update(f"{float(x):g}px" for x in re.findall(r"(\d{1,6}(?:\.\d+)?)px", value))
        values[kind] = items
    return {"values_" + k: sorted(value)[:500] for k, value in values.items()}


def signature(path):
    if path.stat().st_size > 4_000_000:
        return None
    if path.suffix.lower() in WEB:
        text = re.sub(r"/\*.*?\*/|<!--.*?-->", "", path.read_text("utf8"), flags=re.S)
        rules = RULES
    elif path.suffix.lower() in {".pptx", ".docx"}:
        with zipfile.ZipFile(path) as z:
            parts = [
                i
                for i in z.infolist()
                if re.fullmatch(r"(?:ppt/slides/slide\d+|word/(document|styles))\.xml", i.filename)
            ]
            if sum(i.file_size for i in parts) > 6_000_000:
                return None
            text = "\n".join(z.read(i).decode("utf8") for i in parts)
        rules = OFFICE
    else:
        # Without a trustworthy before-render, never accuse an existing opaque file.
        return None
    result = css_values(text) if rules is RULES else {}
    for name, pattern in rules.items():
        values = Counter(
            hashlib.sha256(m[0].strip().lower().encode()).hexdigest()[:16]
            for m in re.finditer(pattern, text, re.I)
        )
        if len(values) > 500:
            return None
        result[name] = (
            sorted(f"{k}:{v}" for k, v in values.items())
            if name in {"cards", "icons", "layouts", "glass"}
            else sorted(values)
        )
    return result


def key(project, kind, work):
    return f"design:{project}:{kind}:{work}"


def _unreadable(error):
    raise error


def snapshot(root):
    found = {}
    size = 0
    for folder, dirs, names in os.walk(root, onerror=_unreadable):
        dirs[:] = [
            d
            for d in dirs
            if not d.startswith(".")
            and d not in DENIED
            and d not in {"vendor", "coverage", "__pycache__"}
            and not (Path(folder) / d).is_symlink()
        ]
        for name in names:
            path = Path(folder) / name
            if (
                path.suffix.lower() not in WEB | DOCUMENTS
                or name.startswith(".")
                or path.is_symlink()
            ):
                continue
            rel = path.relative_to(root).as_posix()
            try:
                path = allowed_path(root, rel)
                if not path.is_file():
                    continue
                size += path.stat().st_size
                if len(found) >= 400 or size > 24_000_000:
                    return None
                found[rel] = signature(path)
            except (BridgeError, OSError, ValueError, zipfile.BadZipFile, RuntimeError):
                found[rel] = None
    return found


def capture(conn, project, kind, work, root, request):
    from .visual_delivery import formats

    targets = set(formats(request, root=root))
    if (targets and not targets & {"ui", "word", "pdf", "slides"}) or (
        not targets and kind != "goal"
    ):
        conn.execute("DELETE FROM operator_settings WHERE key=?", (key(project, kind, work),))
        return
    try:
        previous = snapshot(Path(root))
    except OSError:
        previous = None
    conn.execute(
        "INSERT OR REPLACE INTO operator_settings(key,value) VALUES (?,?)",
        (key(project, kind, work), json.dumps(previous)),
    )


def new_rules(before, after):
    if before is None or after is None:
        return set()
    if not before and after:
        return set(ORDER)
    if any(data is None for data in before.values()):
        return set()
    return {
        k
        for k in ORDER
        if {v for data in after.values() if data for v in data.get(k, [])}
        - {v for data in before.values() if data for v in data.get(k, [])}
    }


def eligible(session, document=None):
    try:
        return _eligible(session, document)
    except (OSError, ValueError, BridgeError, zipfile.BadZipFile, RuntimeError):
        # If the pre-delivery evidence is unavailable do not attribute the style to this delivery.
        return set()


def _eligible(session, document):
    row = session.hub.store.one(
        "SELECT value FROM operator_settings WHERE key=?",
        (key(session.project, session.kind, session.work),),
    )
    if not row:
        return set()
    before = json.loads(row["value"])
    if before is None:
        return set()
    if document:
        if document not in before:
            return set(ORDER)
        return new_rules(
            {document: before[document]},
            {document: signature(allowed_path(session.root, document))},
        )
    after = snapshot(session.root)
    if after is None:
        return set()

    def web(files):
        return {n: v for n, v in files.items() if Path(n).suffix.lower() in WEB}

    before, after = web(before), web(after)
    if before:

        def values(snap, kind):
            return {x for data in snap.values() if data for x in data.get("values_" + kind, [])}

        session.design_before = {k: values(before, k) for k in ("colors", "fonts", "sizes", "spacing")}
        session.design_added = {
            k: values(after, k) - values(before, k) for k in ("colors", "fonts", "sizes", "spacing")
        }
    return new_rules(before, after)


def add(report, shot, check, allowed, added=None, before=None):
    kind = check["type"].removeprefix("design_")
    if kind not in allowed or kind not in ORDER:
        return
    check = {**check, "text": redact(check["text"])}
    if check.get("scope") == "page" and added is not None:
        fresh = [v for v in check["values"] if v in added.get(kind, ())]
        if not fresh:
            return
        check["added"] = fresh
        check["values"] = fresh
        if before and len(before.get(kind, ())) > int(check["limit"]):
            check["inconsistent"] = True
    if "targets" in check:
        check["targets"] = [
            {**target, "label": redact(target["label"])} for target in check["targets"]
        ]
    cards = report.setdefault("design", [])
    prior = next(
        (c for c in cards if c["kind"] == kind and c.get("document") == shot.get("document")), None
    )
    if prior:
        if prior["width"] != shot["width"]:
            prior.setdefault("also", {})[str(shot["width"])] = shot["name"]
        if (
            check.get("score", 0) > prior["measure"].get("score", 0)
            and prior["width"] == shot["width"]
        ):
            prior.update(measure=check, shot=shot["name"], flow=shot["flow"])
            cards.sort(key=priority)
        return
    cards.append(
        dict(
            kind=kind,
            measure=check,
            shot=shot["name"],
            flow=shot["flow"],
            width=shot["width"],
            document=shot.get("document"),
            advisory=kind not in METRICS,
        )
    )
    cards.sort(key=priority)
    del cards[3:]


def priority(card):
    measure = card["measure"]
    if "score" in measure:
        return -measure["score"]
    try:
        return -min(50, 10 * float(measure["value"]) / max(0.01, float(measure["limit"])))
    except ValueError:
        return -10


def font_override(source, entry, request, report, added):
    """Undo only a standalone font-only override, never an entire mixed style block."""
    if [h[0] for h in repair_hints(report)] != ["fonts"]:
        return
    html = source.get(entry, "")
    match = re.search(r"(?is)<style>\s*([^<>]+)</style>(?=\s*</head>)", html)
    if not match or html.count(match[0]) != 1 or not re.search(r"</style>\s*$", html[:match.start()], re.I):
        return
    rule = re.compile(r"""(?:h[1-6]|p|a|li|button|label|span|div|body|input)\s*\{\s*font-family\s*:\s*"""
                      r"""(["']?)([\w -]+)\1(?:\s*,\s*(?:sans-serif|serif|monospace|cursive|system-ui))*"""
                      r"""\s*!important\s*;?\s*\}\s*""", re.I)
    css = match[1]
    if rule.sub("", css).strip():
        return
    names = {m[2].strip().lower() for m in rule.finditer(css)}
    if (len(names) < 3 or any(n in request.lower() for n in names)
            or re.search(r"字體|字型|font[- ]?family", request, re.I)
            or (added is not None and not names <= added["fonts"])):
        return
    return {"edits": [{"path": entry, "old": match[0], "new": ""}]}


def repair_hints(report):
    return [
        (
            c["kind"],
            c["measure"].get("added") or c["measure"]["text"],
            c["measure"]["value"],
            c["measure"]["limit"],
        )
        for c in report.get("design", [])
        if not c["advisory"] and not c["document"]
    ]


def document_advice(session, path, name, data, headings):
    from . import reader_layout

    allowed = eligible(session, name)
    if not allowed:
        return
    shots = {s["page"]: s for s in session.report["shots"] if s.get("document") == name}
    slides = path.suffix.lower() in {".pptx", ".key"}
    for page, kind, line, value, limit in reader_layout.design_findings(data, slides, headings):
        x, y = line["x"], line["y"]
        label = line["text"] if len(line["text"]) <= 32 else line["text"][:31].rstrip() + "…"
        side = "left" if x < 0.33 else "right" if x > 0.67 else "center"
        item = dict(
            type="design_" + kind,
            text=label,
            x=round(100 * x),
            y=round(100 * y),
            value=value,
            limit=limit,
            targets=[dict(tag="text", side=side, label=label)],
        )
        if line.get("values"):
            item.update(scope="document", text="", targets=[], values=line["values"])
        add(session.report, shots[page], item, allowed)
