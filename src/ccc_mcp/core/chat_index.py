"""Disposable search accelerators. Only chat_turns and chat_events own the text."""
import hashlib
import json
import re

from ..infra.security import credential_findings
from .log_recall import history_lines
from .memory_match import fold, units


def _key(term):
    return int.from_bytes(hashlib.blake2b(term.encode(), digest_size=8).digest(), "big", signed=True)


def _keys(row):
    from .chat_pairs import _POINTER

    prompt = row["prompt"]
    # A long paste with no usable user statements would otherwise be scanned
    # on every future lookup. Keep its original turn for explicit continuation.
    if row["files"] == "[]" and len(prompt) > 512 and not next(history_lines(prompt), None):
        return {-3}
    # Retain the ordered full scan for scope-sensitive rules and adjacent choices.
    if (row["files"] != "[]" or len(prompt) > 512 or "=" in prompt or "(" in prompt
            or _POINTER.search(prompt) or credential_findings(prompt)):
        return {0}
    text = fold(prompt)
    terms = {text[m.start():m.end()+2] for m in re.finditer("[a-z0-9]", text) if m.start()+2 < len(text)}
    terms.update(text[m.start():m.end()+1] for m in re.finditer("[一-鿿]", text) if m.start()+1 < len(text))
    terms.update("@" + u for u in units(text))
    return {_key(term) for term in terms} or {0}


def index_turn(conn, project, turn):
    # Upgrade old or imported rooms incrementally, without delaying first use.
    rows = conn.execute("""
        SELECT id,chat_id,prompt,files FROM chat_turns WHERE project_id=? AND status='DONE' AND id=?
        UNION ALL SELECT id,chat_id,prompt,files FROM chat_turns t WHERE project_id=? AND status='DONE'
        AND id<>? AND NOT EXISTS(SELECT 1 FROM chat_search_keys k WHERE k.turn_id=t.id) LIMIT 9
    """, (project, turn, project, turn)).fetchall()
    from .chat_resume import state

    for row in rows:
        keys = _keys(row)
        marker = state(conn, project, row)
        if marker:
            keys.add(marker)
        conn.executemany("INSERT OR IGNORE INTO chat_search_keys VALUES (?,?,?)",
                         ((project, k, row["id"]) for k in keys))


def candidates(conn, project, omit_chat, search, *, related_file=None):
    sql = """SELECT rowid,id,chat_id,prompt,files,created,status FROM chat_turns t
             WHERE project_id=? AND chat_id<>? AND status='DONE'"""
    args = [project, omit_chat or ""]
    if related_file:
        # Newer assignments can supersede an old file reference without naming that file.
        sql += " AND (instr(prompt, ?) > 0 OR instr(prompt, '=') > 0)"
        args.append(related_file)
    if search:
        terms, request = search
        if all(len(t) >= 3 or not t.isascii() for t in terms):
            keys = {_key(t[:3] if t.isascii() else t[:2]) for t in terms}
            keys.update(_key("@" + u) for u in units(request))
            sql += """ AND (id IN (SELECT turn_id FROM chat_search_keys WHERE project_id=?
                       AND term IN (SELECT value FROM json_each(?)))
                       OR NOT EXISTS(SELECT 1 FROM chat_search_keys k WHERE k.turn_id=t.id))"""
            args.extend((project, json.dumps([0, *keys])))
    return conn.execute(sql + " ORDER BY created DESC,rowid DESC", args)
