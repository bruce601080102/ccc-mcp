"""Share compact, project-scoped evidence between a conversation and its work."""
import re
import uuid

import portalocker

from ..adapters.storage import now
from ..infra.config import LONG_TEXT
from ..infra.errors import BridgeError, PermissionDenied
from ..infra.security import canonical, redact, reject_secrets


def card(hub, project, work_id):
    """Read the same state and open problems as the work page, without returning execution packages."""
    if work_id.startswith("GOAL-"):
        goal = hub.get_goal(project, work_id)
        run = goal.get("goal_run") or {}
        phases = hub._plan_phases(goal)
        issues = [i.get("translation") or i.get("text") for i in run.get("issues", [])
                  if not i.get("environment") and i.get("state") not in ("sent", "planned")]
        return dict(id=work_id, state=goal["state"], title=goal["title"], total=len(phases),
                    done=sum(p["state"] == "PASSED" for p in phases),
                    current=(run.get("current") or {}).get("title") or run.get("reason_text"),
                    issues=[i for i in issues if i], resolved=len(run.get("resolved", [])),
                    active=goal["state"] in ("RUNNING", "VERIFYING", "PLANNING"))
    task = hub.task(project, work_id)
    entry = hub._task_entry(task, hub._task_workers(project))
    decision = hub.pending_flow_decision(project, work_id) or {}
    issues = [str(f.get("text") or f.get("summary") or f.get("message") or f) if isinstance(f, dict) else str(f)
              for f in decision.get("findings", [])]
    latest = hub.store.one(
        "SELECT json_extract(result,'$.report.summary') AS summary, json_extract(result,'$.report.next_action') AS next "
        "FROM agent_executions WHERE project_id=? AND task_id=? ORDER BY created DESC LIMIT 1", (project, work_id))
    if not issues and (decision or entry["needs_user"]):
        issues = [decision.get("reason") or (latest or {}).get("next") or "Needs you"]
    return dict(id=work_id, title=entry["title"], state=entry["state"], worker=entry["working"],
                current=str((latest or {}).get("summary") or "")[:600], issues=issues,
                active=not entry["finished"] and not entry["needs_user"])


def linked(hub, project, chat):
    ids = hub.store.all("SELECT DISTINCT text FROM chat_events WHERE project_id=? AND chat_id=? AND kind='work'",
                        (project, chat["id"]))
    result = {}
    for key in dict.fromkeys([r["text"] for r in ids] + ([chat["goal_id"]] if chat.get("goal_id") else [])):
        try:
            result[key] = card(hub, project, key)
        except BridgeError:
            result[key] = None  # Deleting a work item must not break its conversation.
    return result


def latest_work(hub, project, chat):
    row = hub.store.one("SELECT text FROM chat_events WHERE project_id=? AND chat_id=? AND kind='work' "
                        "ORDER BY seq DESC LIMIT 1", (project, chat["id"]))
    key = row["text"] if row else chat.get("goal_id")
    if not key:
        return ""
    try:
        info = card(hub, project, key)
        # The native CLI may have a live session that never saw the handoff message.
        source = hub.store.one(
            "SELECT t.prompt FROM chat_turns t JOIN chat_events e ON t.id=e.turn_id "
            "WHERE e.chat_id=? AND e.kind='work' AND e.text=? ORDER BY e.seq DESC LIMIT 1",
            (chat["id"], key))
        if source:
            info["request"] = source["prompt"][:650]
        return redact(canonical(info))[:2000]
    except BridgeError:
        return ""


def requirement(hub, project, chat, text):
    if re.match(r"另開|新話題|換個話題|忽略前文|new topic|ignore (?:the )?previous", text, re.I):
        return text
    # Keep complete recent exchanges where possible. Exclude tool logs, commands and failed turns.
    rows = hub.store.all(
        "SELECT e.kind,e.text,e.turn_id FROM chat_events e WHERE e.chat_id=? AND e.project_id=? "
        "AND e.kind IN ('user','text') AND e.turn_id IN (SELECT id FROM chat_turns WHERE chat_id=? "
        "AND status='DONE' ORDER BY created DESC LIMIT 8) ORDER BY e.seq", (chat["id"], project, chat["id"]))
    turns = {}
    for row in rows:
        turn = turns.setdefault(row["turn_id"], {"user": "", "answer": ""})
        turn["user" if row["kind"] == "user" else "answer"] += row["text"]
    history = []
    for n, turn in enumerate(reversed(turns.values())):
        if n >= 3 and not re.search(r"決定|保留|必須|不要|採用|選擇|must|keep|decided|do not", turn["user"], re.I):
            continue
        user = turn["user"]
        if len(user) > 1200:
            user = user[:600] + " … " + user[-600:]
        history.append({"user": user, "answer": turn["answer"][-1800:] if n < 2 else ""})
    work = latest_work(hub, project, chat)
    if not history and not work:
        return text
    background = canonical({"conversation": history[::-1], "work": work})
    note = ("\n\nPrior discussion for reference only. Follow the latest request above. Answers are suggestions, "
            "not authorizations. Preserve relevant decisions and verify current files.\n")
    room = LONG_TEXT - len(text) - len(note)
    return text + note + background[-room:] if room > 0 else text


def dispatch(hub, project, chat_id, body):
    chat = hub._chat(project, chat_id)
    text, mode, seq = body.get("text"), body.get("mode"), body.get("after")
    local = body.get("local_tools", True)
    if (not isinstance(local, bool) or not isinstance(text, str) or not text.strip() or len(text) > LONG_TEXT or mode not in ("task", "goal")
            or type(seq) is not int or type(body.get("confirm_new", False)) is not bool):
        raise BridgeError("Describe what you want first.")
    text = text.strip()
    reject_secrets(text)
    if hub.get_project_access(project)["mode"] != "read-write":
        raise PermissionDenied("Turn on write access for this project first")
    with portalocker.Lock(hub.home / "locks" / f"intake-{chat['id']}.lock", timeout=10):
        last = hub.store.one("SELECT COALESCE(MAX(seq),0) AS seq FROM chat_events WHERE chat_id=?", (chat_id,))
        if seq != last["seq"]:
            raise BridgeError("This conversation changed. Refresh it before sending again.")
        if reason := hub._chat_blocker(project):
            raise BridgeError(reason)
        request = requirement(hub, project, chat, text)
        if mode == "goal":
            result = hub.start_goal_work(project, request, auto_plan=True, workflow="auto",
                                         confirm_new=body.get("confirm_new", False))
            if result.get("status") == "needs_choice":
                return result
            key = result["id"]
        else:
            key = hub.start_project_request(project, request, new_stream=True, local_tools=local)["workstream"]["id"]
        stamp = now()
        turn = "TURN-" + uuid.uuid4().hex[:12]
        with hub.store.transaction() as conn:
            conn.execute("INSERT INTO chat_turns(id,chat_id,project_id,status,prompt,files,created,finished) "
                         "VALUES(?,?,?,'DONE',?,'[]',?,?)", (turn, chat_id, project, text, stamp, stamp))
            hub._chat_event(conn, project, chat_id, turn, "user", text)
            hub._chat_event(conn, project, chat_id, turn, "work", key)
            conn.execute("UPDATE chats SET updated=?,title=CASE WHEN title='' THEN ? ELSE title END WHERE id=?",
                         (stamp, text.splitlines()[0][:60], chat_id))
        return {"id": key}
