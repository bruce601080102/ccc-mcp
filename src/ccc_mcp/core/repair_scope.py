"""Conservative pre-write checks for one automatic correction, never a general rewrite."""

import re
from difflib import SequenceMatcher
from pathlib import Path

_STYLE = re.compile(r"(<style\b[^>]*>)(.*?)(</style\s*>)", re.S | re.I)
_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
_PROTECTED = re.compile(r"aria-|visually-hidden|sr-only|screen-reader|skip-link|#live\b|clip-path|"
                        r"\b(?:hidden|visibility|display|opacity|className|classList|innerHTML)\b", re.I)
_PROPERTIES = {
    "fonts": r"font-family",
    "sizes": r"font-size",
    "contrast": r"color|background(?:-color)?",
    "colors": r"color|background(?:-color)?|border-color",
    "spacing": r"(?:margin|padding|gap)(?:-[\w-]+)?",
    "alignment": r"(?:margin|padding)(?:-[\w-]+)?|left|right",
    "overflow": r"(?:max-|min-)?width|box-sizing|white-space|overflow-wrap|word-break|padding[\w-]*|flex-wrap",
    "target_size": r"(?:min-)?(?:width|height)|padding[\w-]*|gap",
}


def _style_delta(old, new, measures, hints):
    def mask(match):
        selector, body = match.groups()
        if _PROTECTED.search(selector):
            return match[0]
        permitted = set(h[0] for h in hints)
        for m in measures:
            if all(any(k in re.findall(r"[.#]?[\w-]+", s.split()[-1]) for k in m.get("scope", ()))
                   for s in selector.split(",") if s.strip()):
                permitted.add(m["type"])
        def keep(declaration):
            name, _, value = declaration.partition(":")
            if _PROTECTED.search(value) or re.search(r"url\s*\(|@import", value, re.I):
                return True
            return not any(re.fullmatch(_PROPERTIES.get(k, r"(?!)"),name.strip(),re.I) for k in permitted)
        return selector + "{" + ";".join(d for d in body.split(";") if d.strip() and keep(d)) + "}"
    return _RULE.sub(mask, old) == _RULE.sub(mask, new)


def allows(source, updated, issues, hints):
    """Reject the entire proposal before any file is written if its scope is unclear."""
    measures = [i["measure"] for i in issues if i.get("measure")]
    functional = [i for i in issues if not i.get("measure")]
    for path, old in source.items():
        new = updated[path]
        if old == new:
            continue
        if Path(path).suffix.lower() == ".css":
            if not _style_delta(old, new, measures, hints):
                return False
            continue
        before, after = _STYLE.findall(old), _STYLE.findall(new)
        if len(before) != len(after) or any(not _style_delta(a[1], b[1], measures, hints)
                                            for a, b in zip(before, after)):
            return False
        a, b = (_STYLE.sub(r"\1\3", text) for text in (old, new))
        if a == b:
            continue
        if not functional or re.findall(r"</?[\w:-]+", a) != re.findall(r"</?[\w:-]+", b):
            return False
        # Do not let a behavioural fix retarget existing controls, live regions or layout.
        attrs = r"""(?i)\b(?:class|style|id|role|hidden|aria-[\w-]+)\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)"""
        if re.findall(attrs, a) != re.findall(attrs, b):
            return False
        # Compare individual tags and text runs even on a single minified line.
        # A matching message in a neighbouring element cannot authorize the edit.
        def parts(text):
            return re.findall(r"<[^>]*>|[^<\n]+|<", text)
        left, right = parts(a), parts(b)
        evidence = [str(k[field]) for k in functional for field in ("observed", "expected") if k.get(field)]
        for op, i, j, x, y in SequenceMatcher(None, left, right, autojunk=False).get_opcodes():
            if op == "equal":
                continue
            if j-i != y-x:
                return False
            for previous, current in zip(left[i:j], right[x:y]):
                if _PROTECTED.search(previous + " " + current):
                    return False
                if ("<" in a or Path(path).suffix.lower() in {".js", ".ts", ".mjs"}) and not any(
                        key in previous or key in current for key in evidence):
                    return False
    return True
