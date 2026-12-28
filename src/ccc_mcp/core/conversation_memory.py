"""Select prior turns only at a completed, text-only boundary. Keep the conversation in SQLite."""
import json
import re
from collections import Counter

from ..infra.security import canonical, credential_findings, digest, redact
from .memory_match import passages, rank, setting
from .recall import _DECISION, _terms, ignore_history

_NO_TOOLS = re.compile(r"(?:不用|不要|禁止|不可|不需)(?:動用|使用|呼叫)?工具(?=$|[，,、。！!；;\s])|\b(?:no tools|do not use (?:any )?tools|without tools)\b", re.I)
_WHOLE = re.compile(r"全部紀錄|所有(?:對話|資料|紀錄)|逐一|逐筆|完整(?:對話|歷史)|從頭|\b(?:entire|all prior|every record)\b", re.I)
_PIN = re.compile(r"尚未|剩下|待辦|不能|禁止|不可|限制|改成|改為|取代|更正|pending|remaining|instead|replace|constraint", re.I)


_RECEIPT = re.compile(
    r"(?:只(?:需|要)?回(?:答|覆|复)?|僅回覆|請確認收到|只需記錄)\s*[「『\"']?(?:收到|已記錄|已收到|明白|好的?|知道了|了解|ok(?:ay)?|ack)\b"
    r"|\b(?:just acknowledge|acknowledge only|(?:only (?:say|reply)|reply (?:with )?only)\s+['\"]?(?:ok|ack|noted|received))\b", re.I)


def receipt_only(query):
    """A receipt doesn't need similarly worded older records. A question still does."""
    return bool(_RECEIPT.search(query) and not re.search(r"[?？]|如果|若是|是否|只有|先前|之前|\b(if|unless|previous)\b", query, re.I))


def acknowledgement(query):
    """Extract an explicit, unconditional receipt after a separate statement."""
    before, _, last = query.strip().rstrip("。.!！").rpartition("。")
    if not before or len(query) > 1000 or not _RECEIPT.fullmatch(last.strip()):
        return None
    if re.search(
            r"[?？]|\n|幫我|請|檢查|驗證|實作|修正|執行|完成|修改|儲存|建立|根據|上次|之前|"
            r"(?:先|再|直接)(?:改|寫|查|跑|讀|修|做|測試)|成功後|確認後|"
            r"(?:^|[。！])\s*(?:改成|改寫|查詢|新增|刪除|更新|重跑|測試|比對|寫入|部署|推送|提交)|"
            r"\b(?:after|once|unless|verify|check|run|implement|fix|previous|edit|write|delete|deploy|commit|push)\b",
            before, re.I):
        return None
    token = re.search(r"(已記錄|已收到|收到|明白|好的?|知道了|了解|ok(?:ay)?|ack)$", last.strip(), re.I)
    return token[1] if token else None


def exact_response(query):
    """Private routing markers must be omitted for explicitly constrained replies."""
    return bool(re.search(
        r"只(?:需|要)?(?:列|答|回覆|回答|輸出|返回|傳回)(?:出)?(?:答案|結果|數字|代號|編號|原文|一個字|[A-Z]{2,})"
        r"|\b(?:answer|return|output|reply)(?: with)? only\b", query, re.I))


def _related(query, terms, candidates):
    """Separate repeated form labels from facts identifying a particular record."""
    by_turn, sources = {}, {}
    for kind, n, part, _ in candidates:
        shared = _terms(part) & terms
        by_turn.setdefault(n, set()).update(shared)
        if shared and kind == "statement":
            sources.setdefault(n, set()).update(shared)
    counts = Counter(word for shared in by_turn.values() for word in shared)
    # A pasted form tends to match every older instance of the same form.
    # Keep identifiers, and never narrow a short or ambiguous follow-up this way.
    if len(by_turn) >= 8 and len(terms) >= 6:
        common = {word for word in counts if counts[word] * 2 > len(by_turn) and not word.isascii()}
        if len(common) >= 5 and terms - common:
            terms = terms - common
    hits = rank(query, terms, candidates, _terms)
    # Multi-topic questions can name a subject with just two CJK characters.
    # Include both its original evidence and a subsequent amendment.
    chosen = list(dict.fromkeys(hit[5] for hit in hits))
    if len(by_turn) >= 8 and re.search(r"[?？]", query):
        facts = Counter(t for shared in sources.values() for t in shared)
        for n, shared in reversed(sources.items()):
            if n not in chosen and any(not t.isascii() and facts[t] <= 3 for t in shared & terms):
                chosen.append(n)
        if len(chosen) > 8:
            # Questions can repeat a claim. Prefer the actual statements to echoes.
            chosen.sort(key=lambda n: n not in sources)
    return chosen[:8]


