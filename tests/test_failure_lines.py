"""Which lines of a failed host test a person is shown, and what makes two failures "the same"."""

from ccc_mcp.core.goal_repair import failure_signature


def go_output(test="TestBlocks", message="blocks_test.go:19: BLOCKED_CONFIG", seconds="21.216"):
    """What `go test ./...` prints when one package of several fails. The failure is in the middle
    and the log ends with the packages that passed."""
    return (
        "ok  \texample/cmd/tool\t9.304s\n"
        "?   \texample/internal/config\t[no test files]\n"
        f"--- FAIL: {test} (0.00s)\n"
        f"    {message}\n"
        "FAIL\n"
        f"FAIL\texample/internal/core\t{seconds}s\n"
        "ok  \texample/internal/probe\t(cached)\n"
        "ok  \texample/internal/scope\t(cached)\n"
        "?   \texample/internal/session\t[no test files]\n"
        "ok  \texample/internal/state\t(cached)\n"
        "FAIL\n"
    )


def test_a_go_failure_shows_the_failing_test_not_the_packages_that_passed():
    _, _, shown = failure_signature(go_output(), "")

    assert shown == [
        "--- FAIL: TestBlocks (0.00s)",
        "blocks_test.go:19: BLOCKED_CONFIG",
        "FAIL\texample/internal/core\t21.216s",
    ]


def test_different_go_failures_are_told_apart_and_timings_do_not_count():
    first = failure_signature(go_output(), "")[0]

    assert failure_signature(go_output(seconds="3.5"), "")[0] == first
    assert failure_signature(go_output(test="TestOther"), "")[0] != first
    assert failure_signature(go_output(message="blocks_test.go:30: wrong status"), "")[0] != first


def test_a_go_build_failure_shows_what_the_compiler_said():
    stdout = "FAIL\texample/internal/core [build failed]\nok  \texample/internal/state\t(cached)\nFAIL\n"
    stderr = "# example/internal/core\ninternal/core/engine.go:53:2: undefined: observe\n"

    _, _, shown = failure_signature(stdout, stderr)

    assert shown == [
        "internal/core/engine.go:53:2: undefined: observe",
        "FAIL\texample/internal/core [build failed]",
    ]


def test_many_packages_failing_to_build_do_not_crowd_out_the_reason():
    stdout = "".join(f"FAIL\texample/internal/p{n} [build failed]\n" for n in range(6)) + "FAIL\n"
    stderr = "# example/internal/core\ninternal/core/engine.go:53:2: undefined: observe\n"

    _, _, shown = failure_signature(stdout, stderr)

    assert shown[0] == "internal/core/engine.go:53:2: undefined: observe"


def test_a_package_that_could_not_be_set_up_keeps_the_reason():
    stdout = "FAIL\t./... [setup failed]\nFAIL\n"
    stderr = "# ./...\npattern ./...: directory prefix . does not contain main module\n"

    _, _, shown = failure_signature(stdout, stderr)

    assert "pattern ./...: directory prefix . does not contain main module" in shown[:3]
    assert shown[-1] == "FAIL\t./... [setup failed]"


def test_a_go_panic_is_shown():
    stdout = (
        "panic: runtime error: invalid memory address or nil pointer dereference\n"
        "FAIL\texample/internal/core\t0.4s\n"
        "ok  \texample/internal/state\t(cached)\n"
    )

    _, _, shown = failure_signature(stdout, "")

    assert shown[0].startswith("panic: runtime error")
    assert not any(line.startswith("ok") for line in shown)


def test_output_nothing_recognises_still_shows_its_last_lines():
    _, _, shown = failure_signature("building\nsomething went wrong\n", "")

    assert shown == ["building", "something went wrong"]
