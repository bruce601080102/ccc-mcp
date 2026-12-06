import json
import uuid
from pathlib import Path

from ..adapters.agents.base import REPORT_MODELS
from ..adapters.git import git, revision, worktree
from ..adapters.storage import decode, event
from ..infra.errors import BridgeError, PermissionDenied, VersionConflict
from ..infra.security import (
    atomic_write,
    canonical,
    comment_check,
    digest,
    redact,
    reject_secrets,
    safe_path,
)
from .configuration import directory
from .evidence import implementation_evidence
from .models import AgentReport
from .roles import REVIEWER_ROLES, writes_files

DENIED = {
    ".git",
    ".ccc-mcp",
    ".agentbridge",
    ".ssh",
    ".codex",
    ".claude",
    ".aws",
    ".azure",
    ".venv",
    "node_modules",
}


def allowed_path(root, path):
    parts = Path(path.replace("\\", "/")).parts
    if any(
        part.lower() in DENIED
        or part.lower().startswith(".env")
        or part.lower() in {"id_rsa", "id_ed25519", "credentials", "credentials.json"}
        for part in parts
    ):
        raise PermissionDenied(
            "Managed metadata, credentials and dependency directories are not exposed"
        )
    return safe_path(directory(root), path)


class WorkspaceHub:
    def screenshot_target(self, project_id, path, task_id=None):
        """Whether a picture may be saved at `path` of this project: the same authorization as a file the AI writes,
        a .png inside the project, and none of the folders that are never exposed. Returns the full path."""
        if self.get_project_access(project_id)["mode"] != "read-write":
            raise PermissionDenied("Turn on write access for this project first: pictures are saved into it")
        if task_id:
            self.task(project_id, task_id)
            self._require_task_runnable(project_id, task_id)
        if not isinstance(path, str) or not path.lower().endswith(".png") or len(path) > 200:
            raise BridgeError("A picture is saved as a .png file inside the project")
        return allowed_path(Path(self.project(project_id)["root"]), path)

    def save_screenshot(self, project_id, png, path, task_id=None):
        target = self.screenshot_target(project_id, path, task_id)
        if not png.startswith(b"\x89PNG\r\n\x1a\n") or len(png) > 15_000_000:
            raise BridgeError("That is not a usable picture")
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(f".{target.name}.{uuid.uuid4().hex[:8]}.tmp")
        temp.write_bytes(png)
        temp.replace(target)
        if task_id:
            with self.store.transaction() as conn:
                state = conn.execute("SELECT state FROM tasks WHERE project_id=? AND id=?",
                                     (project_id, task_id)).fetchone()["state"]
                event(conn, project_id, task_id, state, state, f"Picture saved: {path}")
        return {"path": path, "bytes": len(png), "sha256": digest(png)}

    def _require_clean_project(self, project_id):
        root = Path(self.project(project_id)["root"])
        if revision(root) == "UNBORN":
            raise BridgeError("Project mode requires an initial Git commit")
        changed = git(root, "diff", "HEAD", "--name-only", "-z").stdout
        untracked = git(root, "ls-files", "--others", "--exclude-standard", "-z").stdout
        for path in (changed + untracked).decode("utf-8").split("\0"):
            if not path:
                continue
            try:
                allowed_path(root, path)
            except BridgeError:
                continue
            raise BridgeError("Project mode requires clean committed files; commit changes first")

    def prepare_project_workspace(self, project_id, task_id, execution_id=None):
        """Validate a task-scoped original-project workspace and return its root."""
        settings = self.get_project_settings(project_id)
        if (
            not settings["writable_roots"]
            and not settings["writable_files"]
            and settings["project_access"]["mode"] != "read-write"
        ):
            raise PermissionDenied(
                "Project mode requires project authorization, config write-root, or write-file"
            )
        prior = self.store.one(
            "SELECT id FROM agent_executions WHERE project_id=? AND task_id=? "
            "AND role NOT IN ('SA','REVIEW') AND worktree IS NOT NULL "
            "AND (? IS NULL OR id<>?)",
            (project_id, task_id, execution_id, execution_id),
        )
        # In agent-required mode the approved task is intentionally allowed to start from the
        # operator's current project state. The worker snapshots that state before the agent runs,
        # so attribution does not depend on a clean Git checkout.
        if not prior and settings["workflow_mode"] != "agent-required":
            self._require_clean_project(project_id)
        return Path(self.project(project_id)["root"])

    def pending_chatgpt_handoffs(self, project_id):
        self.project(project_id)
        rows = self.store.all(
            "SELECT id,task_id,role,instruction,package,worktree,options FROM agent_executions "
            "WHERE project_id=? AND agent='chatgpt' AND adapter='interactive' "
            "AND status='RUNNING' AND cancel_requested=0 ORDER BY created",
            (project_id,),
        )
        return [decode(row, "package", "options") for row in rows]

    def _interactive_execution(self, project_id, execution_id):
        self.project(project_id)
        row = decode(
            self.store.one(
                "SELECT * FROM agent_executions WHERE project_id=? AND id=?",
                (project_id, execution_id),
            ),
            "options",
            "package",
        )
        if not row or row["agent"] != "chatgpt" or row["adapter"] != "interactive":
            raise PermissionDenied("Not a ChatGPT interactive execution")
        if row["status"] != "RUNNING" or row["cancel_requested"]:
            raise PermissionDenied("Execution is no longer active")
        if self.task_control(project_id, row["task_id"])["stop_requested"]:
            raise PermissionDenied("Task is stopping")
        if self.latest(project_id)["version"] != row["context_version"]:
            raise VersionConflict("Context changed; dispatch again before editing or submitting")
        if row["role"] not in {"SA", "REVIEW"}:
            self.approved_plan(project_id, row["task_id"])
        return row

    def prepare_chatgpt_execution(self, execution_id):
        row = self.store.one("SELECT * FROM agent_executions WHERE id=?", (execution_id,))
        project_id = row["project_id"]
        try:
            with self.lock(project_id):
                if row["cancel_requested"]:
                    raise PermissionDenied("Execution cancelled")
                if self.task_control(project_id, row["task_id"])["paused"]:
                    return {"execution_id": execution_id, "task_id": row["task_id"],
                            "status": "PAUSED", "next_action": "Resume the task to activate this ChatGPT handoff"}
                self._require_task_runnable(project_id, row["task_id"])
                if self.latest(project_id)["version"] != row["context_version"]:
                    raise VersionConflict("Context changed before ChatGPT handoff")
                cwd = Path(self.project(project_id)["root"])
                options = json.loads(row["options"])
                # Meeting Mode's SD/RD clarification check keeps role SD/RD but must be
                # as read-only as SA/REVIEW: no worktree, no project-workspace claim.
                # One definition of "may write", shared with the CLI worker: READ_ONLY_ROLES, a
                # design-only dispatch, or a non-report schema. (Only SA and REVIEW used to count
                # here, which let a ChatGPT conversation playing any other read-only role write.)
                readonly = not writes_files(
                    row["role"], options, options.get("report_schema", "agent_report")
                )
                if not readonly:
                    self.approved_plan(project_id, row["task_id"])
                    if options.get("workspace_mode", "worktree") == "project":
                        cwd = self.prepare_project_workspace(
                            project_id, row["task_id"], execution_id
                        )
                    else:
                        cwd = worktree(
                            self.home,
                            cwd,
                            project_id,
                            row["task_id"],
                            self.get_project_settings(project_id)["worktree_dir"],
                        )
                elif row["role"] in REVIEWER_ROLES:
                    # Reviewers read the builder's changes, where the CLI worker points them too.
                    candidate = self.task_worktree(project_id, row["task_id"])
                    if candidate.is_dir():
                        cwd = candidate
                self.store.execute(
                    "UPDATE agent_executions SET status='RUNNING',worktree=? WHERE id=? AND status='QUEUED'",
                    (
                        str(cwd)
                        if not readonly or cwd != Path(self.project(project_id)["root"])
                        else None,
                        execution_id,
                    ),
                )
                package = json.loads(row["package"])
                offered = {
                    "execution_id": execution_id,
                    "task_id": row["task_id"],
                    "status": "AWAITING_CHATGPT",
                    "context_package": package,
                    "workspace": str(cwd),
                    "instruction": row["instruction"],
                    "next_action": "Current ChatGPT conversation performs the role using read_workspace/list_workspace; "
                    "implementation roles may use write_task_file. Finish with submit_agent_report. "
                    "Do not launch another agent. Usage and model are not independently observable for ChatGPT web.",
                }
                phase = self._assisted_phase_of_task(project_id, row["task_id"])
                if row["role_ref"]:
                    self._record_chatgpt_offer(
                        row, package, offered, goal_managed=bool(phase),
                        goal_title=self._goal_title_of_phase(phase) if phase else None)
                if phase:
                    self._wait_for_phase_chatgpt(phase, row)
                return offered
        except BridgeError as exc:
            self.finish_execution(execution_id, error=str(exc), state="FAILED")
            raise

    def _record_chatgpt_offer(self, row, package, offered, *, goal_managed=False, goal_title=None):
        """Keep what ccc-mcp offered the ChatGPT conversation for a custom role: the handoff
        text and the prepared execution (its instruction and context package). ccc-mcp cannot
        see the conversation itself, so this is the record of what was handed over, not proof
        of what the model read."""
        from .role_prompt import describe_offer
        from .tasks import chatgpt_handoff_prompt

        language = self.get_project_settings(row["project_id"])["language"]
        handoff = chatgpt_handoff_prompt(
            row["project_id"],
            {"id": row["id"], "role": row["role"], "task_id": row["task_id"],
             "options": json.loads(row["options"]), "package": package},
            language, goal_managed=goal_managed, goal_title=goal_title,
        )
        text, segments = describe_offer(handoff, offered)
        with self.store.transaction() as conn:
            self.record_execution_prompt(
                conn, row["project_id"], row["id"], "chatgpt", "chatgpt_handoff", text, segments
            )

    def _read_root(self, project_id, root_id, execution_id=None):
        project = self.project(project_id)
        if root_id == "project":
            return Path(project["root"])
        if root_id == "worktree":
            if not execution_id:
                raise BridgeError("Worktree reads require execution_id")
            row = self.store.one(
                "SELECT project_id,task_id,worktree,options FROM agent_executions WHERE project_id=? AND id=?",
                (project_id, execution_id),
            )
            if not row:
                raise PermissionDenied("Execution does not belong to this project")
            if row["worktree"]:
                expected = self.execution_workspace(row)
                if Path(row["worktree"]) != expected:
                    raise PermissionDenied("Unexpected worktree path")
                return expected
            return Path(project["root"])
        root = self.get_project_settings(project_id)["read_roots"].get(root_id)
        if not root:
            raise PermissionDenied("Read root is not configured by the local operator")
        return directory(root)

    def list_workspace(
        self, project_id, path="", root_id="project", execution_id=None, offset=0, limit=100
    ):
        if offset < 0 or not 1 <= limit <= 200:
            raise BridgeError("Invalid pagination")
        root = self._read_root(project_id, root_id, execution_id)
        folder = allowed_path(root, path) if path else directory(root)
        if not folder.is_dir():
            raise BridgeError("Not a directory")
        entries = []
        for item in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
            relative = item.relative_to(root).as_posix()
            try:
                target = allowed_path(root, relative)
            except BridgeError:
                continue
            entries.append({"path": relative, "directory": target.is_dir()})
        return {
            "entries": entries[offset : offset + limit],
            "has_more": offset + limit < len(entries),
        }

    def read_workspace(
        self, project_id, path, root_id="project", execution_id=None, start_line=1, max_lines=200
    ):
        if start_line < 1 or not 1 <= max_lines <= 600:
            raise BridgeError("Invalid line range")
        target = allowed_path(self._read_root(project_id, root_id, execution_id), path)
        if not target.is_file() or target.stat().st_size > 2_000_000:
            raise BridgeError("File missing or exceeds 2 MB read limit")
        data = target.read_bytes()
        try:
            body = data.decode("utf-8")
        except UnicodeError:
            raise BridgeError("Only UTF-8 text files are supported") from None
        lines = body.splitlines()
        text = "\n".join(lines[start_line - 1 : start_line - 1 + max_lines])
        content = redact(text)
        return {
            "path": path,
            "sha256": digest(data),
            "start_line": start_line,
            "total_lines": len(lines),
            "content": content,
            "redacted": content != text,
        }

    def write_task_file(self, project_id, execution_id, path, content, expected_sha256=None):
        if len(content.encode()) > 200_000:
            raise BridgeError("File write exceeds 200 KB")
        reject_secrets(content)
        with self.lock(project_id):
            row = self._interactive_execution(project_id, execution_id)
            if not writes_files(
                row["role"], row["options"], row["options"].get("report_schema", "agent_report")
            ):
                raise PermissionDenied("This role is read-only regardless of provider")
            root = self.execution_workspace(row)
            if str(root) != row["worktree"]:
                raise PermissionDenied("Unexpected worktree")
            target = allowed_path(root, path)
            if row["options"].get("workspace_mode", "worktree") == "project":
                target, _ = self._edit_target(project_id, path)
            actual = digest(target.read_bytes()) if target.is_file() else None
            if actual != expected_sha256:
                raise VersionConflict(
                    "File changed or already exists; read its SHA256 before writing"
                )
            if row["options"].get("workspace_mode") == "project" and target.is_file():
                check = comment_check({path: target.read_bytes()}, {path: content.encode("utf-8")})
                if check["violations"]:
                    raise PermissionDenied("Project edit would remove original Python comments")
            atomic_write(target, content)
            receipt = {"path": path, "before_sha256": actual, "sha256": digest(content.encode())}
            with self.store.transaction() as conn:
                self.save_artifact(
                    conn,
                    project_id,
                    row["task_id"],
                    "FILE-WRITE.json",
                    "WRITE-" + uuid.uuid4().hex[:16],
                    canonical(receipt) + "\n",
                )
            self.sync_documents(project_id)
            return receipt

    def _expected_schema(self, project_id, execution_id):
        row = self.store.one(
            "SELECT options FROM agent_executions WHERE project_id=? AND id=?",
            (project_id, execution_id),
        )
        if not row:
            raise PermissionDenied("Execution does not belong to this project")
        return json.loads(row["options"]).get("report_schema", "agent_report")

    def submit_agent_report(self, project_id, execution_id, report):
        schema = self._expected_schema(project_id, execution_id)
        if schema != "agent_report":
            raise BridgeError(
                f"This execution expects a Meeting Mode {schema}; submit it with "
                f"{'submit_clarification_request' if schema == 'clarification_request' else 'submit_clarification_response'}"
                ", not submit_agent_report"
            )
        parsed = AgentReport.model_validate(report).model_dump()
        if parsed["simulated"]:
            raise BridgeError("Interactive ChatGPT results cannot claim simulated execution")
        reject_secrets(parsed)
        with self.lock(project_id):
            row = self._interactive_execution(project_id, execution_id)
            extras = {
                "invocation": {
                    "source": "chatgpt_web",
                    "cli_invoked": False,
                    "usage": {
                        "available": False,
                        "reason": "ChatGPT web usage is not exposed to MCP",
                    },
                },
            }
            # The durable project write grant already covers host tests. They run
            # when PM advances the SD/RD handoff, not while this report is saved.
            # Do not replace an earlier host TEST-RESULT with a placeholder here.
            state = None
            if writes_files(row["role"], row["options"]):
                evidence, state = implementation_evidence(self, row, Path(row["worktree"]))
                extras.update(evidence)
            self.finish_execution(
                execution_id, report=parsed, state=state, extras=extras, locked=True
            )
            phase = self._assisted_phase_of_task(project_id, row["task_id"])
            if phase:
                self._continue_phase_chatgpt_handoff(phase, execution_id)
        result = {
            "execution_id": execution_id,
            "task_id": row["task_id"],
            "status": "RECORDED",
            "auto_advanced": False,
            "next_action": "PM collects context updates and refines ContextPatch before the next handoff",
        }
        if phase:
            return {**result, **self._goal_chaining_notice(row["project_id"], phase)}
        # The report is already durable, so a hand-over problem must not undo it: a failed
        # dispatch stays recorded and wait_for_task asks for resume_pending_dispatch.
        try:
            advance = self.auto_advance_low_risk(execution_id)
        except Exception as exc:
            advance = {"advanced": False, "reason": f"{type(exc).__name__}: {exc}"}
        if advance.get("advanced"):
            result["auto_advanced"] = True
            result["next_action"] = (
                "The workflow handed over to the next step automatically; call wait_for_task "
                "and follow its action_required. Do not call advance_project for this report."
            )
        return result

    def submit_clarification(self, project_id, execution_id, report):
        """The interactive ChatGPT counterpart of a native CLI's Meeting Mode report:
        SD/RD's ClarificationRequest or SA's ClarificationResponse. Records it exactly like
        the worker does, then starts whatever Meeting Mode dispatches next (SA's answer, the
        next round, or the real implementation) so the exchange continues without a PM step."""
        schema = self._expected_schema(project_id, execution_id)
        if schema == "agent_report":
            raise BridgeError(
                "This execution expects an AgentReport; submit it with submit_agent_report"
            )
        parsed = REPORT_MODELS[schema].model_validate(report).model_dump()
        reject_secrets(parsed)
        with self.lock(project_id):
            row = self._interactive_execution(project_id, execution_id)
            self.finish_execution(
                execution_id,
                report=parsed,
                extras={
                    "invocation": {
                        "source": "chatgpt_web",
                        "cli_invoked": False,
                        "usage": {
                            "available": False,
                            "reason": "ChatGPT web usage is not exposed to MCP",
                        },
                    }
                },
                locked=True,
            )
            phase = self._assisted_phase_of_task(project_id, row["task_id"])
            if phase:
                self._continue_phase_chatgpt_handoff(phase, execution_id)
        if phase:
            return {"execution_id": execution_id, "status": "RECORDED", "report_schema": schema,
                    **self._goal_chaining_notice(row["project_id"], phase)}
        # Outside the lock, like the worker: a no-op unless a follow-up dispatch is due.
        next_execution = self.advance_meeting_clarification(execution_id)
        return {
            "execution_id": execution_id,
            "status": "RECORDED",
            "report_schema": schema,
            "next_execution": next_execution,
            "next_action": "Meeting Mode continues automatically; follow the task handoff.",
        }

    def _goal_chaining_notice(self, project_id, phase):
        from .tasks import goal_return_instruction

        language = self.get_project_settings(project_id)["language"]
        instruction = goal_return_instruction(language, self._goal_title_of_phase(phase))
        return {
            "goal_managed": True,
            "next_action": "The result was saved. The goal run handles the next step by itself. " + instruction,
            "tell_the_user": instruction,
        }