def _focus(query):
    # The IDs inside a new paste are not all search requests.
    lines = query.strip().splitlines()
    if (len(lines) >= 8 and re.search(r"[?？]", lines[-1])
            and not any(re.search(r"[?？]", line) for line in lines[:-1])):
        return lines[-1]
    return query


# Numeric tables embedded in a turn can dwarf the decision above them. Only
# elide a contiguous block of simple data rows. Rehydrate the original on a
# lookup, a comparison, a broad request or a follow-up without a clear subject.
_AGGREGATE = re.compile(r"加總|總和|排名|平均|最大|最小|最高|最低|比較|統計|上次|上一|原表|\b(total|sum|average|compare|previous|highest|lowest)\b", re.I)


_LOCAL_TABLE = re.compile(r"本(?:單|表|批|次清單)|這(?:一)?(?:張表|份清單|批資料)|\bthis (?:list|table|batch|sheet)\b", re.I)


def _data_row(line):
    return (len(line) <= 128 and re.match(r"^\|?\s*\d", line)
            and re.search(r"[\t,|/、]", line) and len(re.findall(r"\d+", line)) >= 2
            and not re.search(r"[一-鿿]{3}|[a-zA-Z]{8}|[^\w .%:/,|、\t+-]", line))


def _local_lookup(query, focus):
    return (focus != query and _LOCAL_TABLE.search(focus) and not _AGGREGATE.search(focus)
            and not re.search(r"之前|先前|前次|過去|earlier|old|last", focus, re.I)
            and sum(bool(_data_row(line.strip())) for line in query.splitlines()) >= 8)


def response_check(query):
    """A lookup may be only an intermediate step. Keep the user's requested format."""
    if _local_lookup(query, _focus(query)):
        return "Use the lookup as the starting value. Calculate all changes silently. Output only the final value."
    if len(re.findall(r"[?？]", query)) > 1:
        transform = ""
        if re.search(r"\d", query):
            transform = ("For a calculated answer, start from the quantity in this question. "
                         "Apply the current rule, then enforce unchanged limits. Return the result, not the rate or adjustment. ")
        return ("Resolve each question from the latest applicable facts. " + transform
                + "Return one line of final values in order, no question labels, table headers or explanation.")
    return "Check all operations silently. Return only final values, no explanation or Markdown."


def _new_inputs(previous, current):
    """An earlier worked example is not evidence for different operands.

    Compare question clauses only. Keep ordinary follow-ups, comparative
    requests and references to earlier answers intact.
    """
    if not re.search(r"[?？]", previous) or not re.search(r"[?？]", current):
        return False
    if (_AGGREGATE.search(current) or re.search(
            r"剛才|先前的答案|之前的答案|相比|相差|沿用|答案中|回答中|\b(?:earlier answer|last answer|difference)\b",
            current, re.I)):
        return False

    def questions(text):
        for part in re.split(r"(?<=[。！？!?;；\n])", text):
            if not part.endswith(("?", "？")):
                continue
            clause = re.sub(r"\s+", "", part[:-1].casefold())
            values = re.findall(r"[-+]?\d+(?:[.,]\d+)?", clause)
            shape = re.sub(r"[-+]?\d+(?:[.,]\d+)?", "#", clause)
            if values and len(shape.strip("#")) >= 4:
                yield shape, values

    old = dict(questions(previous))
    return any(shape in old and values != old[shape] for shape, values in questions(current))


