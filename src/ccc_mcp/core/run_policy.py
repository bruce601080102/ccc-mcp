"""Local defaults, frozen goal settings and reported-token accounting."""

import json
from statistics import median

from ..infra.errors import BridgeError
from ..infra.telemetry import invocation_counts, token_counts
from .flows import small_change

MODES = ("standard", "quick", "custom", "auto")


def settings(mode, token_limit=None, required=None):
    if mode not in MODES:
        raise BridgeError("Choose Quick, Standard, Automatic selection or Autonomous.")
    if token_limit is not None and (type(token_limit) is not int or not 1 <= token_limit <= 10**9):
        raise BridgeError("Enter a whole number from 1 to 1000000000 for the token limit.")
    if required is not None and not isinstance(required, dict):
        raise BridgeError("Choose installed tools in Quick or Standard mode.")
    return {"mode": mode, "required": required or {}, "token_limit": token_limit}


def resolve(store, project, text, mode=None, token_limit=None, required=None):
    default = defaults(store, project)
    mode = default["mode"] if mode is None else mode
    if mode == "auto":
        mode = "quick" if small_change(text) else "standard"
    policy = settings(mode, token_limit, required)
    if default["token_limit"]:
        policy["token_limit"] = min(token_limit or default["token_limit"], default["token_limit"])
    return policy


def defaults(store, project):
    for key in ("goal-default:" + project, "goal-default"):
        row = store.one("SELECT value FROM operator_settings WHERE key=?", (key,))
        if row:
            return settings(**json.loads(row["value"]))
    return settings("standard")


