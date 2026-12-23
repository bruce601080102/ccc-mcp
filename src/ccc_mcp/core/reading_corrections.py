"""Resolve the scope of a document correction without rewriting its original goal or approved plan."""

import json
import re

from ..infra.errors import BridgeError
from ..infra.security import digest, reject_secrets
from . import experience_actions as actions
from . import experience_store


def selected(row, data, goal):
    marks = data.get("backlog", {})
    return [
        g[0]
        for g in actions.groups(data.get("issues", []))
        if marks.get(actions.group_key(row, g[0]), {}).get("solver") == goal
    ]


def scope(row, data, original, old, goal):
    """A single-card request must not expand to unrelated new findings."""
    chosen = selected(original, old, goal)
    all_items = len(chosen) == len(actions.groups(old["issues"]))
    marks = data.get("backlog", {})
    result = []
    for group in actions.groups(data.get("issues", [])):
        issue = group[0]
        key = actions.group_key(row, issue)
        mark = marks.get(key, {})
        if mark and mark.get("solver") != goal:
            continue
        if (
            mark
            or all_items
            or any(
                prev.get("document") == issue.get("document")
                and (
                    prev["observed"] == issue["observed"]
                    or (
                        prev.get("position")
                        and prev["position"] == issue.get("position")
                        and prev["type"] == issue["type"]
                    )
                )
                for prev in chosen
            )
        ):
            result.append((key, issue))
    return result


def source(conn, project, goal):
    rows = conn.execute(
        "SELECT * FROM experience_runs r WHERE project_id=? AND EXISTS "
        "(SELECT 1 FROM json_each(r.report,'$.backlog') b WHERE json_extract(b.value,'$.solver')=?) "
        "ORDER BY started,rowid",
        (project, goal),
    )
    original = rows.fetchone()
    if not original:
        return None
    old = json.loads(original["report"])
    if not any(i.get("document") for i in selected(original, old, goal)):
        return None
    row = conn.execute(
        "SELECT * FROM experience_runs WHERE project_id=? AND kind=? AND work_id=? AND source=? "
        "AND status IN ('done','reused') ORDER BY started DESC,rowid DESC LIMIT 1",
        (project, original["kind"], original["work_id"], original["source"]),
    ).fetchone()
    if not row:
        return None
    data = json.loads(row["report"])
    return row, data, scope(row, data, original, old, goal)


def refresh_links(hub, run, report):
    """Transfer only the check's scope. Keep other solvers and explicit dismissals."""
    row = hub.store.one("SELECT * FROM experience_runs WHERE id=?", (run,))
    if not row or not report.get("backlog"):
        return
    project = row["project_id"]
    with hub.store.connect() as conn:
        for goal in {m.get("solver") for m in report["backlog"].values()} - {None}:
            link = source(conn, project, goal)
            if not link:
                continue
            previous, data, _ = link
            if previous["kind"] != row["kind"] or previous["work_id"] != row["work_id"]:
                continue
            if not selected(previous, data, goal):
                continue
            if conn.execute(
                "SELECT 1 FROM goal_plan_runs WHERE project_id=? AND goal_id=?", (project, goal)
            ).fetchone():
                continue
            for key, _ in scope(row, report, previous, data, goal):
                report["backlog"].setdefault(key, {"solver": goal})


