"""Progressive disclosure for long, optional local reference manuals."""
import json
import re

# Keep procedures and constraints intact. Only split at real Markdown headings,
# never inside fenced code. Unknown / unstructured guides retain the original text.
_HEADING = re.compile(r"^(#{1,3})\s+(.+)")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_METHOD = re.compile(
    r"\b(?:must|required|critical|mandatory|important|contract|steps?|workflows?|instructions?|boundary|requirements?|standards?|"
    r"verification|safety|security|privacy|checklist|criteria|prerequisites?|how to|rules?|"
    r"non-negotiable|never|warning|constraints?|prohibited|quality|validation|discipline|compatibility|setup|routing)\b|"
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
    """Map native references or retain whole sections, with no extra model or filesystem calls."""
    body = guide["content"]
    if len(body) < 8000 or guide["id"].casefold() in request.casefold():
        return guide
    sections = _sections(body)
    if len(sections) < 4:
        return guide
    # A manual that requires reading the entire file cannot safely be excerpted.
    # Offer the optional method on demand, never pass fragments off as a guide.
    if (not guide.get("project_reference") and guide.get("path") and len(body) >= 24000
            and re.search(r"read (?:entirely|in full)|完整閱讀|全文閱讀", body[:700], re.I)):
        return dict(id=guide["id"], path=guide["path"], excerpt=True, index_only=True,
                    content="Optional method only. Use native project tools when sufficient. "
                            "If choosing this method read the entire SKILL.md before applying it.")
    # A CLI-native visual handbook is already available on the host. Give
    # the maker a map instead of duplicating its reference tables in every
    # initial prompt. Explicit, project-owned and unstructured guides keep
    # the normal delivery path. Fingerprint the entire original on reuse.
    if "body_line" in guide:
        top = min(level for _, level, _ in sections)
        titles = [f"{guide['body_line'] + start} {title}" for start, level, title in sections
                  if level <= top + 1]
        index = ("Optional local reference. Before applying any method, read its prerequisites, "
                 "required steps and constraints in SKILL.md here. Use these start lines to fetch relevant "
                 "passages together, without rescanning the outline. Respect user scope. Disclose access failures. "
                 "Headings: " + " | ".join(titles))
        if len(titles) >= 2 and len(index) < len(body) // 2:
            return dict(id=guide["id"], path=guide["path"], content=index, excerpt=True, index_only=True)
    lines = body.splitlines(keepends=True)
    kept = ["".join(lines[:sections[0][0]])]
    folded = request.casefold()
    words = set(re.findall(r"[a-z0-9]{4,}", folded)) - {"skill", "skills", "with", "from", "this", "that", "only", "your"}
    selected_level = 0
    example_level = 0
    deferred = []
    for i, (start, level, title) in enumerate(sections):
        end = sections[i + 1][0] if i + 1 < len(sections) else len(lines)
        text = "".join(lines[start:end])
        terms = re.findall(r"[a-z0-9]{4,}|[\u3400-\u9fff]{2,}", title.casefold())
        if level <= selected_level:
            selected_level = 0
        relevant = any(word in words if word.isascii() else word in folded for word in terms)
        # A top-level prerequisite or title is often followed by the *whole*
        # handbook. Keep the section itself without activating every descendant.
        if level <= example_level:
            example_level = 0
        if re.match(r"(?:examples?\b|sample\b|範例|示例)", title, re.I) and not relevant:
            example_level = level
        method = _METHOD.search(title)
        mandatory = re.search(r"\b(?:mandatory|required|must|never|safety|security|prohibited|privacy|"
                              r"non-negotiable)\b|必須|禁止|安全", text, re.I)
        keep = mandatory or (method and not example_level) or (i and relevant)
        container = level == 1 and re.fullmatch(r"prerequisites?|先決條件", title, re.I)
        if keep and not selected_level and not container:
            selected_level = level
        if i == 0 or selected_level or keep:
            kept.append(text)
        else:
            deferred.append(title)
    if not deferred or len(kept) <= 2:
        return guide
    content = ("Selected sections. Before using an omitted method, read its relevant section and "
               "constraints in SKILL.md under path. Respect the request and existing permissions.\n"
               "Available on demand: " + " | ".join(deferred) + "\n\n" + "".join(kept))
    return dict(guide, content=content, excerpt=True) if len(content) < len(body) else guide


def session_guides(row, session):
    """Only reuse guide fingerprints recorded after a successful native session turn."""
    from ..infra.security import digest

    if row:
        try:
            proof = json.loads(row["text"])
            if proof.get("guide_session") == digest(session.encode()) and isinstance(proof.get("guide_keys"), dict):
                return proof["guide_keys"]
        except (ValueError, TypeError, AttributeError):
            pass
    return {}
