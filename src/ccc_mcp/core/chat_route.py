"""A suggestion travels with a normal answer. Only the operator may dispatch work."""
import re

INSTRUCTION = (
    "End normal replies with one private line [[ccc:chat]], [[ccc:task]] or [[ccc:goal]] "
    "(chat includes completed work, task proposes one pending change, goal a staged plan). "
    "Preserve the route while asking for missing facts. "
    "When ready for a decision, summarize the scope briefly and end with [[ccc:goal-ready]] or "
    "[[ccc:task-ready]]. The console asks for confirmation. Never request a typed confirmation, "
    "a mode switch or tool permissions. Never claim creation, start workflows or edit in place of "
    "planning. Omit the line for exact-output requests.\n"
)
# A first, fully scoped code edit has no pending handoff. Sending the
# negotiation script here can turn an actionable request into an unsolicited plan.
EDIT_INSTRUCTION = (
    "Project chat. For an actionable edit, implement and verify it now within existing permissions. "
    "Do not offer a plan instead. Respect no-edit requests, approval requirements and missing decisions. "
    "Never create workflows. End with [[ccc:chat]] unless exact output was requested.\n"
)


def direct_edit(request):
    """Uncertain intent keeps the normal planning and confirmation instructions."""
    return not re.search(
        r"規劃|计划|計畫|計劃|方案|先問|確認|核准|同意|分階段|任務|討論|分析|建議|暫停|先別|先不要|[?？]|"
        r"\b(?:plan(?:ning)?|goal|task|approve|approval|confirm|ask|discuss|propose|proposal|before|wait)\b",
        request, re.I)


_MARK = re.compile(r"(?m)^[ \t]*\[\[ccc:([a-z_-]+)\]\][ \t]*\Z", re.I)


def split_reply(text):
    match = _MARK.search(text.rstrip())
    if not match:
        return text, None
    route = match[1].lower()
    return text[:match.start()].rstrip(), route if route in ("chat", "task", "goal", "task-ready", "goal-ready") else None


def stream_parts(text):
    """Hold back only a possible metadata line split across SDK fragments."""
    tail = text.rsplit("\n", 1)[-1]
    token = tail.lstrip().lower()
    if token and ("[[ccc:".startswith(token) or token.startswith("[[ccc:")) and len(tail) <= 64:
        return text[:-len(tail)], tail
    return text, ""


def pending(hub, project, chat_id, before=None):
    """Look only at the most recent completed turn in this conversation."""
    last = hub.store.one(
        "SELECT id,next_mode,EXISTS(SELECT 1 FROM chat_events WHERE turn_id=t.id AND kind='work') AS linked "
        "FROM chat_turns t WHERE project_id=? AND chat_id=? AND status='DONE' "
        "AND (? IS NULL OR rowid < (SELECT rowid FROM chat_turns WHERE chat_id=? AND id=?)) "
        "ORDER BY created DESC, rowid DESC LIMIT 1", (project, chat_id, before, chat_id, before))
    if not last or last["linked"] or last["next_mode"] == "chat":
        return None
    if last["next_mode"] in ("task-ready", "goal-ready"):
        return {"turn": last["id"], "route": last["next_mode"].split("-")[0], "ready": True}
    if last["next_mode"] in ("task", "goal"):
        return {"turn": last["id"], "route": last["next_mode"]}
    # Older sessions did not supply structured hints. A proposed choice or
    # failed handoff is never evidence of permission to implement in chat.
    rows = hub.store.all(
        "SELECT kind,substr(text,-3000) AS text FROM chat_events WHERE chat_id=? AND turn_id=? "
        "AND kind IN ('text','work') ORDER BY seq DESC LIMIT 6", (chat_id, last["id"]))
    if not rows or any(r["kind"] == "work" for r in rows):
        return None
    answer = "".join(row["text"] for row in reversed(rows))[-4000:]
    if not re.search(r"(?<![a-z_])goal(?![a-z_]|-\d)|start_goal|分階段任務", answer, re.I):
        return None
    if re.search(r"還沒建立|尚未建立|沒辦法.{0,8}建立|無法.{0,8}建立|沒有.{0,8}權限|"
                 r"直接.{0,10}(?:改|實作|動手)|兩種做法|哪一種做法|對話模式選單|"
                 r"could not create|not (?:yet )?created|permission denied|directly (?:here|in chat)|"
                 r"choose.{0,24}(?:goal|mode)", answer, re.I):
        return {"turn": last["id"], "route": "goal", "legacy": True, "ready": True}
    return None


_PLAN = re.compile(
    r"^(?:請|麻煩|幫我|我要|我想|想|希望|我們|接下來|這次|直接|先|要|用|走|做|建立|開|規劃|啟動|新增|\s){0,16}"
    r"(?:(?:一個|新的|正式的?)\s*)?(?:goal(?![a-z0-9_-])|分階段|正式(?:的)?(?:審查|流程))|"
    r"^(?:please )?(?:create|plan|start|use) (?:a |the )?(?:staged )?goal\b", re.I)


def ask_first(text):
    return bool(_PLAN.match(text) and re.search(r"先(?:請你|跟我|向我)?(?:問|確認)|ask me first", text, re.I))