def save_defaults(store, project, mode, token_limit):
    key = "goal-default:" + project if project else "goal-default"
    if mode == "inherit":
        store.execute("DELETE FROM operator_settings WHERE key=?", (key,))
        return
    value = settings(mode, token_limit)
    store.execute("INSERT INTO operator_settings(key,value) VALUES (?,?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))


def frozen(store, project, goal, conn=None):
    query = ("SELECT detail FROM goal_events WHERE project_id=? AND goal_id=? "
             "AND kind='goal_created' ORDER BY seq LIMIT 1")
    row = conn.execute(query, (project, goal)).fetchone() if conn else store.one(query, (project, goal))
    return from_event(json.loads(row["detail"]) if row else {})


def from_event(data):
    return settings(data.get("mode", "custom"), data.get("token_limit"), data.get("required"))


def caps(mode):
    return {"max_agent_dispatches": 0,
            "max_wall_clock_minutes": 0,
            "max_attempts_per_phase": 0}


def accounting(store, project, goal, conn=None):
    """One ledger for limits, phase history, and the console. Never store prompts here."""
    query = """SELECT json_extract(e.result,'$.invocation') AS info,e.id,'phase' AS kind
        FROM agent_executions e JOIN goal_phase_runs r ON e.project_id=r.project_id AND e.task_id=r.task_id
        WHERE r.project_id=?1 AND r.goal_id=?2 AND e.status NOT IN ('RUNNING','QUEUED')
        UNION ALL SELECT json_extract(result,'$.invocation'),id,'security' FROM agent_executions
        WHERE project_id=?1 AND task_id=?2||'-SECURITY' AND status NOT IN ('RUNNING','QUEUED')
        UNION ALL SELECT invocation,NULL,'planning' FROM goal_plan_runs
        WHERE project_id=?1 AND goal_id=?2 AND finished IS NOT NULL AND (adapter='real' OR invocation IS NOT NULL)
        UNION ALL SELECT invocation,NULL,'repair' FROM goal_phase_repairs
        WHERE project_id=?1 AND goal_id=?2 AND finished IS NOT NULL AND invocation IS NOT NULL
        UNION ALL SELECT c.invocation,NULL,'experience_' || c.stage FROM experience_calls c
        JOIN experience_runs x ON x.id=c.run_id WHERE x.project_id=?1 AND x.kind='goal' AND x.work_id=?2
        UNION ALL SELECT detail,NULL,kind FROM goal_events
        WHERE project_id=?1 AND goal_id=?2 AND kind IN ('plain_usage','translation_usage','probe_usage')"""
    rows = conn.execute(query, (project, goal)) if conn else store.all(query, (project, goal))
    spent = {"steps": 0, "without": 0, "input": 0, "cached": 0, "output": 0}
    costs, executions = {}, {}
    launches = estimated = incomplete = 0
    for row in rows:
        data = json.loads(row["info"] or "{}") or {}
        counts = invocation_counts(data)
        if row["kind"] in ("planning", "repair") and not any(counts) and not data.get("cli_invoked") and data:
            continue
        launches += data.get("cli_starts") or 0
        measured = [part for part in counts if part is not None]
        amount = sum(part["total"] for part in measured)
        if row["id"] and len(measured) == len(counts) and not any(c["incomplete"] for c in measured):
            executions[row["id"]] = amount
        if measured:
            costs[row["kind"]] = costs.get(row["kind"], 0) + amount
        spent["without"] += len(counts) - len(measured)
        spent["steps"] += len(measured)
        for part in measured:
            estimated += int(part["estimated"])
            incomplete += int(part["incomplete"])
            for key in ("input", "cached", "output"):
                spent[key] += part[key] or 0
    return {"spent": spent, "costs": costs, "executions": executions, "cli_starts": launches,
            "estimated": estimated, "incomplete": incomplete}


def token_status(store, project, goal, conn=None, *, history=False, ledger=None):
    limit = frozen(store, project, goal, conn)["token_limit"]
    if not limit and not history:
        return None
    ledger = ledger or accounting(store, project, goal, conn)
    total = sum(ledger["costs"].values())
    return {"used": total, "max": limit, "missing": ledger["spent"]["without"], "left": max(0, (limit or 0) - total)}


def history(store, project):
    """Real, completed runs only. Never extrapolate missing usage as zero."""
    rows = store.all(
        "SELECT g.goal_id, g.active_seconds + COALESCE(SUM(r.active_seconds),0) AS seconds "
        "FROM goal_runs g LEFT JOIN goal_phase_runs r ON r.project_id=g.project_id AND r.goal_id=g.goal_id "
        "WHERE g.project_id=? AND g.status='PASSED' AND g.adapter='real' GROUP BY g.id "
        "ORDER BY g.finished DESC LIMIT 8", (project,))
    if len(rows) < 3:
        return None
    complete = []
    for row in rows:
        ledger = accounting(store, project, row["goal_id"])
        counts = token_status(store, project, row["goal_id"], history=True, ledger=ledger)
        if not counts["missing"] and not ledger["incomplete"] and counts["used"]:
            complete.append(counts["used"])
    return {"runs": len(rows), "minutes": round(median(row["seconds"] for row in rows) / 60, 1),
            "tokens": int(median(complete)) if len(complete) >= 3 else None, "measured": len(complete)}


def _reference(rows, goal):
    """Compare a repeat of the last measured step to recent calls of the same kind."""
    samples = {}
    latest = next((row for row in rows if row["goal_id"] == goal), None)
    if not latest:
        return None
    key = None
    for row in rows:
        data = json.loads(row["info"] or "{}") or {}
        usage = data.get("usage") or {}
        identity = usage.get("identity") or {}
        if identity.get("status") == "MISMATCH":
            continue
        model = identity.get("matched") or (data.get("requested") or {}).get("model")
        if not model or not isinstance(model, str):
            continue
        group = (row["agent"], row["role"], model)
        if row is latest:
            key = group
        count = token_counts(usage)
        if count and count["total"] and (not count["incomplete"] or "status" not in usage["canonical"]):
            samples.setdefault(group, []).append(count["total"])
    recent = samples.get(key, [])[:12]
    if len(recent) >= 3:
        return {"agent": key[0], "role": key[1], "model": key[2],
                "samples": len(recent), "median": int(median(recent))}


def insights(store, project, goal, ledger):
    current = token_status(store, project, goal, history=True, ledger=ledger)
    incomplete, estimated = ledger["incomplete"], ledger["estimated"]
    total, missing = current["used"], current["missing"]
    seen = {goal}
    parent = oldest = goal
    restarts = continuations = 0
    while True:
        row = store.one("SELECT detail FROM goal_events WHERE project_id=? AND goal_id=? "
                        "AND kind='goal_restarted_from' ORDER BY seq LIMIT 1", (project, parent))
        if not row:
            break
        link = json.loads(row["detail"])
        parent = link.get("goal_id")
        if not parent or parent in seen:
            break
        seen.add(parent)
        oldest = parent
        continuations += int(bool(link.get("continued")))
        restarts += int(not link.get("continued"))
        earlier = accounting(store, project, parent)
        previous = token_status(store, project, parent, history=True, ledger=earlier)
        incomplete += earlier["incomplete"]
        estimated += earlier["estimated"]
        total += previous["used"]
        missing += previous["missing"]
    reference = None
    if current["max"] and current["left"] and current["used"]:
        rows = store.all(
            "SELECT goal_id,agent,role,json_extract(raw,path) AS info FROM ("
            "SELECT r.goal_id,e.agent,e.role,e.finished,e.result AS raw,'$.invocation' AS path "
            "FROM agent_executions e JOIN goal_phase_runs r ON e.project_id=r.project_id AND e.task_id=r.task_id "
            "WHERE e.project_id=?1 AND e.adapter='real' AND e.finished IS NOT NULL "
            "UNION ALL SELECT goal_id,provider,'planning',finished,invocation,'$' FROM goal_plan_runs "
            "WHERE project_id=?1 AND adapter='real' AND finished IS NOT NULL ORDER BY finished DESC LIMIT 120) "
            "ORDER BY finished DESC",
            (project,))
        reference = _reference(rows, goal)
    start = store.one("SELECT created FROM goals WHERE project_id=? AND id=?", (project, oldest))
    return {"started": start["created"] if start else None, "token_limit": current if current["max"] else None, "reference": reference,
            "lineage": {"restarts": restarts, "continuations": continuations, "used": total,
                        "current": current["used"], "missing": missing, "incomplete": incomplete, "estimated": estimated}}
