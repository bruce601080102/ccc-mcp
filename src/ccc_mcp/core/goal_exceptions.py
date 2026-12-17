"""An explicit local decision about one verification and one reviewed file."""
import re

from ..infra.errors import BridgeError
from .goal_verify import tree_digest


def failed_checks(host):
    """Require every pytest failure name, even when the beginning of the log was clipped."""
    if (not host.get("executed_by_host") or host.get("returncode") != 1 or host.get("interrupted")
            or host.get("runtime_blocked") or host.get("passed") is not False):
        return []
    output = (host.get("stdout") or "").strip()
    summary = output.splitlines()[-1] if output else ""
    count = re.search(r"\b(\d+) failed\b", summary)
    names = re.findall(r"^FAILED (\S+::\S+)", output, re.M)
    if (not count or re.search(r"\b(?:errors?|interrupted)\b", summary, re.I)
            or len(set(names)) != int(count[1]) or len(names) != len(set(names))):
        return []
    return sorted(names)


def record(service, project, run_id, verification, file, tests, findings, criteria=()):
    """Only accept the exact test list and findings explicitly named by the owner."""
    run = service._owned(project, run_id)
    last = service._latest_verification(run)
    evidence = last["evidence"]
    reviews = service._security_events(run, "goal_security_reviewed")
    review = reviews[-1] if reviews else {}
    matched = sorted(i["id"] for i in review.get("items", [])
                     if re.sub(r":\d+(?:-\d+)?$", "", i["file"]) == file)
    root = service.goal_root(project, run["goal_id"])
    digest = evidence.get("tree", {}).get("digest")
    if (run["status"] != "WAITING_USER" or run["reason"] != "FINAL_VERIFICATION_FAILED"
            or last["id"] != verification or last["status"] != "FAILED" or review.get("tree") != verification
            or not matched or sorted(findings) != matched or not tests
            or sorted(tests) != failed_checks(evidence["host_test"])
            or not set(criteria) <= {c["id"] for c in evidence["criteria"]}
            or evidence["ledger_count"] != len(service._ledger(run_id))
            or evidence["plan_sha256"] != run["plan_sha256"]
            or not digest or tree_digest(root)["digest"] != digest):
        raise BridgeError("The review, files or failed checks changed. No exception was recorded.")
    detail = {"goal_run_id": run_id, "verification": verification, "review_seq": review["seq"],
              "file": file, "tests": sorted(tests), "findings": matched, "tree": digest, "criteria": sorted(criteria)}
    with service.store.transaction() as conn:
        goal = service._goal(conn, project, run["goal_id"])
        if (goal["cancelled"] or service._plan_problem(run, goal) or not conn.execute(
                "SELECT 1 FROM goal_runs WHERE id=? AND updated=? AND status='WAITING_USER' "
                "AND reason='FINAL_VERIFICATION_FAILED'", (run_id, run["updated"])).fetchone()):
            raise BridgeError("The goal changed.")
        service._set_goal_status(
            run_id, "WAITING_USER", expect=("WAITING_USER",), reason="EXCEPTIONS_RECORDED",
            kind="goal_exception_recorded", actor=service._goal_actor(), transaction=conn,
            detail={"verification": verification, "exception": detail})
    return service.get_goal_run(project, run_id)