def _history_pair(pair, query):
    from itertools import groupby

    user, reply = pair
    # A previous answer can echo a decision word and get pinned on rollover.
    # A receipt needs the user's constraints, not the model's old arithmetic.
    # Mark it partial so a question about that answer can recover it later.
    if reply and receipt_only(query) and re.search(r"[?？]", user):
        return user, ""
    if reply and _focus(query) == query and _new_inputs(user, query):
        return user, "[Different inputs. Recompute each requested value using current inputs and latest rules. Keep full precision.]"
    if user.count("\n") < 8:
        return pair
    focus = _focus(query)
    terms = _terms(focus)
    if _AGGREGATE.search(focus) or len(terms) < 4:
        return pair
    # Quantities in a new table are not references to the same quantity in
    # an old table. Keep explicit IDs, as well as short numbers on lookups.
    numbers = set(re.findall(r"\d+", focus)) if focus == query else set()
    # A newly supplied amount is not a lookup for rows containing that amount.
    # Keep row identifiers and explicit searches, even for one-digit keys.
    if numbers and not re.search(r"查找|找出|篩選|哪(?:筆|一筆|些)|列出|search|find|filter|which", focus, re.I):
        amounts = re.findall(r"(?:有|剩|買|增加|新增|減少|加上|共)[一-鿿]{0,4}\s*(\d{1,2})(?=\s*[個件筆份人元箱張本台公斤])", focus)
        numbers.difference_update(n for n in amounts if focus.count(n) == 1)
    else:
        amounts = []
    # A key can be reused in successive exports. When the user expressly
    # scopes the lookup to the pasted table, don't fetch another table for it.
    local_table = _local_lookup(query, focus)
    if local_table:
        terms = {t for t in terms if not any(ch.isdigit() for ch in t)}
    output = []
    for numeric, group in groupby(user.splitlines(keepends=True), lambda line: bool(_data_row(line.strip()))):
        lines = list(group)
        data = "".join(lines)
        if (numeric and len(lines) >= 8 and not (_PIN.search(data) or _DECISION.search(data))
                and not any(_terms(line) & terms for line in lines)
                and not numbers & set(re.findall(r"\d+", data))
                and not set(amounts) & set(re.findall(r"(?m)^\s*\|?\s*(\d+)", data))):
            output.append("[Earlier data rows omitted]\n")
        else:
            output.append(data)
    excerpt = "".join(output)
    if local_table and excerpt != user:
        earlier = _focus(user)
        if (earlier != user and _LOCAL_TABLE.search(earlier) and _new_inputs(earlier, focus)
                and not (_PIN.search(earlier) or _DECISION.search(earlier))):
            return excerpt.rstrip().removesuffix(earlier).rstrip(), ""
    return excerpt, reply


def select(turns, query, limit=12000, *, indices=None):
    """Keep the first request, constraints, work and recent exchange verbatim, or decline."""
    if ignore_history(query):
        return "[]"
    if _WHOLE.search(query):
        return None
    query = _focus(query)
    terms = _terms(_NO_TOOLS.sub("", query))
    receipt = receipt_only(query)
    if not terms and not receipt:
        return None
    if not turns:
        return None
    keep = {0, len(turns)-1, len(turns)-2}
    candidates = []
    latest = {key: n for n, (user, _) in enumerate(turns) if (key := setting(user))}
    for n, (user, answer) in enumerate(turns):
        if (key := setting(user)) and latest[key] != n:
            keep.discard(n)
            continue
        statement = _NO_TOOLS.sub("", user)
        if _DECISION.search(statement) or _PIN.search(statement) or _PIN.search(answer) or setting(user):
            keep.add(n)
        if n not in keep and not receipt:
            for part in passages(user):
                kind = "question" if re.search(r"[?？]", part) else "statement"
                candidates.append((kind, n, part, n))
            for part in passages(answer):
                candidates.append(("reply", n, part, n))
    if candidates:
        keep.update(_related(query, terms, candidates))
    ordered = sorted(n for n in keep if n >= 0)
    if indices is not None:
        indices.extend(ordered)
    picked = [turns[n] for n in ordered]
    data = canonical(picked)
    if len(data) > limit or credential_findings(data):
        return None
    return data


# Grow a cacheable prefix for a while before paying to recreate it. A large
# pinned set must not cause a fresh session on every successive short reply.
_SEGMENT_BUDGET = 8192
_MIN_TURNS = 12


def last_segment(hub, chat, turn_id):
    """Only trust a completed, uncompacted immediately preceding turn in this session."""
    session = chat.get("session_id")
    if not session or chat["tool"] != "claude":
        return {}
    row = hub.store.one(
        "SELECT e.text FROM chat_events e JOIN chat_turns t ON e.turn_id=t.id "
        "WHERE t.id=(SELECT id FROM chat_turns WHERE chat_id=? AND id<>? ORDER BY created DESC,rowid DESC LIMIT 1) "
        "AND t.status='DONE' AND e.kind='usage' ORDER BY e.seq DESC LIMIT 1", (chat["id"], turn_id))
    if row:
        try:
            event = json.loads(row["text"])
            state = event.get("text_segment") or {}
            if (state.get("session") == digest(session.encode()) and type(state.get("used")) is int
                    and state["used"] > 0 and isinstance(state.get("retained", []), list)):
                return state
        except (AttributeError, TypeError, ValueError):
            return {}
    return {}


