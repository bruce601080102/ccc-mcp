"""Operator actions are bound to a specific delivery and the latest check."""
import difflib
import json
import re
from datetime import UTC, datetime

from ..infra.errors import BridgeError
from ..infra.security import digest, redact
from . import experience_store
from .workspace import allowed_path

STALE = "This check changed. Open the latest result before continuing."
RESTORE = "Restore the previous files before checking again."
PRIORITY = {"死路": 4, "和需求不符": 4, "卡住": 3, "看不懂": 2, "外觀瑕疵": 1}


def receipt(hub, project, change):
    row = hub.store.one(
        "SELECT e.before_content,e.diff FROM workspace_edits e JOIN project_write_receipts r ON e.id=r.edit_id "
        "WHERE e.project_id=? AND e.path=? AND e.before_sha256=? AND e.sha256=? ORDER BY e.created DESC LIMIT 1",
        (project, change["path"], change["before"], change["after"]))
    if row and row["before_content"] is not None and digest(row["before_content"].encode()) == change["before"]:
        return row


def current_file(hub, project, change):
    # The comparison and the confirmation token must describe the same read.
    try:
        target = allowed_path(hub.project(project)["root"], change["path"])
        text, sha = hub._edit_content(target)
        return text, sha or "missing"
    except (BridgeError, OSError, UnicodeError):
        return None, "unavailable"


def current_version(hub, project, change):
    return current_file(hub, project, change)[1]


def file_state(hub, project, change, sha=None):
    if change.get("kept"):
        return "kept"
    sha = sha or current_version(hub, project, change)
    if sha == change["before"]:
        return "restored"
    if sha == change["after"]:
        return "pending"
    return "conflict"


def restore_pending(hub, project, pending):
    # A conflict on one path must not strand the other recoverable files.
    failed = False
    for change in pending:
        state = file_state(hub, project, change)
        if state in ("restored", "kept"):
            continue
        edit = receipt(hub, project, change)
        if state != "pending" or not edit:
            failed = True
            continue
        try:
            hub.write_authorized_project_file(project, change["path"], edit["before_content"], change["after"], fresh=True)
        except (BridgeError, OSError):
            failed = True
    if failed:
        raise BridgeError(RESTORE)


def latest(hub, project, kind, work):
    return hub.store.one("SELECT * FROM experience_runs WHERE project_id=? AND kind=? AND work_id=? "
                         "ORDER BY started DESC,rowid DESC LIMIT 1", (project, kind, work))


def checked_row(hub, project, run):
    row = hub.store.one("SELECT * FROM experience_runs WHERE project_id=? AND id=?", (project, run))
    if not row or latest(hub, project, row["kind"], row["work_id"])["id"] != run:
        raise BridgeError(STALE)
    info = hub._experience_work(project, row["kind"], row["work_id"])
    if not info or info[1] != row["source"]:
        raise BridgeError(STALE)
    return row


def describe_files(hub, project, data):
    changes = data.get("pending") or data.get("edits", [])
    if not changes:
        return
    data["files"] = []
    for change in changes:
        edit = receipt(hub, project, change)
        text, version = current_file(hub, project, change)
        state = file_state(hub, project, change, version)
        current_diff = None
        if state == "conflict" and edit and text is not None:
            lines = difflib.unified_diff(edit["before_content"].splitlines(keepends=True),
                                         text.splitlines(keepends=True), lineterm="")
            # Skip the two synthetic file names. The console labels both versions.
            current_diff = redact("\n".join(line.rstrip("\r\n") for line in list(lines)[2:]))
        data["files"].append({"path": change["path"], "state": state, "current_diff": current_diff,
                              "version": version, "can_replace": bool(edit) and version != "unavailable",
                              "summary": change.get("summary"), "diff": redact(edit["diff"]) if edit else ""})
    data["needs_write"] = hub.get_project_access(project)["mode"] != "read-write"


def save_action(hub, row, data):
    hub.store.execute("UPDATE experience_runs SET report=? WHERE id=? AND status!='running'",
                      (json.dumps(data, ensure_ascii=False), row["id"]))


