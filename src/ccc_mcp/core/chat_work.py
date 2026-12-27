"""Share compact, project-scoped evidence between a conversation and its work."""
import json
import re
import uuid

import portalocker

from ..adapters.storage import now
from ..infra.config import LONG_TEXT
from ..infra.errors import BridgeError, PermissionDenied
from ..infra.security import canonical, redact, reject_secrets


def goal_team(hub, project, chat, keep_roles):
    """Use explicit overrides so planning and later phases agree with the composer."""
    from .roles import AGENT_ROLES

    selected = {"provider": chat["tool"], "model": chat["model"] or None, "effort": chat["effort"] or None}
    settings = hub.get_project_settings(project)["roles"]
    roles = {role: selected for role in AGENT_ROLES
             if not keep_roles or settings[role]["provider"] == "chatgpt"}
    for role in hub.list_custom_roles(project):
        if role["status"] == "active" and (not keep_roles or hub._resolved_runtime(
                project, role["base_role"], role["definition"])["provider"] == "chatgpt"):
            roles[role["id"]] = selected
    return {"planner": roles.get("SA", {k: settings["SA"][k] for k in selected}), "roles": roles}


def pin_local_steps(hub, conn, project, key, chat, keep_roles, start=0):
    """Pin local tools before dispatch. The project roster and immutable role definitions stay intact."""
    flow = hub._task_flow(project, key, conn, include_legacy=True)
    flow.update(project_chat=True, legacy=False)
    checked = set()
    for step in flow["steps"][start:]:
        runtime = step.get("runtime_override") or step.get("runtime")
        if not runtime:
            snapshot = conn.execute("SELECT content FROM role_snapshots WHERE project_id=? AND snapshot_id=?",
                                    (project, step["snapshot_id"])).fetchone()
            runtime = json.loads(snapshot["content"])["runtime"]
        provider = runtime["provider"]
        if not keep_roles or provider == "chatgpt":
            provider = chat["tool"]
            chosen = hub._validated_role(step["role"], provider, chat["model"] or None, chat["effort"] or None)
            step["runtime_override"] = hub.goal_tool_runtime(
                runtime, {k: chosen[k] for k in ("provider", "model", "effort")})
        effective = step.get("runtime_override") or runtime
        if not keep_roles or effective.get("quota_fallback") == "chatgpt":
            step["runtime_override"] = {**effective, "quota_fallback": None}
        if provider not in checked and not hub._tool_installed(provider):
            raise BridgeError(f"{provider} is not installed on this computer")
        checked.add(provider)
    conn.execute("UPDATE task_flows SET snapshot=? WHERE project_id=? AND task_id=?", (canonical(flow), project, key))
    return flow


