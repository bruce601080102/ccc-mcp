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


# Variable quantities often separate the noun from its modifier (每 X / 幾 X).
# Match the unit, not the value. Never search by arbitrary isolated characters.
_UNIT = re.compile(r"(?:每|幾|几|多少|各|(?<![0-9])[0-9]+\s*)([一-鿿])")
_COMMON = {"個", "个", "次", "天", "年", "月", "日", "點", "分", "種", "些", "的", "都", "一"}
_WEAK = _GENERIC | {"我想", "只列", "就好", "就用", "只要", "一個", "兩個", "三個",
                    "多少", "時間", "現在", "今天", "這次", "一下", "要去", "可以", "想要", "要做", "怎樣", "目前",
                    "最多", "至少", "少要", "多要", "要幾", "幾點", "哪裡", "照常", "請把", "以後", "還是", "要用", "幾個", "結果"}


def units(text):
    return set(_UNIT.findall(fold(text))) - _COMMON


def _short_followup(query, hits):
    # A weekday or input quantity alone is not a topic. A requested unit can be.
    # A standalone new assertion needs more than one isolated matching noun.
    if len(query) > 80 or (len(query) > 8 and not re.search(
            r"[?？]|改|換|更正|更新|調整|延後|提前|照舊|多少|幾|怎麼|哪|嗎|呢", query)):
        return False
    for term in hits:
        if term.startswith("@"):
            if re.search(r"(?:幾|几|多少)" + term[1:], query):
                return True
        elif not re.fullmatch(r"[週周期][一二三四五六日天末]", term):
            return True
    return False


def matching_passages(records, terms, request=""):
    """Cheap candidate filter before scanning for secrets and cutting any excerpts."""
    anchors = terms | {word[:3] for word in terms if word.isascii() and 7 <= len(word) <= 100}
    measures = units(request)
    for kind, source, raw, stamp in records:
        text = fold(raw)
        if any(term in text for term in anchors) or (
                measures and kind in ("chat statement", "prior request", "project rule") and measures & units(text)):
            for part in passages(raw):
                yield kind, source, part, stamp


def rank(request, terms, candidates, tokenize, *, subject_terms=None):
    """Candidates are (kind, source, excerpt, timestamp). No model or persistent index."""
    query = fold(request[:2048])
    ids = {s.rstrip(".") for s in _IDENTIFIER.findall(query)}
    keys = {s.lower() for s in re.findall(r"\b[A-Z][A-Z0-9]+(?:_[A-Z0-9]+)+\b", request, re.ASCII)}
    spellings = {word for word in terms if word.isascii() and 7 <= len(word) <= 100}
    pool, counts = [], Counter()
    conversational = []
    measures = units(query)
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
        if kind in ("chat statement", "chat choice"):
            hits -= _WEAK
        if kind in ("chat statement", "prior request") and not ids and not setting(snippet):
            shared = {x for x in hits - _WEAK if not x.isascii()}
            shared.update("@" + unit for unit in measures & units(text))
            if shared:
                conversational.append((shared, tokens - _WEAK, stamp, kind, source, snippet))
        if kind == "project rule" and not ids:
            hits.update("@" + unit for unit in measures & units(text)
                        if re.search(r"(?:幾|几|多少)" + unit, query))
        strong = len(hits) >= 2 or any(len(t) >= 4 or (len(terms) == 1 and not t.isascii()) for t in hits)
        # A partial subject and a shared unit are independent anchors. Restrict
        # this weaker path to a named fact, never just the number in a question.
        if (not strong and subject_terms and measures and hits - _WEAK
                and kind in ("chat statement", "project rule") and measures & units(text)
                and _short_followup(query, hits)):
            strong = bool((hits - _WEAK) & subject_terms(snippet, tokenize))
        if kind == "project rule" and any(h.startswith("@") for h in hits):
            strong = True
        allow_near = kind not in ("chat statement", "chat choice") or _short_followup(query, hits)
        if not strong and not (hits and allow_near and _near(query, text, hits)):
            hits = {a for a in spellings if a not in keys and any(
                b.isascii() and _near_name(a, b) for b in tokens)}
            if not hits:
                continue
        counts.update(hits)
        pool.append((hits, len(exact), strong, stamp, kind, source, snippet))
    # Two weak matches can corroborate one another. Require independent query
    # anchors and a common topic outside the query, not just proximity in time.
    if conversational:
        topics = {}
        for hits, words, *_ in conversational:
            for word in words - terms:
                topics.setdefault(word, set()).update(hits)
        # An unrelated date-only match is not a competing topic. Retain it
        # for corroboration, but do not let it veto a unique subject.
        subjects = {snippet for hits, _, _, _, _, snippet in conversational if _short_followup(query, hits)}
        known = {r[-1] for r in pool}
        for hits, words, stamp, kind, source, snippet in conversational:
            if snippet in known:
                continue
            if (subject_terms and all(x.startswith("@") for x in hits)
                    and not _short_followup(query, hits) and subject_terms(snippet, tokenize)):
                # The price unit alone cannot link a different named service.
                continue
            linked = any(topics[t] - hits for t in words - terms)
            # A short follow-up may repeat only one distinctive term.
            unique = not known and len(subjects) == 1 and snippet in subjects
            if linked or unique:
                pool.append((hits, 0, False, stamp, kind, source, snippet))
                counts.update(hits)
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
        score += {"decision": 3, "completed": 1, "prior request": -1, "chat statement": -1}.get(kind, -1 if "unverified" in kind else 1)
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


def phrase_similarity(query, example):
    """Short intent phrases. Compare overlapping windows, then penalize extra subject matter."""
    short, long = sorted((query, example), key=len)
    if short == long:
        return 1.0
    # Never infer a short command from part of a longer request.
    n = len(short)
    if n < 4 or n * 2 < len(long):
        return 0.0
    shared = set(short) & set(long)
    if len(shared) < 3:
        return 0.0
    whole = SequenceMatcher(None, short, long, autojunk=False).ratio()
    if whole < .55:
        return 0.0
    local = max(SequenceMatcher(None, short, long[i:i+n], autojunk=False).ratio()
                for i in range(len(long) - n + 1))
    # Identical words spread across a much longer sentence carry less evidence.
    overlap = 2 * len(shared) / (len(set(short)) + len(set(long)))
    return (.5 * whole + .3 * local + .2 * overlap) * (n / len(long)) ** .25
