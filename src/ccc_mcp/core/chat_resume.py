"""Resolve an unfinished conversation locally. No model calls or hidden text markers."""
import re

from ..infra.security import canonical, redact
from .chat_pairs import _POINTER, _pair, _safe_prompt
from .recall import _POLICY, MAX_BYTES, _terms, ignore_history
from .resume_intent import resume_intent

_OPEN = re.compile(
    r"先(?:停(?:在這[裡邊]?)?|到這|別寫|不要寫|暫停|不做|擱著)|等(?:一下|會兒?|我|下次).{0,30}(?:再|繼續|接著)|"
    r"之後再|晚點再|下次再|接下來要|下一步(?:是|要|再|請|[：:])|還(?:差|剩|欠|有.{0,40}沒做|沒)|尚(?:未|待)|待(?:辦|完成|處理)|"
    r"(?m:^[ \t]*(?:[-*] )?\[ \]\s+)|卡在|未完成|剩下要|稍後再|暫停在|回頭再|"
    r"\b(?:on hold|blocked on|still pending|not yet done|pause here|next step:|remaining work|resume later)\b", re.I)
_CLOSE = re.compile(r"不用(?:再做|繼續|處理)|取消(?:了|這|吧|$)|結案|已(?:經)?(?:全部)?完成|驗收通過|已解決|搞定了|不用了|"
                    r"\b(?:cancel this|all done|completed|resolved|no further work)\b", re.I)
_BACK = re.compile(r"^(?:那就|時間照舊|照舊|改成|換成|另外再|先停|就這|對了改|instead|actually)", re.I)
# A calculation or a missing fact in an otherwise complete answer is not a pending job.
_UNFINISHED = re.compile(
    r"(?m:^[ \t]*(?:[-*] )?\[ \]\s+)|(?:工作|任務|步驟|實作|驗證|檢查|測試)(?:仍|還)?(?:未完成|待處理|卡在)|"
    r"(?:目前|進度|我)(?:還|仍)?(?:卡在|停在)|(?:還沒|尚未)(?:完成|實作|驗證|執行|測試|處理)|"
    r"(?:尚待|待辦事項|未完成事項|待處理事項)[：:]|"
    r"\b(?:blocked on|on hold|still pending|not yet done|remaining work:|resume later)\b", re.I)
OPEN, CLOSED = -1, -2


def state(conn, project, row):
    """Cache only candidate flags. Recheck current original evidence before reuse."""
    prompt = row["prompt"]
    if not _safe_prompt(prompt) or ignore_history(prompt):
        return None
    if _CLOSE.search(prompt) and (not _OPEN.search(prompt) or re.search("不用繼續|結案|取消", prompt)):
        return CLOSED
    if _OPEN.search(prompt) and not prompt.rstrip().endswith(("?", "？")):
        return OPEN
    pair = _pair(conn, project, row["chat_id"], row["id"])
    answer = (pair or {}).get("assistant", "")
    if _UNFINISHED.search(answer) and not re.search(r"如果|若你|if you", answer, re.I):
        return OPEN
    return CLOSED if _CLOSE.search(answer) else None


def choices(conn, project, chat, prompt):
    if not resume_intent(prompt):
        return []
    text = prompt
    if not re.search("上|剛|之前|前|previous|last", text, re.I) and conn.execute(
            "SELECT 1 FROM chat_turns WHERE project_id=? AND chat_id=? LIMIT 1", (project, chat)).fetchone():
        return []  # Native continuation in a live room takes priority.
    rows = conn.execute("""
        SELECT t.*, EXISTS (SELECT 1 FROM chat_resume_links l JOIN chat_turns u ON u.id=l.turn_id
                      WHERE l.source_id=t.id AND u.status='DONE' AND u.project_id=t.project_id) AS resumed
        FROM chat_turns t WHERE t.project_id=? AND t.status='DONE'
        AND (t.id IN (SELECT turn_id FROM chat_search_keys WHERE project_id=? AND term IN (?,?))
             OR NOT EXISTS (SELECT 1 FROM chat_search_keys k WHERE k.turn_id=t.id))
        ORDER BY t.created DESC,t.rowid DESC
        """, (project, project, OPEN, CLOSED))
    options, later = [], {}
    for row in rows:
        room, title = row["chat_id"], row["prompt"]
        if room == chat or row["attachments"] or row["discussion"]:
            continue
        if conn.execute("SELECT 1 FROM chat_events WHERE turn_id=? AND kind='work'", (row["id"],)).fetchone():
            continue  # A launched workflow owns its own continuation.
        flag = state(conn, project, row)
        if not flag:
            continue
        terms = _terms(_OPEN.sub(" ", title))
        recent = later.setdefault(room, [])
        if any(not other or len(terms & other) >= 2 for other in recent):
            continue
        if flag == CLOSED and len(terms) <= 3:
            recent.append(set())
        else:
            recent.append(terms)
        if flag == OPEN and not row["resumed"]:
            options.append({"id": row["id"], "title": " ".join(redact(title).split())[:110]})
    return options