def restore(hub, row, data, act, choice):
    project = row["project_id"]
    if (hub.active_experience(project) or hub.store.one(
            "SELECT 1 FROM agent_executions WHERE project_id=? AND status IN ('QUEUED','RUNNING') "
            "UNION ALL SELECT 1 FROM chat_turns WHERE project_id=? AND status='RUNNING'", (project, project))):
        raise BridgeError(STALE)
    if act != "keep":
        hub._require_project_write(project)
    if act == "undo":
        if not data.get("repaired") or not data.get("edits") or data.get("pending"):
            raise BridgeError(STALE)
        if any(file_state(hub, project, c) != "pending" for c in data["edits"]):
            raise BridgeError("Files have changed. Nothing was undone.")
        data.update(pending=data["edits"], reason="restore", undoing=True)
        save_action(hub, row, data)
    if not data.get("pending") or data.get("reason") != "restore":
        raise BridgeError(STALE)
    if act in ("keep", "replace"):
        change = next((c for c in data["pending"] if c["path"] == choice.get("path")), None)
        if not change or file_state(hub, project, change) != "conflict":
            raise BridgeError(STALE)
        version = current_version(hub, project, change)
        if choice.get("version") != version:
            raise BridgeError(STALE)
        if act == "keep":
            change["kept"] = True
        else:
            edit = receipt(hub, project, change)
            if not edit or version == "unavailable" or choice.get("confirmed") is not True:
                raise BridgeError(STALE)
            hub.write_authorized_project_file(project, change["path"], edit["before_content"],
                                              None if version == "missing" else version, fresh=True)
        save_action(hub, row, data)
        if any(file_state(hub, project, c) in ("pending", "conflict") for c in data["pending"]):
            return {"resolved": True, "remaining": True}
    else:
        try:
            restore_pending(hub, project, data["pending"])
        except BridgeError:
            return {"restored": False}
    data["edits"] = data.pop("pending")
    kept = any(c.get("kept") for c in data["edits"])
    if data.pop("undoing", False) and not kept:
        data.update(issues=data.pop("initial", data["issues"]), undone=True, backlog={})
        if "initial_design" in data:
            data["design"] = data.pop("initial_design")
        data.pop("unconfirmed", None)
    data.update(restored=not kept, repaired=False, backlog={})
    if data.get("undone") is not True:
        data.update(resolved=True, unconfirmed=True)
    for key in ("reason", "changed", "fingerprint"):
        data.pop(key, None)
    save_action(hub, row, data)
    return {"restored": not kept, "resolved": True}


def action(hub, project, run, act, choice=None):
    row = checked_row(hub, project, run)
    data = json.loads(row["report"])
    if act == "stop" and row["status"] == "running":
        hub.store.execute("UPDATE experience_runs SET report=json_set(report,'$.stopping',1) "
                          "WHERE id=? AND status='running'", (run,))
        return {"stopping": True}
    if row["status"] == "running":
        raise BridgeError(STALE)
    if act in ("restore", "undo", "keep", "replace"):
        return restore(hub, row, data, act, choice or {})
    if data.get("pending") or data.get("reason") == "restore":
        raise BridgeError(RESTORE)
    if act == "solve" and data.get("reason") == "document_corrupt" and not choice:
        names = [f["name"] for f in data.get("reading", []) if f.get("error") == "document_corrupt"]
        if not names:
            raise BridgeError(STALE)
        instruction = ("請重新產生損壞的檔案，並確認能正常開啟。" if hub.get_project_settings(project).get("language") != "en"
                       else "Regenerate the damaged file and verify that it opens.")
        made = hub.create_goal(project, "\n".join([instruction, *names]),
                               request_key="regenerate-"+digest(run.encode())[:24])
        return {"goal_id": made["id"]}
    if act == "solve":
        items = [i for i in hub.deferred_issues(project) if i.get("check_id") == run]
        if choice and "issue" in choice:
            items = [i for i in items if i["id"] == choice["issue"]]
        answers = [{"id": i["id"], "mode": "ai"} for i in items if i["state"] == "waiting"]
        if not answers:
            solver = next((i["solver"] for i in items if i.get("solver")), None)
            if not solver:
                raise BridgeError(STALE)
            return {"goal_id": solver}
        return hub.solve_deferred_issues(project, answers)
    if act == "browser":
        from ..interfaces.walk import find_chrome

        if not find_chrome():
            raise BridgeError("Browser still missing. Finish installation or restart the console to detect it.")
    preferred = act.removeprefix("resume-") if act in {"resume-codex", "resume-claude"} else None
    if preferred and preferred not in {r["provider"] for r in hub.get_project_settings(project)["roles"].values()}:
        raise BridgeError(STALE)
    if not preferred and act not in ("repair", "retry", "browser"):
        raise BridgeError(STALE)
    return {"id": hub.start_experience(project, row["kind"], row["work_id"], force=True,
                                       previous=run, repair=act == "repair", preferred=preferred)}


def prepare_repair(hub, row, run):
    hub._require_project_write(row["project_id"])
    old = json.loads(row["report"])
    if old.get("documents") or row["status"] not in {"done", "reused"} or old.get("repair_reason") != "readonly" or not old["issues"]:
        raise BridgeError(STALE)
    if not old.get("fingerprint"):
        raise BridgeError("The page has changed. Check it again before applying a correction.")
    for shot in old["shots"]:
        raw = hub.experience_picture(row["project_id"], row["id"], shot["name"])
        experience_store.save(hub.home, row["project_id"], run, int(shot["name"][:2]), raw)
    return {**{k: old[k] for k in ("cases", "issues", "design", "shots", "steps", "flows", "fingerprint", "visual_review") if k in old},
            "force": True, "stage": "repair", "resume": True}