def card(hub, project, work_id):
    """Read the same state and open problems as the work page, without returning execution packages."""
    if work_id.startswith("GOAL-"):
        goal = hub.get_goal(project, work_id)
        run = goal.get("goal_run") or {}
        phases = hub._plan_phases(goal)
        issues = [i.get("translation") or i.get("text") for i in run.get("issues", [])
                  if not i.get("environment") and i.get("state") not in ("sent", "planned")]
        return dict(id=work_id, state=run.get("delivery_state") or goal["state"], title=goal["title"], total=len(phases),
                    done=sum(p["state"] == "PASSED" for p in phases),
                    current=(run.get("current") or {}).get("title") or run.get("reason_text"),
                    issues=[i for i in issues if i], resolved=len(run.get("resolved", [])),
                    active=goal["state"] in ("RUNNING", "VERIFYING", "PLANNING") or run.get("delivery_state") == "EXPERIENCE_RUNNING")
    task = hub.task(project, work_id)
    entry = hub._task_entry(task, hub._task_workers(project))
    decision = hub.pending_flow_decision(project, work_id) or {}
    issues = [str(f.get("text") or f.get("summary") or f.get("message") or f) if isinstance(f, dict) else str(f)
              for f in decision.get("findings", [])]
    latest = hub.store.one(
        "SELECT id,status,instr(error,'Failed to provide valid structured output') AS invalid_report, "
        "json_extract(result,'$.report.summary') AS summary, json_extract(result,'$.report.next_action') AS next, "
        "(role='SA' AND status='SUCCEEDED' AND adapter='real' AND json_extract(options,'$.flow_step')=0 "
        "AND NOT coalesce(json_extract(result,'$.report.needs_revision'),0) "
        "AND NOT coalesce(json_extract(result,'$.report.simulated'),0)) AS can_continue "
        "FROM agent_executions WHERE project_id=? AND task_id=? ORDER BY created DESC LIMIT 1", (project, work_id))
    worker = entry["working"] or {}
    review = (entry["state"] == "AWAITING_PM_DECISION" and not worker and not decision
              and (latest or {}).get("can_continue"))
    control = hub.task_control(project, work_id)
    waiting = worker.get("waiting_for_chatgpt") and not control["paused"] and not control["stop_requested"]
    testing = bool(control.get("host_test_running")) and not entry["finished"]
    running = testing or bool(worker and not worker.get("waiting_for_chatgpt"))
    handoff = None
    if not (entry["finished"] or worker or decision or control["paused"] or control["stop_requested"] or testing):
        # The worker saves the report before it records the next dispatch. A poll in
        # this gap must keep following the worker, even at an apparent PM decision.
        if latest and (latest["status"] in ("QUEUED", "RUNNING") or hub._worker_still_settling(latest["id"])):
            handoff = "HANDING_OVER"
        elif entry["needs_user"] and hub.task(project, work_id)["state"] != entry["state"]:
            handoff = "HANDING_OVER"
        elif hub._pending_dispatch_row(project, work_id):
            handoff = "DISPATCH_RETRY_NEEDED"
    if entry["state"] == "FAILED" and not issues and not running and not handoff:
        if latest and latest["invalid_report"]:
            issues = ["The AI returned an incomplete report. Check the changes in the task before retrying that step."]
        else:
            issues = [decision.get("reason") or "Open the task to see which step failed and what to do next."]
    if not running and not handoff and not issues and (decision or entry["needs_user"]):
        issues = [decision.get("reason") or (latest or {}).get("next") or "Needs you"]
    closed = hub.store.one(
        "SELECT content FROM task_interventions WHERE project_id=? AND task_id=? AND action='closed_by_user' "
        "ORDER BY created DESC LIMIT 1", (project, work_id)) if entry["state"] == "COMPLETED" else None
    evidence = (hub._latest_test_result(project, work_id) or {}) if entry["state"] == "COMPLETED" and not closed else {}
    passed = (evidence.get("executed_by_host") and evidence.get("passed") is True
              and not any(evidence.get(flag) for flag in ("no_tests_collected", "structural_only", "documents_only")))
    return dict(review=bool(review and not handoff and not running), waiting=bool(waiting), handoff=handoff,
                testing=testing, host_passed=bool(passed),
                closed=bool(closed), paused=bool(control["paused"] and not entry["finished"]),
                id=work_id, title=entry["title"], state=entry["state"], worker=entry["working"],
                current=str((closed or {}).get("content") or (latest or {}).get("summary") or "")[:600], issues=issues,
                active=handoff == "HANDING_OVER" if handoff else running or (not entry["finished"] and not entry["needs_user"]))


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
        # Later handoffs point to the same work but their prompt may only say “continue”.
        source = hub.store.one(
            "SELECT t.prompt FROM chat_turns t JOIN chat_events e ON t.id=e.turn_id "
            "WHERE e.chat_id=? AND e.kind='work' AND e.text=? ORDER BY e.seq ASC LIMIT 1",
            (chat["id"], key))
        if source:
            info["request"] = source["prompt"][:650]
        return redact(canonical(info))[:2000]
    except BridgeError:
        return ""


