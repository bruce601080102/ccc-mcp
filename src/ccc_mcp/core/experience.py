"""Delivery is distinct from acceptance. A browser outage never revokes acceptance."""
import hashlib
import json
import logging
import os
import re
import secrets
import subprocess
import sys
import time

from ..infra.errors import BridgeError
from . import experience_actions, experience_meter, experience_store, visual_delivery

DEADLINE = 600
ACTIVE = "EXPERIENCE_RUNNING"
DELIVERED = "DELIVERED_WITH_ISSUES"


def add_preview_evidence(hub, run, checks, root):
    """Only attach proof for this revision and unmodified files with actual pictures."""
    from ..adapters.reader_export import RenderError
    from .experience_session import assets
    from .reader import hashes

    row = experience_actions.latest(hub, run["project_id"], "goal", run["goal_id"])
    if not row or row["source"] != run["id"] or row["status"] not in ("done", "reused"):
        return
    data = json.loads(row["report"])
    if data.get("unconfirmed") or data.get("undone") or data.get("ledger_count") != len(hub._ledger(run["id"])):
        return
    shots = data.get("shots", [])
    for check in checks:
        kind = check["kind"]
        if kind == "ui":
            if (not data.get("web", True) or not data.get("flows") or data.get("web_assets") != assets(root)
                    or any(f.get("status") == "沒驗到" for f in data["flows"])):
                continue
            seen = [s for s in shots if not s.get("document")]
            if not {375, 1280} <= {s["width"] for s in seen}:
                continue
        else:
            files = [f for f in data.get("reading", []) if f["name"].lower().endswith(
                (".pptx", ".key") if kind == "slides" else (".docx", ".pdf", ".pages", ".xlsx", ".numbers"))]
            if not files or any(not f.get("complete") or not f.get("seen") or f.get("skipped") for f in files):
                continue
            expected = {f["name"]: f["hash"] for f in files}
            try:
                if hashes(root, expected) != expected:
                    continue
            except RenderError:
                continue
            seen = [s for s in shots if s.get("document") in expected]
            if any(len({s["name"] for s in seen if s["document"] == f["name"]}) != len(f["seen"]) for f in files):
                continue
        try:
            for shot in seen:
                hub.experience_picture(row["project_id"], row["id"], shot["name"])
        except (BridgeError, OSError):
            continue
        check["evidence"].append({"execution": row["id"], "views": len(seen), "reported": len(seen)})


def delivery_state(state, report):
    if report and report["status"] == "running":
        return ACTIVE
    if (report and not report.get("unconfirmed")
            and any(experience_actions.needs_correction(i) for i in report.get("issues", []))):
        return DELIVERED
    return state


def spawn(home, run):
    subprocess.Popen(
        [sys.executable, "-P", "-m", "ccc_mcp.experience_worker", str(home), run],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        cwd=home, start_new_session=os.name != "nt",
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)


def finish_run(hub, run, status, report):
    if status == "done" and report.get("backlog"):
        from .reading_corrections import refresh_links

        refresh_links(hub, run, report)
    # A worker checkpoint must not erase a stop request from the console.
    hub.store.execute("UPDATE experience_runs SET status=?,report=? WHERE id=? AND status='running' "
                      "AND (coalesce(json_extract(report,'$.stopping'),0)=0 OR ?='incomplete')",
                      (status, json.dumps(report, ensure_ascii=False), run, status))


restore_pending = experience_actions.restore_pending


def interrupted(hub, run, reason):
    row = hub.store.one("SELECT * FROM experience_runs WHERE id=? AND status='running'", (run,))
    if row:
        report = json.loads(row["report"])
        if report.pop("stopping", False):
            if report.get("documents"):
                from ..adapters.reader_office import shutdown

                shutdown()
            if reason not in {"office_lost", "office_inventory", "office_copy", "office_open", "office_busy"}:
                reason = "stopped"
        if reason == "stopped":
            report["unconfirmed"] = True
        if pending := report.get("pending"):
            report["edits"] = pending
            try:
                restore_pending(hub, row["project_id"], pending)
                report.pop("pending")
                report["restored"] = True
            except (BridgeError, OSError):
                reason = "restore"
        report.update(reason=reason, seconds=round(time.time() - row["started"], 2))
        if report.get("stage") == "rechecking" and "initial" in report:
            report.update(issues=report["initial"], unconfirmed=True)
            if "initial_design" in report:
                report["design"] = report.pop("initial_design")
        experience_meter.reconcile(hub, row, report, reason)
        finish_run(hub, run, "incomplete", report)
        experience_store.finish(hub.home, row["project_id"], run)