def failure_detail(result, command):
    from ..adapters.test_runner import failed_test_names

    output = redact("\n".join(str(result.get(k) or "") for k in ("stdout", "stderr", "reason", "error"))).strip()
    failure = re.search(r"(?im)^(?:FAILED |FAIL: |ERROR: |not ok [0-9]+ - )(.+)", output)
    label = failure[1] if failure else " ".join(command) if isinstance(command, list) else str(command or "")
    label = ", ".join(failed_test_names(result)) or label
    return {"name": redact(label)[:180], "output": output[-4000:]}


def pictures(issue):
    return [issue, *issue.get("also", [])]


def groups(issues):
    """Match the console's grouping, including a measurement spanning several shots."""
    result = []
    for item in issues:
        measure = item.get("measure")
        if measure:
            shots = {s.get("shot") for s in pictures(item)}
            matches = [g for g in result if any(i.get("measure", {}).get("type") == measure["type"]
                       and any(s.get("shot") in shots for s in pictures(i)) for i in g)]
        else:
            matches = [g for g in result if not g[0].get("measure") and g[0]["type"] == item["type"]
                       and g[0].get("document") == item.get("document") and g[0].get("bounds") == item.get("bounds")
                       and (not item.get("document") or g[0]["steps"] == item["steps"])
                       and g[0].get("observed") == item.get("observed")]
        if matches:
            matches[0].append(item)
            for extra in matches[1:]:
                matches[0].extend(extra)
                result.remove(extra)
        else:
            result.append([item])
    return sorted(result, key=lambda g: -PRIORITY.get(g[0]["type"], 0))


def marked_for_repair(item):
    # Explicit document measurements and grounding override the category default.
    if item.get("document") and item.get("severity"):
        return item["severity"] == "must"
    return item.get("severity") == "must" or item["type"] != "外觀瑕疵"


def needs_correction(item):
    return item["type"] in ("死路", "和需求不符") or (item.get("document") and marked_for_repair(item))


def list_status(report):
    if not report or report["status"] == "running":
        return {}
    if report.get("reason") == "restore":
        return {"finished": False, "needs_user": "restore"}
    if report["status"] == "incomplete":
        return {"check_incomplete": True}
    if report.get("unconfirmed"):
        return {}
    issues = report.get("issues", [])
    if any(needs_correction(i) for i in issues):
        return {"finished": False, "needs_user": "experience"}
    if not issues:
        return {}
    result = {"small_issues": len(groups(issues))}
    if any(marked_for_repair(i) for i in issues):
        result["corrections"] = True
    return result


def group_key(row, item):
    detail = [item["observed"], item["steps"]] if item.get("document") else item.get("observed")
    if item.get("bounds"):
        detail = [item["document"], item["flow"], item["layout"], item["bounds"]]
    return digest(json.dumps([row["kind"], row["work_id"], item["type"], detail,
                              item.get("measure", {}).get("type"), item.get("shot") if item.get("measure") else None],
                             ensure_ascii=False).encode())[:16]


def actionable(data):
    """A failed design correction can be handed off without blocking acceptance."""
    interrupted = data.get("reason") == "answer"
    items = [] if interrupted else list(data.get("issues", []))
    if not (interrupted or data.get("repair_reason") or data.get("repaired")) or data.get("undone"):
        return items
    labels = {"fonts":"字體種類", "sizes":"字級", "spacing":"間距", "colors":"顏色", "alignment":"對齊差距"}
    for card in data.get("design", []):
        kind = card["kind"]
        if card.get("advisory") or card.get("document") or kind not in labels:
            continue
        m = card["measure"]
        added = "、".join(map(str, m.get("added", [])))
        desc = f'{labels[kind]}超出建議範圍（{m["value"]}，建議上限 {m["limit"]}）'
        if added:
            desc += f"。只調整新增的部分（{added}）"
        items.append(dict(type="外觀瑕疵", severity="note", observed=desc, expected="沿用原本樣式，保留內容與功能",
                          flow=card["flow"], steps=card["flow"], shot=card["shot"], width=card["width"],
                          also=[dict(width=int(w), shot=s, flow=card["flow"]) for w,s in card.get("also", {}).items()]))
    return items