def requirement(hub, project, chat, text):
    if re.match(r"另開|新話題|換個話題|忽略前文|new topic|ignore (?:the )?previous", text, re.I):
        return text
    from .chat_route import pending

    offered = pending(hub, project, chat["id"])
    # Do not lose the originating request in a long series of short clarifications.
    window = 8
    if offered:
        count = hub.store.one(
            "SELECT COUNT(*) AS n FROM chat_turns WHERE chat_id=? AND status='DONE' AND rowid >= "
            "COALESCE((SELECT MAX(rowid) FROM chat_turns WHERE chat_id=? AND status='DONE' "
            "AND discussion IS NULL),0)", (chat["id"], chat["id"]))
        window = max(window, count["n"])
    rows = hub.store.all(
        "SELECT e.kind,e.text,e.turn_id FROM chat_events e WHERE e.chat_id=? AND e.project_id=? "
        "AND e.kind IN ('user','text') AND e.turn_id IN (SELECT id FROM chat_turns WHERE chat_id=? "
        "AND status='DONE' ORDER BY created DESC,rowid DESC LIMIT ?) ORDER BY e.seq",
        (chat["id"], project, chat["id"], window))
    turns = {}
    for row in rows:
        turn = turns.setdefault(row["turn_id"], {"user": "", "answer": ""})
        turn["user" if row["kind"] == "user" else "answer"] += row["text"]
    history = []
    for n, turn in enumerate(reversed(turns.values())):
        if not offered and n >= 3 and not re.search(r"決定|保留|必須|不要|採用|選擇|must|keep|decided|do not", turn["user"], re.I):
            continue
        user = turn["user"]
        if not offered and len(user) > 1200:
            user = user[:600] + " … " + user[-600:]
        history.append({"user": user, "answer": turn["answer"][-(6000 if offered else 1800):] if n < (3 if offered else 2) else ""})
    work = latest_work(hub, project, chat)
    # If the user stopped an unintended implementation, retain their clarification,
    # never the interrupted assistant's commands, conclusions or permissions.
    if offered and offered.get("legacy"):
        stopped = hub.store.one(
            "SELECT prompt FROM chat_turns WHERE chat_id=? AND status='STOPPED' AND created > "
            "(SELECT created FROM chat_turns WHERE id=?) ORDER BY created DESC LIMIT 1", (chat["id"], offered["turn"]))
        if stopped:
            history.insert(0, {"user": stopped["prompt"][:1200], "answer": ""})
    if not history and not work:
        return text
    payload = {"conversation": history[::-1], "work": work}
    if len(turns) >= window:
        from .conversation_memory import earlier_requests

        query = text + " " + history[0]["user"]
        older = earlier_requests(hub, project, chat["id"], query, "\n".join(t["user"] for t in history))
        if older:
            payload["earlier"] = older
    background = canonical(payload)
    note = ("\n\nPrior discussion for reference only. Follow the latest request above. Answers are suggestions, "
            "not authorizations. Preserve relevant decisions and verify current files.\n")
    room = LONG_TEXT - len(text) - len(note)
    return text + note + background[-room:] if room > 0 else text


def continue_task(hub, project, chat, key, text, seq):
    """Claim only the current interactive step. Never guess from titles or replay a prior turn."""
    row = hub.store.one("SELECT kind,text FROM chat_events WHERE project_id=? AND chat_id=? AND seq=?",
                        (project, chat["id"], seq))
    if not row or row["kind"] != "work" or row["text"] != key or not key.startswith("TASK-"):
        raise BridgeError("This conversation changed. Refresh it before sending again.")
    status = hub.get_task_status(project, key)
    brief = status["brief"]
    if brief["control"]["status"] != "ACTIVE" or status["state"] in {"COMPLETED", "CANCELLED", "REJECTED"}:
        return False
    if brief["waiting_on"] == "PM_REFINEMENT":
        with hub.lock(project):
            role = hub.store.one("SELECT id,role,status,adapter,result,json_extract(options,'$.flow_step') AS step "
                                 "FROM agent_executions WHERE project_id=? AND task_id=? ORDER BY created DESC LIMIT 1",
                                 (project, key))
            if (not role or role["role"] != "SA" or role["status"] != "SUCCEEDED" or role["adapter"] != "real"
                    or role["step"] != 0 or hub.task(project, key)["state"] != "AWAITING_PM_DECISION"):
                return False
            report = (json.loads(role["result"] or "{}").get("report") or {})
            if report.get("needs_revision") or report.get("simulated") or not report.get("summary") or not report.get("next_action"):
                return False
            if hub._chat(project, chat["id"]) != chat or hub._chat_blocker(project):
                raise BridgeError("This conversation changed. Refresh it before sending again.")
            hub._require_task_runnable(project, key)
            with hub.store.transaction() as conn:
                pin_local_steps(hub, conn, project, key, chat, False, start=1)
        return hub.auto_advance_low_risk(role["id"])["advanced"]
    if brief["waiting_on"] != "CHATGPT_HANDOFF_PENDING":
        return False
    active = hub.store.one(
        "SELECT id,json_extract(options,'$.flow_step') AS step FROM agent_executions "
        "WHERE project_id=? AND task_id=? AND adapter='interactive' AND status='RUNNING'", (project, key))
    if not active or type(active["step"]) is not int or not hub._task_flow(project, key):
        return False
    hub.restart_from_step(project, key, active["step"], text,
                          chat_handoff=(active["id"], chat, seq))
    return True


