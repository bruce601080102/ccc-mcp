"""Reuse per-item checkpoints inside one interrupted developer step only."""
import json

from .issue_progress import batch


def prior_step(store, row, cwd):
    options = json.loads(row["options"])
    if row["worktree"] == str(cwd) and (options.get("issue_progress") or options.get("delivery_start")):
        return row  # a dead worker was requeued with the same execution id
    previous = store.one(
        "SELECT id,role,options,worktree,status,instruction,result FROM agent_executions "
        "WHERE project_id=? AND task_id=? AND created<? ORDER BY created DESC LIMIT 1",
        (row["project_id"], row["task_id"], row["created"]))
    if previous and previous["role"] == "REVIEW" and previous["status"] == "SUCCEEDED":
        # A security repair is still the same batch. Reopen only explicitly challenged fixes.
        gate = store.one("SELECT detail FROM flow_gate_results WHERE source_execution_id=?", (previous["id"],))
        if gate:
            detail = json.loads(gate["detail"])
            if detail.get("security_recheck"):
                builder = store.one(
                    "SELECT options,worktree,instruction FROM agent_executions WHERE project_id=? AND task_id=? "
                    "AND role=? AND status='SUCCEEDED' AND created<? ORDER BY created DESC LIMIT 1",
                    (row["project_id"], row["task_id"], row["role"], row["created"]))
                if builder and builder["worktree"] == str(cwd):
                    prior = json.loads(builder["options"])
                    for key in detail["security_recheck"]:
                        prior.get("issue_progress", {}).pop(key, None)
                    return {**dict(builder), "options": json.dumps(prior)}
    if not previous or previous["role"] != row["role"] or previous["worktree"] != str(cwd):
        return None
    earlier = json.loads(previous["options"])
    if (earlier.get("flow_step") != options.get("flow_step")
            and options.get("fallback_from") != previous["id"]):
        return None
    if previous["status"] in ("FAILED", "CANCELLED", "INTERRUPTED"):
        return previous
    if previous["status"] == "SUCCEEDED":
        report = (json.loads(previous["result"] or "{}").get("report") or {})
        if report.get("needs_revision") and "CONTINUE (automatic" in row["instruction"]:
            return previous
    return None


def compact(content, replacements):
    if isinstance(content, dict):
        return {key: compact(value, replacements) for key, value in content.items()}
    if isinstance(content, list):
        return [compact(value, replacements) for value in content]
    if isinstance(content, str):
        for claim, marker in replacements:
            content = content.replace(claim, marker)
    return content


def resume_batch(cards, previous, instruction, package):
    """The prior feedback may be absent from a fresh restart prompt. Restore only unfinished items."""
    old = json.loads(previous["options"]).get("issue_progress") or {}
    assigned = batch(cards, previous["instruction"])
    assigned.update(batch(cards, instruction))
    done, active, replacements, remaining = {}, [], [], []
    for card in cards:
        key, claim = card["id"], card["text"]
        if key not in assigned and key not in old:
            continue
        if card.get("environment") or card.get("state") not in ("open", "sent"):
            continue
        if old.get(key) == "done":
            done[key] = "done"
            if card.get("detail"):
                replacements.append((claim + card["detail"], "[already fixed]"))
            replacements.append((claim, "[already fixed]"))
            continue
        if old.get(key) == "active":
            active.append(key)
        if claim not in instruction:
            evidence = f" | evidence: {card['evidence']}" if card.get("evidence") else ""
            remaining.append(claim + card.get("detail", "") + evidence)
    if replacements:
        instruction = compact(instruction, replacements)
        if "content" in package:
            package["content"] = compact(package["content"], [(text, marker) for text, marker in replacements
                                                               if len(text) >= 12])
    if remaining:
        instruction += "\nUnfinished items from the interrupted step:\n" + "\n".join(remaining)
    instruction += (
        "\nRESUME in the existing workspace. Preserve completed changes and outputs. "
        "Inspect only the relevant current diff and files first. Do not redo finished work or repeat "
        "successful setup. Continue partial edits in place. If nothing remains, return the required report. "
        "Report missing or conflicting evidence honestly. Do not skip required verification."
    )
    if done:
        instruction += f" {len(done)} previously fixed item(s) excluded, pending independent review."
    return instruction, done, active
