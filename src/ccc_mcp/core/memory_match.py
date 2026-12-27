"""Bounded, local matching inspired by HiBOUSelect (Chatbot-Transfer/simlistsel.py)."""
import re
import unicodedata
from collections import Counter
from difflib import SequenceMatcher
from math import log2

from ..infra.security import credential_findings, redact

_WORD = re.compile(r"[a-z0-9][a-z0-9_.-]{2,}|[一-鿿]{2,}")
_IDENTIFIER = re.compile(r"[a-z][\w.-]*[_.-][a-z0-9_.-]+", re.ASCII)
_SETTING = re.compile(r"^(.{0,60}?\b[A-Za-z][A-Za-z0-9_.-]+)\s*=(?!=)\s*[^=\s，。；,;]+[。.]?$")
_GENERIC = {"修改", "處理", "設定", "需要", "這個", "之前", "功能", "保留", "請問", "專案", "測試", "幫我", "檔案"}


def fold(text):
    return unicodedata.normalize("NFKC", text).lower()


def passages(text):
    """Check before splitting, so no fragment can lose its credential label."""
    if credential_findings(text):
        return
    for line in text.splitlines():
        if not line.strip():
            continue
        line = " ".join(redact(line).split())
        if len(line) <= 240:
            yield line
            continue
        start = 0
        while start < len(line):
            end = start + 240
            if end >= len(line):
                yield line[start:]
                break
            boundary = max(line.rfind(mark, start + 128, end) for mark in "。！？；")
            if boundary >= 0:
                yield line[start:boundary + 1]
                start = boundary + 1
            else:
                yield line[start:end]
                start += 176


def setting(text):
    """Only replace a single explicit assignment with exactly the same scope and key."""
    match = _SETTING.fullmatch(text.strip())
    return match[1].strip() if match else None


def _near(query, text, shared):
    # Slide over both strings using adjacent characters as anchors. A single
    # common bigram is insufficient unless another distinct character matches.
    for word in _WORD.findall(query):
        if word.isascii():
            continue
        for pair in shared - _GENERIC:
            if pair.isascii():
                continue
            for i in (m.start() for m in re.finditer(pair, word[:240])):
                for j in (m.start() for m in re.finditer(pair, text)):
                    for offset in (-2, -1, 0):
                        a, b = i + offset, j + offset
                        if a < 0 or b < 0 or min(len(word) - a, len(text) - b) < 4:
                            continue
                        x, y = word[a:a+4], text[b:b+4]
                        if len(set(x) & set(y)) >= 3 and SequenceMatcher(None, x, y).ratio() >= .75:
                            return True
    return False


def _near_name(a, b):
    # A conservative spelling correction, not a fuzzy alias for a different resource.
    if not 7 <= len(a) <= 100 or abs(len(a) - len(b)) > 1 or a[0] != b[0]:
        return False
    if a.partition(".")[2] != b.partition(".")[2] or re.findall(r"\d+", a) != re.findall(r"\d+", b):
        return False
    if len(a) == len(b):
        diff = [i for i, char in enumerate(a) if char != b[i]]
        if len(diff) == 2 and diff[1] == diff[0] + 1:
            i, j = diff
            return a[i] == b[j] and a[j] == b[i]
        return len(diff) <= 1
    return SequenceMatcher(None, a, b).ratio() >= .9


def matching_passages(records, terms):
    """Cheap candidate filter before scanning for secrets and cutting any excerpts."""
    anchors = terms | {word[:3] for word in terms if word.isascii() and 7 <= len(word) <= 100}
    for kind, source, raw, stamp in records:
        text = fold(raw)
        if any(term in text for term in anchors):
            for part in passages(raw):
                yield kind, source, part, stamp