def explicit_text(chat, turn, query):
    return (chat["tool"] == "claude" and not chat["goal_id"] and _NO_TOOLS.search(query)
            and not (turn.get("discussion") or turn.get("attachments") or turn.get("skill_path")))


def text_context(hub, chat, turn, query, *, segment=None):
    """For an explicit tool-free turn, avoid replaying long unrelated exchanges.

    Never detach ongoing changes, pending decisions, attachments, skills or tool results.
    Rebuild from authoritative records each time, including after a restart.
    """
    if not explicit_text(chat, turn, query):
        return None
    args = (chat["project_id"], chat["id"], turn["id"])
    if hub.store.one(
        "SELECT 1 FROM chat_turns WHERE project_id=? AND chat_id=? AND id<>? AND "
        "(status<>'DONE' OR files<>'[]' OR discussion IS NOT NULL OR attachments IS NOT NULL "
        "OR skill_path IS NOT NULL OR next_mode IN ('task','goal','goal-ready','task-ready')) LIMIT 1", args
    ) or hub.store.one(
        "SELECT 1 FROM chat_events WHERE project_id=? AND chat_id=? AND turn_id<>? "
        "AND kind IN ('work','file','command','output','tool','visual','memory','error') LIMIT 1", args
    ):
        return None
    state = segment if segment is not None else last_segment(hub, chat, turn["id"])
    start = state.get("start")
    if ignore_history(query):
        return "[]"
    if state and state["used"] < _SEGMENT_BUDGET and (not start or receipt_only(query)):
        return ""
    rows = hub.store.all(
        "SELECT t.id,t.prompt, (SELECT group_concat(text,'') FROM (SELECT text FROM chat_events e "
        "WHERE e.turn_id=t.id AND e.chat_id=t.chat_id AND kind='text' ORDER BY seq)) AS reply "
        "FROM chat_turns t WHERE project_id=? AND chat_id=? AND id<>? ORDER BY created,rowid", args)
    if not rows:
        return ""
    prior = [(row["prompt"], row["reply"] or "") for row in rows]
    if not start and len(rows) < _MIN_TURNS:
        return "" if chat["session_id"] else None
    indices = []
    picked = select(prior, query, indices=indices)
    if picked is None:
        if start or not chat["session_id"]:
            full = canonical(prior)
            if len(full) <= 64000 and not credential_findings(full):
                state.clear()
                return full
        return None
    if not state:
        # Imported/older histories have no proof of the native prefix.
        return picked
    ids = [r["id"] for r in rows]
    boundary = ids.index(start) if start in ids else None
    reuse = boundary is not None and (state["used"] < _SEGMENT_BUDGET or len(rows) - boundary < _MIN_TURNS)
    # Keep sources of a recent follow-up together with its derived answer on
    # rollover. Adding the old change *after* that answer can double-count it.
    if not reuse:
        for i in range(len(prior) - 2, len(prior)):
            previous = prior[i][0]
            if "\n" not in previous and re.search(r"[?？]", previous):
                related = []
                if select(prior[:i], previous, indices=related):
                    indices = sorted(set(indices) | {j for j in related if j < i - 2})
    pairs = {i: _history_pair(prior[i], query) for i in indices}
    compact = canonical(list(pairs.values()))
    if len(compact) > 12000 or credential_findings(compact):
        state.clear()
        return picked
    incomplete = {ids[i] for i in pairs if pairs[i] != prior[i]}
    if reuse:
        seen = set(state["retained"])
        partial = set(state.get("partial", []))
        restore = partial - incomplete
        extra = [i for i in indices if i < boundary and (ids[i] not in seen or ids[i] in restore)]
        if not extra:
            return ""
        state["retained"].extend(ids[i] for i in extra if ids[i] not in seen)
        for i in extra:
            if ids[i] in incomplete:
                partial.add(ids[i])
            else:
                partial.discard(ids[i])
        state["partial"] = sorted(partial)
        # On a split lookup the newest append may contain only the revision
        # while its base is thousands of tokens away. Re-anchor the matching
        # user statements in chronological order, never model-generated totals.
        supplement = {i: pairs[i] for i in extra}
        # Omit repeated question clauses only when their operands changed.
        # Preserve the other assertions and constraints within the same turn.
        for i in extra:
            user, reply = pairs[i]
            if reply != prior[i][1]:
                clauses = re.split(r"(?<=[。！？!?;；\n])", user)
                supplement[i] = ("".join(c for c in clauses if _PIN.search(c) or _DECISION.search(c)
                                         or not _new_inputs(c, query)), reply)
        if re.search(r"[?？]", query):
            terms = _terms(_NO_TOOLS.sub("", _focus(query)))
            space = 720
            for i in reversed(indices):
                if i in supplement or i >= boundary:
                    continue
                matches = [line for line in pairs[i][0].splitlines()
                           if not re.search(r"[?？]", line) and not _data_row(line.strip())
                           and terms & _terms(_NO_TOOLS.sub("", line))]
                excerpt = "\n".join(matches)
                if excerpt and len(excerpt) <= space:
                    supplement[i] = (excerpt, "")
                    space -= len(excerpt)
            # A later amendment above a long paste can get buried when the
            # original rule is fetched again. Reference its original turn,
            # without replaying the table or treating it as another change.
            if _focus(query) == query:
                for i in reversed(range(boundary, len(prior))):
                    user = prior[i][0]
                    if user.count("\n") < 8 or _focus(user) == user or credential_findings(user) or redact(user) != user:
                        continue
                    facts = []
                    for line in user.splitlines():
                        if _data_row(line.strip()):
                            break
                        if not re.search(r"[?？]", line) and terms & _terms(line):
                            facts.append(line)
                    excerpt = "\n".join(facts)
                    if excerpt and len(excerpt) <= space:
                        supplement[i] = (excerpt, "[Already in this session. Count once.]")
                        space -= len(excerpt)
        return _evidence(supplement, query)
    state.update(start=turn["id"], retained=[ids[i] for i in indices], partial=sorted(incomplete))
    return _evidence(pairs, query)


