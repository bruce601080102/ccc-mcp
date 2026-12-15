"""Local defaults, frozen goal settings and reported-token accounting."""

import json
from statistics import median

from ..infra.errors import BridgeError
from .flows import _BIG, _SECURITY, _SMALL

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
        small = len(text) < 160 and _SMALL.search(text) and not (_BIG.search(text) or _SECURITY.search(text))
        mode = "quick" if small else "standard"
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


def caps(mode, size):
    return {"max_agent_dispatches": min(100, 12 * size),
            "max_wall_clock_minutes": min(240, 30 * size),
            "max_attempts_per_phase": 2 if mode == "quick" else 3}


def token_status(store, project, goal, conn=None, *, history=False):
    limit = frozen(store, project, goal, conn)["token_limit"]
    if not limit and not history:
        return None
    query = """SELECT json_extract(e.result,'$.invocation') AS info FROM agent_executions e
        JOIN goal_phase_runs r ON e.project_id=r.project_id AND e.task_id=r.task_id
        WHERE r.project_id=?1 AND r.goal_id=?2 AND e.status NOT IN ('RUNNING','QUEUED')
        UNION ALL SELECT json_extract(result,'$.invocation') FROM agent_executions
        WHERE project_id=?1 AND task_id=?2||'-SECURITY' AND status NOT IN ('RUNNING','QUEUED')
        UNION ALL SELECT invocation FROM goal_plan_runs WHERE project_id=?1 AND goal_id=?2 AND finished IS NOT NULL
        UNION ALL SELECT invocation FROM goal_phase_repairs WHERE project_id=?1 AND goal_id=?2 AND finished IS NOT NULL"""
    rows = conn.execute(query, (project, goal)) if conn else store.all(query, (project, goal))
    total = missing = 0
    for row in rows:
        data = json.loads(row["info"] or "{}") or {}
        current = ((data.get("usage") or {}).get("canonical") or {}).get("fields")
        for fields in [*data.get("prior_usage", []), current]:
            values = [(fields or {}).get(k) for k in ("input_uncached", "cache_read", "cache_write",
                                                       "output_visible", "reasoning")]
            known = [v for v in values if type(v) is int and v >= 0]
            total += sum(known)
            missing += int(not known)
    return {"used": total, "max": limit, "missing": missing, "left": max(0, (limit or 0) - total)}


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
        counts = token_status(store, project, row["goal_id"], history=True)
        if not counts["missing"] and counts["used"]:
            complete.append(counts["used"])
    return {"runs": len(rows), "minutes": round(median(row["seconds"] for row in rows) / 60, 1),
            "tokens": int(median(complete)) if len(complete) >= 3 else None, "measured": len(complete)}