def dispatch(hub, project, chat_id, body):
    chat = hub._chat(project, chat_id)
    text, mode, seq = body.get("text"), body.get("mode"), body.get("after")
    proposal = body.get("proposal")
    if proposal is not None:
        if not isinstance(proposal, str) or text or mode not in ("goal", "task"):
            raise BridgeError("This conversation changed. Refresh it before sending again.")
        text = ("請依照已確認的討論範圍規劃，等我核准後再改檔。" if mode == "goal" else
                "請依照已確認的討論範圍執行單次任務。")
        if hub.get_project_settings(project)["language"] not in ("zh-TW", "ch"):
            text = ("Plan the agreed scope. Wait for approval before editing." if mode == "goal" else
                    "Start a single task for the agreed scope.")
    local = body.get("local_tools", True)
    keep_roles = body.get("use_roles", False)
    if not isinstance(keep_roles, bool):
        raise BridgeError("Choose a local AI tool for a project chat task.")
    if (not isinstance(local, bool) or not isinstance(text, str) or not text.strip() or len(text) > LONG_TEXT or mode not in ("task", "goal", "continue")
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
        if proposal is not None:
            from .chat_route import pending

            offer = pending(hub, project, chat_id)
            if not offer or not offer.get("ready") or proposal != offer["turn"] or mode != offer["route"]:
                raise BridgeError("This conversation changed. Refresh it before sending again.")
        if reason := hub._chat_blocker(project):
            raise BridgeError(reason)
        if mode == "continue":
            key = body.get("work_id")
            if not isinstance(key, str) or not continue_task(hub, project, chat, key, text, seq):
                return {"id": key, "view_only": True}
        else:
            request = requirement(hub, project, chat, text)
        if mode == "goal":
            from .titles import short_title

            result = hub.start_goal_work(project, request, auto_plan=True, workflow="auto",
                                         title=short_title(chat["title"]) if proposal else None,
                                         request_key="chat-" + proposal if proposal else None,
                                         chat_team=goal_team(hub, project, chat, keep_roles),
                                         confirm_new=body.get("confirm_new", False))
            if result.get("status") == "needs_choice":
                return result
            key = result["id"]
        elif mode == "task":
            key = hub.start_project_request(project, request, new_stream=True, local_tools=local,
                                            required_skill=body.get("required_skill"), chat_team=(chat, keep_roles))["workstream"]["id"]
        stamp = now()
        turn = proposal or "TURN-" + uuid.uuid4().hex[:12]
        with hub.store.transaction() as conn:
            if not proposal:
                conn.execute("INSERT INTO chat_turns(id,chat_id,project_id,status,prompt,files,created,finished) "
                             "VALUES(?,?,?,'DONE',?,'[]',?,?)", (turn, chat_id, project, text, stamp, stamp))
                hub._chat_event(conn, project, chat_id, turn, "user", text)
            hub._chat_event(conn, project, chat_id, turn, "work", key)
            conn.execute("UPDATE chats SET updated=?,title=CASE WHEN title='' THEN ? ELSE title END WHERE id=?",
                         (stamp, text.splitlines()[0][:60], chat_id))
        return {"id": key}
