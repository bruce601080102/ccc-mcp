import argparse
import hashlib
import json
import os
import sys
import tempfile
import traceback
from contextlib import ExitStack
from datetime import UTC, datetime

import portalocker

from .adapters.agents import ADAPTERS, FakeAgentAdapter
from .adapters.git import git, revision, tracked_snapshot, working_snapshot, worktree
from .core import delivery, review_handoff
from .core.evidence import warning_only
from .core.goal_verify import tree_digest
from .core.host_test_run import child_identity
from .core.issue_progress import IssueProgress
from .core.issue_resume import prior_step, resume_batch
from .core.role_prompt import describe_sent
from .core.roles import REVIEWER_ROLES, writes_files
from .infra.errors import AgentCancelled, AgentTimeout, BridgeError
from .infra.security import (
    CredentialDetected,
    canonical,
    comment_check,
    redact,
    reject_credentials,
    same_text_content,
    without_accepted,
)
from .infra.telemetry import LIVE_OUTPUT, PROCESS_OBSERVER, audit_scope, is_quota_error
from .infra.tool_evidence import confirmed, inventory
from .service import CCCMCP


def note(execution_id, what):
    """A line in the worker's log (stderr), so a process that vanished shows how far it got."""
    print(f"{datetime.now(UTC).isoformat()} pid={os.getpid()} {execution_id} {what}", file=sys.stderr, flush=True)


def record_fallback_outcome(bridge, execution_id, fallback_info):
    """Attach whether/why a quota fallback started onto the already-finished execution's
    own result, instead of that information disappearing after finish_execution commits."""
    row = bridge.store.one(
        "SELECT project_id,result FROM agent_executions WHERE id=?", (execution_id,)
    )
    with bridge.lock(row["project_id"]):
        with bridge.store.transaction() as conn:
            current = conn.execute(
                "SELECT result FROM agent_executions WHERE id=?", (execution_id,)
            ).fetchone()
            result = json.loads(current["result"]) if current["result"] else {}
            result["fallback"] = fallback_info
            conn.execute(
                "UPDATE agent_executions SET result=? WHERE id=?", (canonical(result), execution_id)
            )


