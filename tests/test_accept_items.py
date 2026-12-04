"""What a person has already accepted is not asked about, or held against the work, again."""

from ccc_mcp.core.flows import judge_gate
from ccc_mcp.infra.security import change_mark, comment_check, without_accepted

CODE = "0123456789ab"
ACCEPTED = {CODE: "The old library still uses eval"}


def revise(*findings):
    return {"needs_revision": True, "findings": list(findings)}


def test_a_review_over_accepted_items_only_does_not_hold_the_work():
    cited = f"[major] [accepted {CODE}] eval is still there, said another way | evidence: lib/a.sh:12"
    same_words = "[major] The old library still uses eval | evidence: lib/a.sh:12"
    for role in ("REVIEW", "AR"):
        gate = judge_gate(role, revise(cited, same_words), "normal", ACCEPTED)
        assert gate["verdict"] == "PASS" and gate["accepted"] == [cited, same_words], gate


def test_only_what_the_person_accepted_stops_counting():
    made_up = "[major] [accepted ffffffffffff] A new bug | evidence: a.py:1"
    other = "[major] A new bug | evidence: a.py:2"
    gate = judge_gate("REVIEW", revise(made_up, other, f"[major] [accepted {CODE}] x"), "normal", ACCEPTED)
    assert gate["verdict"] == "NEEDS_REVISION"
    assert [item["claim"] for item in gate["blocking"]] == [made_up, other]
    # nothing accepted: a tag changes nothing
    assert judge_gate("REVIEW", revise(f"[major] [accepted {CODE}] x"), "normal")["verdict"] == "NEEDS_REVISION"


def test_a_file_is_asked_about_again_only_when_its_change_differs():
    before = {"README.md": b"old\n", "app.py": b"# keep\nx = 1\n"}
    after = {"README.md": b"new\n", "app.py": b"x = 1\n"}
    seen = {("README.md", change_mark(before, after, "README.md")), ("app.py", change_mark(before, after, "app.py"))}
    check = without_accepted(comment_check(before, after), before, after, seen)
    # lost Python comments are never let through this way
    assert check["violations"] == ["app.py"] and check["already_accepted"] == ["README.md"]
    assert check["requires_human_review"] == [] and not check["ok"]
    for changed_before, changed_after in ((before, {**after, "README.md": b"newer\n"}),
                                          ({**before, "README.md": b"another commit\n"}, after)):
        again = without_accepted(comment_check(changed_before, changed_after), changed_before, changed_after, seen)
        assert again["requires_human_review"] == ["README.md"]