def correction_items(hub, project, goal):
    """Read the latest draft selection or the frozen web handoff."""
    from .reading_corrections import source

    with hub.store.connect() as conn:
        link = source(conn,project,goal)
    if link:
        row,data,pairs=link
        directory=experience_store.folder(hub.home,project,data.get("evidence",row["id"]))
        return [{"run":row["id"],"issue":item,"shots":[
                {k:s.get(k) for k in ("name","width","document","flow")} for s in data.get("shots",[])
                if s["name"] in {pic.get("shot") for pic in pictures(item)} and (directory / s["name"]).is_file()]}
                for _,item in pairs]
    rows = hub.store.all(
        "SELECT r.* FROM experience_runs r WHERE project_id=? AND EXISTS (SELECT 1 FROM "
        "json_each(r.report, '$.backlog') b WHERE json_extract(b.value,'$.solver')=?) ORDER BY r.started",
        (project, goal))
    cards = {}
    for row in rows:
        data = json.loads(row["report"])
        for group in groups(actionable(data)):
            key = group_key(row, group[0])
            if data["backlog"].get(key, {}).get("solver") != goal or key in cards:
                continue
            names = list(dict.fromkeys(s["shot"] for item in group for s in pictures(item) if s.get("shot")))
            owner = data.get("evidence", row["id"])
            directory = experience_store.folder(hub.home, project, owner)
            cards[key] = {"run": row["id"], "issue": group[0], "shots": [
                {k: s.get(k) for k in ("name", "width", "document", "flow")} for s in data.get("shots", [])
                if s["name"] in names and (directory / s["name"]).is_file()]}
    return list(cards.values())


def deferred(hub, project):
    # Project just the latest evidence. Rechecks replace, rather than append to, the list.
    rows = hub.store.all(
        "SELECT * FROM experience_runs r WHERE (? IS NULL OR project_id=?) AND (status IN ('done','reused') OR (status='incomplete' AND (json_type(report,'$.reading')='array' OR json_extract(report,'$.reason')='answer'))) "
        "AND rowid=(SELECT rowid FROM experience_runs x WHERE x.project_id=r.project_id AND x.kind=r.kind "
        "AND x.work_id=r.work_id ORDER BY started DESC,rowid DESC LIMIT 1) "
        "AND NOT EXISTS (SELECT 1 FROM task_deletions WHERE project_id=r.project_id AND task_id=r.work_id) "
        "AND NOT EXISTS (SELECT 1 FROM goal_deletions WHERE project_id=r.project_id AND goal_id=r.work_id) "
        "AND NOT EXISTS (SELECT 1 FROM project_deletions WHERE project_id=r.project_id)", (project, project))
    for row in rows:
        data = json.loads(row["report"])
        if data.get("unconfirmed") or data.get("pending"):
            continue
        for group in groups(actionable(data)):
            i = group[0]
            key = group_key(row, i)
            mark = data.get("backlog", {}).get(key, {})
            if mark.get("dismissed"):
                continue
            names = list(dict.fromkeys(s["shot"] for part in group for s in pictures(part) if s.get("shot")))
            steps = list(dict.fromkeys(re.sub(r"^新手要能完成[：:]\s*", "", s.get("steps") or s.get("flow") or "")
                                       for part in group for s in pictures(part)))
            desc = i.get("observed", "")
            if i.get("reader_note"):
                desc += "\n" + i["reader_note"]
            if m := i.get("measure"):
                what = {"overflow":"部分內容被切掉", "contrast":"字色太淡", "target_size":"不容易點到"}
                desc = what.get(m["type"], "") + " · " + "、".join(dict.fromkeys(x["observed"] for x in group))
            text = f'{i["type"]} · {desc}\n' + "、".join(steps)
            if i.get("expected"):
                text += "\n" + i["expected"]
            yield {"id": key, "project_id": row["project_id"], "goal_id": row["work_id"],
                   "check_id": row["id"], "phase_id": "體驗檢查", "role": i["type"], "text": text,
                   "rated": True, "urgency": PRIORITY[i["type"]], "pictures": names,
                   "since": datetime.fromtimestamp(row["started"], UTC).isoformat(), "solver": None, **mark}


def mark_deferred(hub, item, kind, extra):
    row = checked_row(hub, item["project_id"], item["check_id"])
    data = json.loads(row["report"])
    mark = ({"solver": extra["goal_id"]} if kind == "goal_issues_taken_up" else
            {"chat": extra["note"]} if kind == "goal_issues_solved_in_chat" else {"dismissed": True})
    data.setdefault("backlog", {})[item["id"]] = mark
    save_action(hub, row, data)


def attachment_paths(hub, item):
    row = checked_row(hub, item["project_id"], item["check_id"])
    owner = json.loads(row["report"]).get("evidence", row["id"])
    directory = experience_store.folder(hub.home, item["project_id"], owner)
    for name in item["pictures"]:
        try:
            hub.experience_picture(item["project_id"], item["check_id"], name)
        except BridgeError:
            continue
        yield str(directory / name)