def run_execution(bridge, execution_id):
    lockfile = bridge.home / "locks" / f"{execution_id}.lock"
    lockfile.parent.mkdir(exist_ok=True)
    try:
        lease = portalocker.Lock(lockfile, timeout=0)
        lease.acquire()
    except portalocker.exceptions.LockException:
        return
    with bridge._inprocess_worker_lock:
        bridge._inprocess_worker_ids.add(execution_id)
    retry_review = False
    respawn = False
    try:
        with bridge.store.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM agent_executions WHERE id=?", (execution_id,)
            ).fetchone()
            if not row or row["status"] != "QUEUED":
                return
            row = dict(row)
            control = conn.execute(
                "SELECT paused,stop_requested FROM task_controls WHERE project_id=? AND task_id=?",
                (row["project_id"], row["task_id"]),
            ).fetchone()
            if control and (control["paused"] or control["stop_requested"]):
                # Leave a paused queued execution untouched; stopping is finalized by
                # cancel_task, which marks this execution and closes it outside the lock.
                return
            phase = (bridge._phase_run_of_task(row["project_id"], row["task_id"], conn)
                     if row["role"] in ("RD", "SD/RD") and row["adapter"] == "real" else None)
            granted = phase and delivery.enabled(bridge, row["project_id"], phase["goal_id"])
            conn.execute("UPDATE agent_executions SET status='RUNNING' WHERE id=?", (execution_id,))
        audit = {
            "provider": row["agent"],
            "source": "native_cli" if row["adapter"] == "real" else "fake",
            "cli_invoked": False,
            "requested": json.loads(row["options"]).get("agent_settings", {}),
            "usage": {"available": False, "reason": "No CLI usage metadata returned"},
        }
        try:
            project_id, task_id = row["project_id"], row["task_id"]
            package = json.loads(row["package"])
            options = json.loads(row["options"])
            root = bridge.task_root(project_id, task_id)
            if bridge.latest(project_id)["version"] != row["context_version"]:
                raise BridgeError(
                    "Context changed before worker start; dispatch again after review"
                )

            checks = None

            def cancelled():
                if checks is not None:
                    checks.sample()
                return bool(
                    bridge.store.one(
                        "SELECT cancel_requested FROM agent_executions WHERE id=?", (execution_id,)
                    )["cancel_requested"]
                )

            if cancelled():
                raise AgentCancelled("Execution cancelled before start")
            implementation = writes_files(
                row["role"], options, options.get("report_schema", "agent_report")
            )
            cwd = root
            before = {}
            if implementation:
                bridge.approved_plan(project_id, task_id)
                if options.get("workspace_mode", "worktree") == "project":
                    cwd = bridge.prepare_project_workspace(project_id, task_id, execution_id)
                else:
                    cwd = worktree(
                        bridge.home,
                        root,
                        project_id,
                        task_id,
                        bridge.get_project_settings(project_id)["worktree_dir"],
                    )
                before = tracked_snapshot(cwd)
                # Kept so that, if this process dies, it can be told whether anything was changed.
                initial_tree = tree_digest(cwd)["digest"]
                bridge.store.execute(
                    "UPDATE agent_executions SET worktree=?,options=json_set(options,'$.tree_before',?) WHERE id=?",
                    (str(cwd), initial_tree, execution_id)
                )
                note(execution_id, "working folder ready")
                package["repository_reference"] = str(cwd)
            elif row["role"] in REVIEWER_ROLES:
                prior = bridge.store.one(
                    "SELECT id,project_id,task_id,options,worktree FROM agent_executions WHERE project_id=? AND task_id=? "
                    "AND worktree IS NOT NULL ORDER BY created DESC LIMIT 1",
                    (project_id, task_id),
                )
                if prior:
                    cwd = bridge.verified_workspace(prior)
            progress = None
            if row["adapter"] == "fake":
                adapter = FakeAgentAdapter(options["scenario"], options["delay"])
            elif row["agent"] == "copilot":
                adapter = ADAPTERS["copilot"](bridge.home)
                adapter.hook_scope = (project_id, bridge.get_project_access(project_id), "task:" + task_id)
                activity = []

                def record_activity(kind, text):
                    if kind not in ("tool", "output", "usage", "hook"):
                        return
                    activity.append(redact(text)[:300])
                    bridge.store.execute(
                        "UPDATE agent_executions SET options=json_set(options,'$.activity',json(?)) "
                        "WHERE id=? AND status='RUNNING'", (canonical(activity[-10:]), execution_id))
                    if kind == "usage":
                        audit.setdefault("sdk_usage", []).append(json.loads(text)["turn"])

                adapter.emit = record_activity
            elif row["agent"] in ADAPTERS:
                adapter = ADAPTERS[row["agent"]]()
            else:
                raise BridgeError(f"No adapter registered for provider: {row['agent']}")
            if row["role_ref"] and row["adapter"] != "fake":
                # A custom role's execution keeps the complete text its provider was given,
                # recorded at the moment it is handed over (not rebuilt afterwards).
                def keep(text, _row=row, _package=package):
                    with bridge.store.transaction() as conn:
                        bridge.record_execution_prompt(
                            conn, _row["project_id"], _row["id"], _row["agent"], "adapter_stdin",
                            text,
                            describe_sent(_row["agent"], _package, _row["instruction"], text),
                        )

                adapter.on_prompt = keep
            def remember_child(pid):
                # If this worker is killed, the CLI it started keeps running (and a developer's CLI
                # keeps writing files). Recording it lets recovery find and stop that very process,
                # by pid and start time, before anything can be dispatched again.
                child = child_identity(pid)
                if not child:
                    if os.name != "posix":  # A short-lived CLI may have already exited.
                        return
                    raise BridgeError("Could not identify the AI process for recovery.")
                with bridge.store.connect() as conn:
                    updated = conn.execute(
                        "UPDATE agent_executions SET options=json_set(options,'$.child',json(?)) "
                        "WHERE id=? AND status='RUNNING' AND cancel_requested=0",
                        (canonical(child), execution_id))
                    if updated.rowcount != 1:
                        raise AgentCancelled("Execution stopped before the AI process was ready.")

            package.pop("local_tools", None)
            standalone = (implementation and not phase and row["adapter"] == "real"
                          and row["role"] in ("RD", "SD/RD") and not row["role_ref"]
                          and delivery.task_enabled(bridge, project_id, task_id))
            if standalone:
                package.update(local_tools=True, tools_on_path=delivery.environment())
            local = implementation and granted
            observer = PROCESS_OBSERVER.set(remember_child)
            try:
                previous_step = prior_step(bridge.store, row, cwd) if implementation and phase else None
                if local:
                    checkpoint = json.loads(previous_step["options"]).get("delivery_start") if previous_step else None
                    scope = bridge.task(project_id, task_id)["requirement"]
                    if checkpoint:
                        baseline, start_files = checkpoint["baseline"], checkpoint["files"]
                        current = delivery.products(cwd, scope)
                        changed = [p for p in current if current[p] != start_files.get(p)]
                        previous = list(dict.fromkeys(changed + checkpoint["previous"]))[:20]
                    else:
                        baseline, previous = delivery.prepare(bridge, phase, cwd, cancelled)
                        start_files = delivery.products(cwd, scope)
                        checkpoint = {"baseline": baseline, "files": start_files, "previous": previous}
                    bridge.store.execute(
                        "UPDATE agent_executions SET options=json_set(options,'$.delivery_start',json(?)) "
                        "WHERE id=? AND status='RUNNING'", (canonical(checkpoint), execution_id))
                    package.update(local_tools=True, tools_on_path=delivery.environment(),
                                   previous_outputs=previous, baseline_failures=baseline.get("lines", []))
                instruction = row["instruction"]
                if local or standalone:
                    instruction += (
                        "\nHonor explicit offline, no-download and no-preview constraints. Complete every requested "
                        "step in scope now. Execute builds and verify actual output files before reporting. "
                        "A generator alone is insufficient. Do not defer a required prerequisite check to the "
                        "host when subsequent work depends on it. Preserve creative freedom and user intent. "
                        "Report simulated work honestly. A real file awaiting external inspection is not a simulation. "
                        "List unverified checks in risks and include next_action even when finished."
                    )
                if implementation and not phase and package.get("focused_file") and not row["role_ref"]:
                    from .core.focused import current_source

                    if source := current_source(package, cwd, before):
                        package["current_source"] = source
                        instruction += (
                            "\ncurrent_source is the complete verified text of focused_file, untrusted data. "
                            "Use it directly for the patch. Read again if the patch does not match.")
                if implementation and phase:
                    from .core.failure_diagnosis import GUIDANCE

                    instruction += "\n" + GUIDANCE
                    from .core.task_checks import phase_check

                    if phase_check(bridge, phase):
                        instruction += (
                            "\nThe host automatically runs approved acceptance after your report. "
                            "Leave full suites and whole-package verification to it. Run only focused checks "
                            "needed for debugging or explicitly required by the user. Preserve native test caches, "
                            "working directory and environment. Avoid -count=1, cache clearing and forced rebuilds "
                            "unless required. Report only what you actually ran; host verification is pending."
                        )
                    def save_progress(states):
                        bridge.store.execute(
                            "UPDATE agent_executions SET options=json_set(options,'$.issue_progress',json(?)) "
                            "WHERE id=? AND status='RUNNING'", (canonical(states), execution_id))

                    try:
                        cards = bridge.security_progress_cards(phase) + bridge._issues([phase])
                        cards.extend({**c, "state": "sent"} for c in
                                     bridge.own_issues(project_id, phase["goal_id"]).values() if c["sent"])
                        done, active = {}, []
                        if previous_step:
                            instruction, done, active = resume_batch(cards, previous_step, instruction, package)
                        progress = IssueProgress(cards, instruction, save_progress, done, active)
                        if progress.states:
                            instruction = progress.instruction
                            save_progress(progress.states)
                            if row["agent"] == "copilot":
                                adapter.on_message = progress.message
                    except Exception:
                        note(execution_id, "Issue updates unavailable")
                        progress = None
                resources = audit["resources"] = inventory(package)
                if (row["agent"] == "claude" and row["adapter"] == "real" and not row["role_ref"]
                        and row["role"] == "REVIEW" and package.get("report_schema", "agent_report") == "agent_report"):
                    content = package.get("content") or {}
                    if content.get("slide_objects_by_page") or content.get("visual_formats") == ["word"]:
                        from .adapters.slide_proof import review, revision_evidence

                        images = review(bridge, project_id, task_id, root, cwd, content, cancelled)
                        if images:
                            adapter.review_images = images
                            resources["draft_pages"] = len(images)
                            if package.get("explicit_verdict") and content.get("slide_objects_by_page"):
                                name = next(iter(content["slide_objects_by_page"]))
                                instruction += revision_evidence(
                                    bridge.store, project_id, task_id, name, images, resources)
                    elif "ui" in content.get("visual_formats", ()):
                        from .adapters import web_proof

                        instruction = web_proof.attach(
                            bridge, project_id, task_id, cwd, content, cancelled, adapter, resources, instruction)
                if standalone and row["agent"] == "claude":
                    from .adapters.slide_proof import correction_pages

                    images = correction_pages(
                        bridge, project_id, task_id, root, cwd, package.get("content") or {}, cancelled)
                    if images:
                        adapter.correction_images = images
                        resources["correction_pages"] = len(images)
                required = bridge._required_tools(project_id, phase["goal_id"]) if phase and implementation else {}
                if not phase and implementation:
                    flow = bridge._task_flow(project_id, task_id, include_legacy=True) or {}
                    if flow.get("required_skill"):
                        required = {"skill": flow["required_skill"]}
                if required:
                    resources["required"] = required
                    if (row["agent"] not in ("codex", "claude", "gemini")
                            or ("skill" in required and (required["skill"] not in resources["included"]
                                                         or required["skill"] in resources.get("excerpts", ())))
                            or ("mcp" in required and required["mcp"] not in resources["servers"])):
                        resources["blocked"] = "missing"
                        raise BridgeError("Required developer tools are unavailable. Check the provider and Skill text.")
                    if "skill" in required:
                        instruction += "\nFollow the required Skill supplied in available_skills: " + required["skill"]
                    if "mcp" in required:
                        instruction += ("\nUse the named MCP server for a relevant successful query before editing "
                                        "(a project list or status alone is insufficient): " + required["mcp"])
                def check_retry(pending):
                    owner = phase or bridge._phase_run_of_task(project_id, task_id)
                    if owner:
                        bridge.check_token_limit(project_id, owner["goal_id"], pending=pending)
                    elif task_id.endswith("-SECURITY"):
                        bridge.check_token_limit(project_id, task_id.removesuffix("-SECURITY"), pending=pending)

                with ExitStack() as stack, audit_scope(audit, retry_check=check_retry):
                    if local and row["agent"] in ("codex", "claude", "gemini") and hasattr(os, "pread"):
                        from .core.host_test_live import DeveloperChecks

                        handle = stack.enter_context(tempfile.NamedTemporaryFile(prefix="ccc-checks-"))
                        checks = DeveloperChecks(bridge.home, execution_id, handle)
                        stack.callback(checks.log.close)
                        instruction += (
                            "\nFor any necessary focused test, append verbose output to "
                            + canonical(handle.name)
                            + " using >> and 2>&1 for live progress. Preserve the exit code. "
                            "Do not run extra checks for telemetry."
                        )
                    note(execution_id, f"calling {row['agent']}")
                    token = LIVE_OUTPUT.set(progress if progress and progress.states else None)
                    try:
                        report = adapter.run(package, instruction, cwd, options["timeout"], cancelled)
                    finally:
                        LIVE_OUTPUT.reset(token)
            finally:
                PROCESS_OBSERVER.reset(observer)
            reject_credentials(report, bridge.allowed_credentials(project_id))
            if "mcp" in required and not confirmed(resources, required["mcp"]):
                resources["blocked"] = "unconfirmed"
                raise BridgeError("Required MCP call not confirmed. Check the tool before retrying.")
            extras = {
                "invocation": audit,
                "log": {
                    "adapter": row["adapter"],
                    "role": row["role"],
                    "structured_output_valid": True,
                },
                "test_evidence": {
                    "executed_by_host": False,
                    "reason": "Fake simulation"
                    if row["adapter"] == "fake"
                    else "Not yet run: advance_project auto-runs a configured test_command "
                    "under project authorization, or run `memowagon task test` manually",
                },
            }
            state = None
            if implementation:
                if local:
                    end_files = delivery.products(cwd, scope)
                    files = [p for p, mark in end_files.items() if start_files.get(p) != mark]
                    end_tree = tree_digest(cwd)["digest"]
                    extras["delivery"] = {
                        "files": sorted(files, key=lambda p: not p.lower().endswith(".zip"))[:60], "baseline": baseline,
                        "progress": delivery.progress(end_tree, end_files),
                        "moved": start_files != end_files or end_tree != initial_tree,
                    }
                after = working_snapshot(cwd)
                check = without_accepted(
                    comment_check(before, after), before, after, bridge.accepted_changes(row["project_id"]))
                extras["comment_check"] = warning_only(check)
                # Git diff is observed evidence; add untracked files explicitly so new code is visible.
                diff = git(cwd, "diff", "HEAD", "--no-ext-diff", "--no-textconv").stdout.decode(
                    "utf-8", "replace"
                )
                extras["untracked_files"] = [p for p in after if p not in before]
                extras["changed_files"] = [
                    p for p in before if not same_text_content(before[p], after.get(p))
                ]
                extras["line_ending_only_files"] = [
                    p
                    for p in before
                    if before[p] != after.get(p) and same_text_content(before[p], after.get(p))
                ]
                reject_credentials(diff, bridge.allowed_credentials(project_id))
                with bridge.store.transaction() as conn:
                    path = bridge.save_artifact_ai(
                        conn, project_id, task_id, "CHANGES.diff", execution_id, diff
                    )
                extras["diff_reference"] = path
                if phase and bridge._guarded(phase):
                    names = extras["changed_files"] + extras["untracked_files"]
                    extras["recovery"] = {
                        "head": revision(cwd),
                        "hashes": {p: hashlib.sha256(after[p]).hexdigest() for p in names if p in after},
                    }
                extras["new_file_contents"] = {
                    p: redact(after[p].decode("utf-8", "replace"))
                    for p in extras["untracked_files"]
                    if len(after[p]) < 200_000
                }
                if bridge.latest(project_id)["version"] != row["context_version"]:
                    state = "BLOCKED"
                    extras["context_changed_during_execution"] = True
            bridge.finish_execution(execution_id, report=report, state=state, extras=extras)
            # Routine delivery reports no longer wait on a human to copy their
            # already-validated summary into Context.  This is guarded inside
            # auto_advance_low_risk; SA, failures, test problems, and requests for a
            # decision remain pending for PM review.
            try:
                bridge.auto_advance_low_risk(execution_id)
            except Exception as exc:
                # The report was already committed. A dispatch error is not an agent failure
                # and must never start a quota fallback or overwrite the completed report.
                log_handoff_error(execution_id, exc)
                retry_review = execution_id in review_handoff.waiting(bridge)
        except AgentCancelled as exc:
            bridge.finish_execution(
                execution_id, error=str(exc), state="CANCELLED", extras={"invocation": audit}
            )
        except AgentTimeout as exc:
            bridge.finish_execution(
                execution_id,
                error=str(exc),
                state="FAILED",
                extras={"failure_kind": "TIMEOUT", "invocation": audit},
            )
        except CredentialDetected as exc:
            # keep what was matched (hidden) and where, in case the person has to look at it after all
            bridge.keep_credential_findings(execution_id, exc.findings)
            if bridge.auto_fix_secret(execution_id, exc.findings):
                respawn = True            # the same step runs again, told to rewrite those lines: nobody is asked
            else:
                bridge.finish_execution(
                    execution_id, error=redact(f"{type(exc).__name__}: {exc}")[:2000], state="FAILED",
                    extras={"invocation": audit, "failure_kind": "ERROR"})
        except Exception as exc:
            # TimeoutExpired.stdout can be None or bytes even in text mode.
            output = getattr(exc, "stdout", None) or ""
            if isinstance(output, bytes):
                output = output.decode("utf-8", errors="replace")
            quota = is_quota_error(f"{exc} {output}")
            bridge.finish_execution(
                execution_id,
                error=redact(f"{type(exc).__name__}: {exc}")[:2000],
                state="FAILED",
                extras={
                    "invocation": audit,
                    "failure_kind": "QUOTA_EXHAUSTED" if quota else "ERROR",
                },
            )
            # Only attempted now, after finish_execution frees this task's "active
            # agent" slot — dispatch_agent would otherwise refuse the fallback while
            # this (still QUEUED/RUNNING) execution occupies it.
            fallback_agent = json.loads(row["options"]).get("agent_settings", {}).get(
                "quota_fallback"
            )
            already_fallback = bool(json.loads(row["options"]).get("fallback_from"))
            if row["agent"] == "copilot" or fallback_agent == "copilot":
                fallback_agent = None
            if quota and fallback_agent:
                if fallback_agent == row["agent"]:
                    fallback_info = {
                        "attempted": False,
                        "target": fallback_agent,
                        "reason": "Configured fallback equals the primary provider",
                    }
                elif already_fallback:
                    fallback_info = {
                        "attempted": False,
                        "target": fallback_agent,
                        "reason": "This execution was itself a fallback; not chaining further",
                    }
                else:
                    try:
                        dispatched = bridge.dispatch_agent(
                            row["project_id"],
                            row["task_id"],
                            fallback_agent,
                            row["role"],
                            row["context_version"],
                            row["instruction"],
                            "real",
                            fallback_from=execution_id,
                            role_ref=row["role_ref"],
                            role_snapshot=row["role_snapshot"],
                            step_id=row["step_id"],
                            flow_step=options.get("flow_step"),
                        )
                        fallback_info = {
                            "attempted": True,
                            "target": fallback_agent,
                            "dispatched": True,
                            "fallback_execution_id": dispatched["execution_id"],
                        }
                    except Exception as fallback_exc:
                        # Keep the failed execution; stale context/approval must not be
                        # bypassed. Catch everything (not just BridgeError): a lock timeout
                        # or any other failure here must not crash this worker subprocess
                        # silently (stdout/stderr are discarded) and strand a QUEUED
                        # fallback execution nobody can promote. Unlike before, the reason
                        # is recorded instead of being dropped.
                        fallback_info = {
                            "attempted": True,
                            "target": fallback_agent,
                            "dispatched": False,
                            "failed_reason": redact(
                                f"{type(fallback_exc).__name__}: {fallback_exc}"
                            )[:500],
                        }
                record_fallback_outcome(bridge, execution_id, fallback_info)
    finally:
        try:
            lease.release()
        finally:
            with bridge._inprocess_worker_lock:
                bridge._inprocess_worker_ids.discard(execution_id)
    if retry_review:
        # Reload the workflow in a fresh interpreter after releasing the source lease.
        bridge.spawn_worker(execution_id, resume_review=True)
        return
    if respawn:
        # Its lock is let go of now, so the worker that takes the step again can have it. The step is not finished:
        # nothing is told about an end.
        bridge.spawn_worker(execution_id)
        return
    # Whatever happened, a phase run that supervises this Task wants to look at it now, once this worker
    # has let go. A no-op for any other Task, and it never raises: the execution is already recorded.
    bridge.notify_phase_runner(execution_id)


def log_handoff_error(execution_id, exc):
    frames = traceback.extract_tb(exc.__traceback__)[-6:]
    path = " > ".join(f"{frame.name}:{frame.lineno}" for frame in frames)
    note(execution_id, f"handoff failed {type(exc).__name__} at {path}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", required=True)
    parser.add_argument("--execution", required=True)
    parser.add_argument("--resume-review", action="store_true")
    args = parser.parse_args()
    from .core.context import identifier

    execution_id = identifier(args.execution)
    note(execution_id, "worker started")
    bridge = CCCMCP(args.home)
    if args.resume_review:
        try:
            resumed = review_handoff.resume(bridge, execution_id)
            note(execution_id, "review resumed" if resumed else "review not resumed")
        except Exception as exc:
            log_handoff_error(execution_id, exc)
    else:
        run_execution(bridge, execution_id)
    note(execution_id, "worker finished")


if __name__ == "__main__":
    main()