def project_goal(hub, conn, goal):
    """Compute the effective draft; freeze the selected evidence when planning starts."""
    if not goal["requirement"].startswith(
        ("請修正下列問題", "Fix the following issues")
    ) and not goal["title"].startswith(("修正體驗檢查發現的問題", "Fix first-use issues")):
        return goal
    project, key = goal["project_id"], goal["id"]
    link = source(conn, project, key)
    if not link:
        return goal
    row, data, pairs = link
    snapshot = conn.execute(
        "SELECT detail FROM goal_events WHERE project_id=? AND goal_id=? "
        "AND kind='reading_scope' ORDER BY seq DESC LIMIT 1",
        (project, key),
    ).fetchone()
    if snapshot:
        saved = json.loads(snapshot["detail"])
        goal.update(requirement=saved["requirement"], reading_run=saved["run"])
        if saved["run"] != row["id"] and data.get("evidence") != saved["run"]:
            goal["reading_update"] = row["id"]
        return goal
    first = conn.execute(
        "SELECT created FROM goal_plan_runs WHERE project_id=? AND goal_id=? ORDER BY seq LIMIT 1",
        (project, key),
    ).fetchone()
    if first or goal["current_version"]:
        original = conn.execute(
            "SELECT id FROM experience_runs r WHERE project_id=? AND EXISTS "
            "(SELECT 1 FROM json_each(r.report,'$.backlog') b WHERE json_extract(b.value,'$.solver')=?) "
            "ORDER BY started,rowid LIMIT 1",
            (project, key),
        ).fetchone()
        if original and original[0] != row["id"]:
            goal["reading_update"] = row["id"]
        return goal
    goal["reading_run"] = row["id"]
    goal["reading_empty"] = not pairs
    if pairs:
        # Do not rewrite an unchanged handoff, especially instructions typed by the operator.
        if not conn.execute(
            "SELECT 1 FROM experience_runs r WHERE project_id=? AND kind=? AND work_id=? "
            "AND started<? AND EXISTS (SELECT 1 FROM json_each(r.report,'$.backlog') b "
            "WHERE json_extract(b.value,'$.solver')=?)",
            (project, row["kind"], row["work_id"], row["started"], key),
        ).fetchone():
            return goal
        goal["requirement"] = requirement(hub, row, data, pairs, goal["requirement"])
    else:
        goal["requirement"] = (
            "The latest check has no remaining issues."
            if goal["requirement"].startswith("Fix ")
            else "最新檢查沒有待修正的問題。"
        )
    goal["title"] = re.sub(r"\d+(?=[）)]$)", str(len(pairs)), goal["title"])
    return goal


def requirement(hub, row, data, pairs, original):
    folder = experience_store.folder(hub.home, row["project_id"], data.get("evidence", row["id"]))
    header, *entries = re.split(r"\n(?=\d+\. \[)", original)
    lines = [header.strip()]
    # Preserve unrelated requests if the operator combined several tasks in the backlog.
    same = f"[{row['work_id']} / 體驗檢查]"
    instructions = []
    for entry in entries:
        if same not in entry.splitlines()[0]:
            lines.append(entry)
        else:
            instructions.extend(
                line
                for line in entry.splitlines()
                if line.startswith(("   做法：", "   Do it this way: "))
            )
    for idx, (_, item) in enumerate(pairs, 1):
        lines.append(f"\n{idx}. [{row['work_id']} / 體驗檢查] {item['type']} · {item['observed']}")
        lines.extend(
            s for s in (item.get("reader_note"), item.get("steps"), item.get("expected")) if s
        )
        for pic in actions.pictures(item):
            name = pic.get("shot")
            if not name:
                continue
            try:
                hub.experience_picture(row["project_id"], row["id"], name)
            except BridgeError:
                continue
            lines.append(str(folder / name))
    return "\n".join([*lines, *dict.fromkeys(instructions)])


def adopt(hub, project, goal, run):
    """A new draft leaves a running or signed plan and its original evidence intact."""
    with hub._check_lock(project):
        with hub.store.connect() as conn:
            current = hub._goal(conn, project, goal)
            link = source(conn, project, goal)
        if not link or current.get("reading_update") != run or link[0]["id"] != run or not link[2]:
            raise BridgeError(actions.STALE)
        row, data, pairs = link
        actions.checked_row(hub, project, run)
        text = requirement(hub, row, data, pairs, current["requirement"])
        title = re.sub(r"\d+(?=[）)]$)", str(len(pairs)), current["title"])
        made = hub.create_goal(
            project, text, title=title, request_key="reading-" + digest((goal + run).encode())[:32]
        )
        for key, _ in pairs:
            data.setdefault("backlog", {})[key] = {"solver": made["id"]}
        actions.save_action(hub, row, data)
        return {"goal_id": made["id"]}


def freeze(hub, conn, goal):
    if goal.get("reading_empty"):
        raise BridgeError("The latest check has no remaining issues.")
    if not goal.get("reading_run"):
        return
    from .goals import REQUIREMENT_MAX, _clean

    text = _clean(goal["requirement"], "Requirement", REQUIREMENT_MAX)
    reject_secrets(text)
    hub._event(
        conn,
        goal["project_id"],
        goal["id"],
        "reading_scope",
        "system",
        {"requirement": text, "run": goal["reading_run"]},
    )
