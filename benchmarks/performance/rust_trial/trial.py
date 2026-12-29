"""Process-local variants for a *frozen* synthetic database. Not a live cache."""
import json
from difflib import SequenceMatcher

from ccc_mcp.core import chat_index, resume_intent
from ccc_mcp.core import memory_match as mm
from ccc_mcp.core.chat_pairs import _POINTER

_original_candidates = chat_index.candidates


def similarity(a, b):
    if a == b:
        return 1.0
    if len(a) > len(b):
        a, b = b, a
    n, m = len(a), len(b)
    if n < 4 or n * 2 < m:
        return 0.0
    x, y = set(a), set(b)
    shared = len(x & y)
    if shared < 3:
        return 0.0
    whole = SequenceMatcher(None, a, b, autojunk=False).ratio()
    if whole < .55:
        return 0.0
    # Equal lengths have only the whole window. Preserve arithmetic order.
    local = whole if n == m else max(SequenceMatcher(None, a, b[i:i+n], autojunk=False).ratio()
                                    for i in range(m - n + 1))
    return (.5 * whole + .3 * local + .2 * (2 * shared / (len(x) + len(y)))) * (n / m) ** .25


def prepare(conn):
    # Snapshot the fallback ONCE for 13 queries, preserving unindexed legacy messages.
    # Callers keep this connection and never write to the database during a run.
    conn.execute("""CREATE TEMP TABLE missing AS
        SELECT project_id, id FROM chat_turns t WHERE status='DONE'
        AND NOT EXISTS(SELECT 1 FROM chat_search_keys k WHERE k.turn_id=t.id)""")


def relevant(text, anchors):
    return any(term in text for term in anchors)


def candidates(conn, project, omit_chat, search, *, related_file=None):
    if not search or related_file or any(t.isascii() and len(t) < 3 for t in search[0]):
        yield from _original_candidates(conn, project, omit_chat, search, related_file=related_file)
        return
    terms, request = search
    units = mm.units(request)
    keys = {chat_index._key(t[:3] if t.isascii() else t[:2]) for t in terms}
    keys.update(chat_index._key("@" + u) for u in units)
    anchors = sorted(terms | units | {t[:3] for t in terms if t.isascii() and 7 <= len(t) <= 100})
    rows = conn.execute("""
        SELECT rowid,id,chat_id,prompt,files,created,status FROM chat_turns t
        WHERE id IN (SELECT turn_id FROM chat_search_keys WHERE project_id=?
                     AND term IN (SELECT value FROM json_each(?))
                     UNION ALL SELECT id FROM missing WHERE project_id=?)
        AND project_id=? AND chat_id<>? AND status='DONE' ORDER BY created DESC,rowid DESC
        """, (project, json.dumps([0, *sorted(keys)]), project, project, omit_chat or ""))
    for row in rows:
        prompt = row["prompt"]
        # A long paste cannot be a short pointer. Preserve all assignments, file edits
        # and function definitions. A unit character alone suffices for this early pass.
        if (len(prompt) > 512 and row["files"] == "[]" and "=" not in prompt and "(" not in prompt
                and not relevant(mm.fold(prompt), anchors)):
            continue
        yield row


def enable(hub, native):
    global relevant
    assert hub.home.name.startswith(("python-", "rust-"))
    chat_index.candidates = candidates
    mm.phrase_similarity = resume_intent.phrase_similarity = similarity
    if not native:
        return
    import memo_trial as lib

    def extract(row):
        prompt = row["prompt"]
        if (row["files"] != "[]" or len(prompt) > 512 or "=" in prompt or "(" in prompt
                or _POINTER.search(prompt)):
            return original(row)
        if chat_index.credential_findings(prompt):
            return {0}
        text = mm.fold(prompt)
        return set(lib.index_keys(text, sorted(mm.units(text)))) or {0}

    def near(query, text, hits):
        words = [w for w in mm._WORD.findall(query) if not w.isascii()]
        anchors = [t for t in hits - mm._GENERIC if not t.isascii()]
        return lib.near(words, text, anchors)

    original = chat_index._keys
    chat_index._keys = extract
    mm._near = near
    relevant = lib.relevant
    mm.phrase_similarity = resume_intent.phrase_similarity = lib.similarity