def rank(request, terms, candidates, tokenize):
    """Candidates are (kind, source, excerpt, timestamp). No model or persistent index."""
    query = fold(request[:2048])
    ids = {s.rstrip(".") for s in _IDENTIFIER.findall(query)}
    keys = {s.lower() for s in re.findall(r"\b[A-Z][A-Z0-9]+(?:_[A-Z0-9]+)+\b", request, re.ASCII)}
    spellings = {word for word in terms if word.isascii() and 7 <= len(word) <= 100}
    pool, counts = [], Counter()
    for kind, source, snippet, stamp in candidates:
        text = fold(snippet)
        if not snippet or snippet in request:
            continue
        tokens = tokenize(text)
        hits = terms & tokens
        names = {s.rstrip(".") for s in _IDENTIFIER.findall(text)}
        exact = ids & names
        if keys and names and not exact and ids <= keys:
            continue  # never autocorrect an environment key
        if ids and names and not exact and not any(_near_name(a, b) for a in ids - keys for b in names):
            continue
        strong = len(hits) >= 2 or any(len(t) >= 4 or (len(terms) == 1 and not t.isascii()) for t in hits)
        if not strong and not (hits and _near(query, text, hits)):
            hits = {a for a in spellings if a not in keys and any(
                b.isascii() and _near_name(a, b) for b in tokens)}
            if not hits:
                continue
        counts.update(hits)
        pool.append((hits, len(exact), strong, stamp, kind, source, snippet))
    # If a query names a known scope explicitly, omit other scopes of the same key.
    scoped = {key.split()[-1] for *_, snippet in pool if (key := setting(snippet))
              and len(key.split()) > 1 and key in request}
    best = {}
    for hits, exact, strong, stamp, kind, source, snippet in pool:
        key = setting(snippet)
        if key and key.split()[-1] in scoped and key not in request:
            continue
        # Common parts discriminate less. Unlike comparing only the first two
        # strings this works independently of candidate order.
        score = sum(1 + log2((1 + len(pool)) / (1 + counts[t])) for t in sorted(hits))
        score += {"decision": 3, "completed": 1, "prior request": -1}.get(kind, -1 if "unverified" in kind else 1)
        key = fold(snippet)
        item = (exact, strong, score, stamp, kind, source, snippet)
        if key not in best or item > best[key]:
            best[key] = item
    return sorted(best.values(), reverse=True)


# Separate the function a person is asking about from names used as example inputs.
_SYMBOL = re.compile(r"(?<![\w.])(?:[a-z_]\w*\.)*([a-z_]\w{2,})(?!\w)(?!\s*[:=])", re.ASCII)
_CALL = re.compile(r"(?<!\w)([a-z_]\w{2,})\s*\([^()\n]{0,100}\)", re.ASCII)


def rule_names(request):
    return set(_SYMBOL.findall(fold(request[:2048]))) - {"the", "and", "for", "not", "with", "from"}


def named_rules(request, candidates, tokenize):
    """Prefer first-hand definitions, then a related rule explicitly grouped with one."""
    names = rule_names(request)
    if not names:
        return []
    direct, links = [], []
    seen = set()
    definitions = {}
    for kind, source, part, stamp in candidates:
        if kind != "prior request" or part in request:
            continue
        text = fold(part)
        calls = set(_CALL.findall(text))
        if not calls:
            continue
        record = (source, part, stamp)
        for symbol in calls:
            definitions.setdefault((source, symbol), record)
        if names & calls:
            if part not in seen:
                direct.append(record)
                seen.add(part)
        elif names & set(_SYMBOL.findall(text)):
            links.append((source, set(_SYMBOL.findall(text)) - calls))
    if not direct:
        return []
    selected = direct[:4]
    vocabulary = {(src, name): tokenize(_CALL.sub("", fold(record[1])))
                  for (src, name), record in definitions.items()}
    frequency = Counter(word for tokens in vocabulary.values() for word in tokens)
    for source, part, _ in direct[:2]:
        if len(selected) >= 4:
            break
        calls = set(_CALL.findall(fold(part))) & names
        joined = next((refs for origin, refs in links if origin == source and calls & refs), set())
        # Shared project vocabulary in the definitions, not common argument names.
        terms = tokenize(_CALL.sub("", fold(part)))
        related = []
        for name in sorted(joined - calls):
            item = definitions.get((source, name))
            if not item or item in selected:
                continue
            common = terms & vocabulary[source, name]
            component = any(name in symbol.split("_") for symbol in calls)
            # Two linked definitions may be the only examples in a new project.
            specific = any(frequency[t] * 2 < len(vocabulary) or
                           (frequency[t] == 2 and len(vocabulary) < 5 and t not in _GENERIC)
                           for t in common)
            if not common or not (component or specific):
                continue
            constants = len(set(re.findall(r"(?<!\w)[0-9]+", item[1], re.ASCII)))
            if constants >= 2 or component:
                related.append(((component, constants), item))
        if related:
            selected.append(max(related)[1])
    return [(1, True, 0, stamp, "prior request", src, txt) for src, txt, stamp in selected]