class ExperienceHub:
    def active_experience(self, project):
        return self.store.one("SELECT work_id FROM experience_runs WHERE project_id=? AND status='running' "
                              "AND started>? LIMIT 1", (project, time.time()-DEADLINE-30))

    def _experience_work(self, project, kind, work):
        if kind == "task":
            task = self.task(project, work)
            if task["state"] != "COMPLETED" or work.endswith("-SECURITY") or self.store.one(
                    "SELECT 1 FROM goal_phase_runs WHERE project_id=? AND task_id=?", (project, work)):
                return None
            requirement = task["requirement"]
            event = self.store.one("SELECT max(seq) n FROM task_events WHERE project_id=? AND task_id=? "
                                   "AND new_state='COMPLETED'", (project, work))
            return requirement, str(event["n"]), "ui" in visual_delivery.formats(
                requirement, root=self.task_root(project, work))
        if kind == "goal":
            row = self.store.one("SELECT r.*,g.requirement FROM goal_runs r JOIN goals g "
                                 "ON r.project_id=g.project_id AND r.goal_id=g.id "
                                 "WHERE r.project_id=? AND r.goal_id=? AND NOT EXISTS (SELECT 1 FROM goal_deletions d "
                                 "WHERE d.project_id=g.project_id AND d.goal_id=g.id) ORDER BY r.created DESC LIMIT 1",
                                 (project, work))
            if not row or not (row["status"] in ("PASSED", "VERIFYING") or
                               row["status"] == "WAITING_USER" and row["reason"] in ("VERIFICATION_NEEDS_PERSON", "FINAL_ACCEPTANCE_NEEDED")):
                return None
            phases = json.loads(self._plan_version_row(row)["content"])["phases"]
            return row["requirement"], row["id"], ("ui" in visual_delivery.kinds(row["requirement"])
                                                    or any("ui" in visual_delivery.phase_kinds(p) for p in phases))
        raise BridgeError("Unknown delivery")

    def check_goal_outputs(self, run, ledger):
        """Kick off one check per delivered revision. The worker wakes verification on exit."""
        project, goal = run["project_id"], run["goal_id"]
        if run["adapter"] == "fake" or not ledger or self.get_project_access(run["project_id"])["mode"] != "read-write":
            return False
        last = experience_actions.latest(self, project, "goal", goal)
        if last and last["source"] == run["id"]:
            data = json.loads(last["report"])
            if last["status"] == "running":
                if time.time() - last["started"] < DEADLINE + 30:
                    return True
                interrupted(self, last["id"], "timeout")
                return False
            if data.get("ledger_count") == len(ledger):
                return False
        request = self.store.one("SELECT requirement FROM goals WHERE project_id=? AND id=?", (project, goal))
        if not visual_delivery.delivery_outputs(self, project, "goal", goal, run["id"], request["requirement"]):
            return False
        self._set_goal_status(run["id"], "VERIFYING", expect=("RUNNING",), kind="goal_run_verifying")
        self.after_acceptance(project, "goal", goal)
        started = experience_actions.latest(self, project, "goal", goal)
        return bool(started and started["source"] == run["id"] and started["status"] == "running")

    def after_acceptance(self, project, kind, work):
        try:
            self.start_experience(project, kind, work)
        except Exception:
            # A problem scheduling the extra check must never re-dispatch a passed stage.
            logging.getLogger(__name__).exception("Could not schedule the first-use check")

    def _check_lock(self, project):
        return self.lock("xp-" + hashlib.sha256(project.encode()).hexdigest()[:24])

    def experience_action(self, project, run, act, choice=None):
        with self._check_lock(project):
            row = self.store.one("SELECT started FROM experience_runs WHERE id=? AND project_id=? AND status='running'",
                                 (run, project))
            if row and time.time() - row["started"] > DEADLINE + 30:
                interrupted(self, run, "timeout")
            return experience_actions.action(self, project, run, act, choice)

    def start_experience(self, project, kind, work, *, force=False, previous=None, repair=False, preferred=None):
        if previous:
            return self._start_check(project, kind, work, force, previous, repair, preferred)
        with self._check_lock(project):
            return self._start_check(project, kind, work, force, None, False)

    def _start_check(self, project, kind, work, force, previous, repair, preferred=None):
        info = self._experience_work(project, kind, work)
        if not info:
            if force:
                raise BridgeError("This delivery is not ready to check")
            return
        requirement, source, visual = info
        run = secrets.token_hex(16)
        last = experience_actions.latest(self, project, kind, work)
        if previous and (not last or last["id"] != previous):
            raise BridgeError(experience_actions.STALE)
        if last and last["status"] == "running":
            if time.time() - last["started"] < DEADLINE + 30:
                return last["id"]
            interrupted(self, last["id"], "timeout")
            last = experience_actions.latest(self, project, kind, work)
        if last:
            old = json.loads(last["report"])
            if old.get("pending") or old.get("reason") == "restore":
                raise BridgeError(experience_actions.RESTORE)
        report = {"force": force, "stage": "local", "issues": [], "shots": [], "steps": []}
        if kind == "goal":
            report["ledger_count"] = len(self._ledger(source))
        paths = visual_delivery.delivery_outputs(self, project, kind, work, source, requirement)
        if last and last["source"] == source and last["status"] != "skipped":
            # A manual delivery can fall outside the original timestamp window after an edit.
            prior = [name for name in old.get("documents", [])
                     if not visual_delivery.private_preview(name, requirement)]
            paths = sorted(set(paths).union(prior, old.get("outputs", []) if not paths else []))
        documents = [p for p in paths if p.lower().endswith(visual_delivery.READABLE)]
        outputs = [p for p in paths if p not in documents]
        if documents and not outputs:
            visual = False
        if repair:
            report = experience_actions.prepare_repair(self, last, run)
        if outputs:
            visual = True
            report["outputs"] = outputs
        if documents:
            report.update(documents=documents, web=visual, stage="local" if visual else "rendering")
            visual = True
        if preferred:
            report["preferred"] = preferred
        if last and old.get("backlog") and old.get("issues"):
            report["backlog"] = old["backlog"]
        with self.store.transaction() as conn:
            conn.execute("INSERT INTO experience_runs VALUES (?,?,?,?,?,?,?,?)",
                         (run, project, kind, work, source, time.time(), "running" if visual else "skipped",
                          json.dumps(report)))
        if visual:
            try:
                spawn(self.home, run)
            except OSError:
                interrupted(self, run, "start")
        return run

    def experience(self, project, kind, work, *, brief=False):
        row = self.store.one("SELECT * FROM experience_runs WHERE project_id=? AND kind=? AND work_id=? "
                             "ORDER BY started DESC LIMIT 1", (project, kind, work))
        if not row:
            return None
        data = json.loads(row["report"])
        status = row["status"]
        if status == "running" and time.time() - row["started"] > DEADLINE + 30:
            status, data["reason"] = "incomplete", "restore" if data.get("pending") else "timeout"
        for field in ("steps", "shots", "issues"):
            data.setdefault(field, [])
        if brief:
            return {**data, "status": status}
        if status != "running":
            experience_actions.describe_files(self, project, data)
            for item in data["issues"]:
                if item.get("document"):
                    item["issue_id"] = experience_actions.group_key(row, item)
            if data.get("repair_reason") == "readonly":
                data["needs_write"] = self.get_project_access(project)["mode"] != "read-write"
            if data.get("backlog") and experience_actions.actionable(data):
                items = [i for i in self.deferred_issues(project) if i.get("check_id") == row["id"]]
                if not any(i["state"] == "waiting" for i in items):
                    data["solver"] = next((i["solver"] for i in items if i.get("solver")), None)
                    data["dismissed"] = not data["solver"]
        else:
            data["started"] = row["started"]
            if data.get("stage") == "repair":
                experience_meter.reconcile(self, row, data)
        owner = data.get("evidence", row["id"])
        if status != "running" and data.get("shots") and not experience_store.folder(self.home, project, owner).is_dir():
            data.update(expired=True, shots=[])
        data.pop("cases", None)
        data.pop("pending", None)
        data.pop("edits", None)
        return {**data, "id": row["id"], "status": status, "kind": kind, "work": work}

    def experience_picture(self, project, run, name, *, copy=False):
        self.project(project)
        row = self.store.one("SELECT * FROM experience_runs WHERE project_id=? AND id=?", (project, run))
        if not row or not re.fullmatch(r"[0-9]{2,6}\.png", name):
            raise BridgeError("This picture is no longer available")
        report = json.loads(row["report"])
        shot = next((item for item in report["shots"] if item["name"] == name), None)
        path = experience_store.folder(self.home, project, report.get("evidence", run)) / name
        if not shot or path.is_symlink() or not path.is_file():
            raise BridgeError("This picture is no longer available")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != shot["sha256"]:
            raise BridgeError("This picture has changed")
        if copy:
            return self.save_screenshot(project, data, f"docs/assets/screenshots/experience-{run}/{name}")
        return data

    def experience_usage(self, project, work):
        rows = self.store.all(
            "SELECT c.*,r.status FROM experience_calls c JOIN experience_runs r ON r.id=c.run_id "
            "WHERE r.project_id=? AND r.kind='task' AND r.work_id=? ORDER BY r.started,c.rowid", (project, work))
        return [{"execution_id": row["id"], "agent": row["provider"],
                 "role": "EXPERIENCE_REPAIR" if row["stage"] == "repair" else "EXPERIENCE",
                 "status": row["status"], "interactive": False, "seconds": row["seconds"],
                 "invocation": json.loads(row["invocation"])} for row in rows]