def reference(conn, project, turn):
    row = conn.execute("""
        SELECT t.*,t.rowid FROM chat_resume_links l JOIN chat_turns t ON t.id=l.source_id
        JOIN chat_turns u ON u.id=l.turn_id WHERE l.turn_id=? AND u.project_id=?
        AND t.project_id=u.project_id AND t.chat_id<>u.chat_id AND t.status='DONE'
        """, (turn, project)).fetchone()
    if not row:
        return None
    room = row["chat_id"]
    match = {"kind": "unfinished chat", "source": room, "created": row["created"], "dialogue": []}
    result = {"policy": _POLICY + " This is the selected chat history. Resume the unfinished step in the requested format. "
              "For self-contained replies use this history directly. For edits verify the files first. "
              "Ask if essential details are missing. No prior approval transfers.", "matches": [match]}
    terms = _terms(_OPEN.sub(" ", row["prompt"]))
    # Fields revised after a pause still apply. Only include revisions on
    # the same topic, never subsequent unrelated answers.
    revisions = conn.execute("""
        SELECT id,prompt FROM chat_turns WHERE project_id=? AND chat_id=? AND (created,rowid)>(?,?)
        AND status='DONE' AND attachments IS NULL AND discussion IS NULL
        ORDER BY created DESC,rowid DESC LIMIT 64
        """, (project, room, row["created"], row["rowid"]))
    adjacent = False
    for old in conn.execute("""
        SELECT * FROM chat_turns WHERE project_id=? AND chat_id=? AND (created,rowid)<=(?,?)
        ORDER BY created DESC,rowid DESC LIMIT 64
        """, (project, room, row["created"], row["rowid"])):
        prompt = old["prompt"]
        if old["status"] != "DONE" or old["attachments"] or old["discussion"] or ignore_history(prompt):
            break
        shared = _terms(_OPEN.sub(" ", prompt)) & terms
        if old["id"] != row["id"] and not adjacent and len(shared) < 2:
            continue
        pair = _pair(conn, project, room, old["id"])
        if not pair:
            break
        match["dialogue"].insert(0, pair)
        if len(canonical(result).encode()) > MAX_BYTES:
            pair.pop("assistant", None)
        if len(canonical(result).encode()) > MAX_BYTES:
            match["dialogue"].pop(0)
            break
        terms.update(_terms(_OPEN.sub(" ", prompt)))
        adjacent = bool(_POINTER.search(prompt) or _BACK.search(prompt))
        if len(match["dialogue"]) >= 4:
            break
    if not match["dialogue"]:
        return None
    changes = []
    for newer in revisions:
        prompt = newer["prompt"]
        if (not ignore_history(prompt) and _safe_prompt(prompt) and len(terms & _terms(prompt)) >= 2
                and re.search(r"改|換|更新|更正|調整|instead|change|update|actually", prompt, re.I)
                and not prompt.endswith(("?", "？"))):
            changes.insert(0, {"user": redact(prompt)})
            match["revisions"] = changes
            if len(canonical(result).encode()) > MAX_BYTES:
                changes.pop(0)
                if not changes:
                    del match["revisions"]
                break
    return result
