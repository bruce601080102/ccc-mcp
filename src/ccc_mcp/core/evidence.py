from ..adapters.git import git, tracked_snapshot, working_snapshot
from ..adapters.storage import decode
from ..infra.security import (
    comment_check,
    redact,
    reject_credentials,
    same_text_content,
    without_accepted,
)


def warning_only(check):
    """Mark a comment check as something to tell the owner. A removed or unreadable comment no longer
    holds the work; results saved before this have no mark and are still waited on."""
    return check if check["ok"] else {**check, "warning_only": True}


def implementation_evidence(bridge, row, cwd):
    before, after = tracked_snapshot(cwd), working_snapshot(cwd)
    check = without_accepted(
        comment_check(before, after), before, after, bridge.accepted_changes(row["project_id"]))
    diff = git(cwd, "diff", "HEAD", "--no-ext-diff", "--no-textconv").stdout.decode(
        "utf-8", "replace"
    )
    reject_credentials(diff, bridge.allowed_credentials(row["project_id"]))
    with bridge.store.transaction() as conn:
        reference = bridge.save_artifact_ai(
            conn, row["project_id"], row["task_id"], "CHANGES.diff", row["id"], diff
        )
    new = [p for p in after if p not in before]
    extras = {
        "comment_check": warning_only(check),
        "diff_reference": reference,
        "untracked_files": new,
        "changed_files": [p for p in before if not same_text_content(before[p], after.get(p))],
        "line_ending_only_files": [
            p
            for p in before
            if before[p] != after.get(p) and same_text_content(before[p], after.get(p))
        ],
        "new_file_contents": {
            p: redact(after[p].decode("utf-8", "replace")) for p in new if len(after[p]) < 200_000
        },
    }
    state = None
    if bridge.latest(row["project_id"])["version"] != row["context_version"]:
        state = "BLOCKED"
        extras["context_changed_during_execution"] = True
    return extras, state


def comment_review(execution):
    """(violations, unchecked) of a finished step: Python files that lost comments, and existing
    files of other languages that ccc-mcp could not check. Both empty for a clean step."""
    if not execution or execution["status"] != "SUCCEEDED":
        return [], []
    result = (decode(execution, "result") or {}).get("result") or {}
    check = result.get("comment_check") or {}
    if check.get("ok", True) or check.get("warning_only"):
        return [], []
    return list(check.get("violations") or []), list(check.get("requires_human_review") or [])


def unchecked_comment_files(execution):
    """Every file a person has to look at before a finished step's result is used."""
    violations, unchecked = comment_review(execution)
    return [*violations, *unchecked]