def _evidence(pairs, query):
    """Distinguish user amendments from earlier answers without rewriting the source."""
    exact = exact_response(query) and not _AGGREGATE.search(query)
    rows = []
    for i, (user, reply) in sorted(pairs.items()):
        if exact and not re.search(r"[?？]", user) and re.search(
                r"改成|改為|更正|取代|調整為|改用|更新為|\b(?:changed to|replaces|supersedes|updated to)\b", user, re.I):
            user = "[Revision at this turn] " + user
        rows.append([i + 1, user, reply])
    return canonical(rows)


def earlier_requests(hub, project, chat_id, query, recent):
    """Restore older evidence when the native session or the handoff has a short tail.

    Only user statements and recorded paths. No tool outputs or inferred approvals.
    """
    if not query or ignore_history(query):
        return []
    with hub.store.reading() as conn:
        rows = conn.execute(
            "SELECT id,prompt,files FROM chat_turns WHERE project_id=? AND chat_id=? AND status='DONE' "
            "ORDER BY created DESC,rowid DESC", (project, chat_id))
        candidates, chosen, seen = [], [], set()
        first = None
        for n, row in enumerate(rows):
            prompt = row["prompt"]
            if not prompt or credential_findings(prompt):
                continue
            key = setting(prompt)
            if key and key in seen:
                continue
            if key:
                seen.add(key)
            if re.match(r"另開|新話題|換個話題|忽略前文|new topic|ignore (?:the )?previous", prompt, re.I):
                break
            if prompt in recent:
                continue
            for part in passages(prompt):
                candidates.append(("user", row["id"], part, -n))
            files = json.loads(row["files"])
            if files and not chosen and not credential_findings(files):
                chosen.append({"turn": row["id"], "changed": files[:5]})
            first = {"turn": row["id"], "request": prompt[:350]}
    if not candidates:
        return []
    matches = rank(query, _terms(query), candidates, _terms)
    if not matches:
        return []
    # Don't resurrect the first topic of an unrelated chat in a new task.
    if first and (_DECISION.search(first["request"]) or _PIN.search(first["request"])):
        chosen.append(first)
    for _, _, _, _, _, turn, part in matches[:4]:
        item = {"turn": turn, "request": part}
        if item not in chosen:
            chosen.append(item)
    return chosen if len(canonical(chosen)) <= 2100 else []

