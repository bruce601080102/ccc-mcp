"""Progressive disclosure for long, optional local reference manuals."""
import re

# Keep procedures and constraints intact. Only split at real Markdown headings,
# never inside fenced code. Unknown / unstructured guides retain the original text.
_HEADING = re.compile(r"^(#{1,3})\s+(.+)")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_METHOD = re.compile(
    r"\b(?:must|required|critical|mandatory|important|contract|steps?|workflows?|instructions?|boundary|requirements?|standards?|"
    r"verification|safety|security|privacy|checklist|criteria|prerequisites?|how to|rules?|"
    r"non-negotiable|never|warning|constraints?|prohibited|quality|validation)\b|"
    r"必要|必須|必须|檢查|检查|限制|注意|安全|禁止|驗證|验证|流程|步驟|步骤|規則|规则", re.I)


def _sections(body):
    parts = []
    fence = None
    for index, line in enumerate(body.splitlines(keepends=True)):
        if fence:
            if re.fullmatch(r" {0,3}" + fence[0] + "{" + str(len(fence)) + r",}\s*", line):
                fence = None
        elif opening := _FENCE.match(line):
            fence = opening[1]
        elif heading := _HEADING.match(line):
            parts.append((index, len(heading[1]), heading[2].strip()))
    return [] if fence else parts


def reference(guide, request):
    """Keep complete sections plus a lookup index. No model call or filesystem crawl."""
    body = guide["content"]
    if len(body) < 16000 or guide["id"].casefold() in request.casefold():
        return guide
    sections = _sections(body)
    if len(sections) < 4:
        return guide
    lines = body.splitlines(keepends=True)
    kept = ["".join(lines[:sections[0][0]])]
    folded = request.casefold()
    words = set(re.findall(r"[a-z0-9]{4,}", folded)) - {"skill", "skills", "with", "from", "this", "that", "only", "your"}
    selected_level = 0
    deferred = []
    for i, (start, level, title) in enumerate(sections):
        end = sections[i + 1][0] if i + 1 < len(sections) else len(lines)
        text = "".join(lines[start:end])
        terms = re.findall(r"[a-z0-9]{4,}|[\u3400-\u9fff]{2,}", title.casefold())
        if level <= selected_level:
            selected_level = 0
        relevant = any(word in words if word.isascii() else word in folded for word in terms)
        if not selected_level and (_METHOD.search(title) or (i and relevant)):
            selected_level = level
        if i == 0 or selected_level:
            kept.append(text)
        else:
            deferred.append(title)
    if not deferred or len(kept) <= 2:
        return guide
    content = ("Selected sections. Before using an omitted method, read its relevant section and "
               "constraints in SKILL.md under path. Respect the request and existing permissions.\n"
               "Available on demand: " + " | ".join(deferred) + "\n\n" + "".join(kept))
    return dict(guide, content=content, excerpt=True) if len(content) < len(body) else guide
