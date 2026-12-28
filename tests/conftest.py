import os
import shutil
import stat
import subprocess

import clean_machine
import pytest

from ccc_mcp.service import CCCMCP

# Typer forces colour whenever GITHUB_ACTIONS (or FORCE_COLOR / PY_COLORS) is set, and then splits an
# option such as `--confirm-host-tests-stopped` across escape codes, so a plain substring check on
# `--help` output passes on a laptop and fails on a CI runner. Tests read plain text everywhere.
try:
    import typer.rich_utils as _typer_rich_utils

    _typer_rich_utils.FORCE_TERMINAL = False
except ImportError:  # a Typer without rich help formatting has nothing to turn off
    pass


def pytest_configure(config):
    # Before any test is collected: they see a clean computer, as CI does (see clean_machine). The run of the real,
    # signed-in tools (`-m real_agents`) is the one that must see this one.
    if config.option.markexpr.strip() == "real_agents":
        os.environ["CCC_TEST_REAL_MACHINE"] = "1"
    if os.environ.get("CCC_TEST_REAL_MACHINE") != "1":
        clean_machine.apply()


@pytest.fixture(autouse=True)
def _ccc_mcp_waits_for_a_person_in_old_tests(monkeypatch):
    """ccc-mcp decides for the person where it can (answers a step's question, sends a failed Delivery PM's work to the
    developer). Most tests use such a stop only as a convenient place to reach, so they ask for the old behaviour; the
    tests of the new one switch it back on with `monkeypatch.delenv("CCC_MCP_ASK_BEFORE_DECIDING")`."""
    monkeypatch.setenv("CCC_MCP_ASK_BEFORE_DECIDING", "1")


def pytest_addoption(parser):
    parser.addoption(
        "--shard", default="1/1",
        help="run only part of the suite, as INDEX/COUNT (for example 2/4); CI uses it to spread the "
             "slow platforms over several runners. The parts together are the whole suite.",
    )


def remove_tree(path):
    """Remove a test Git repository, including read-only object files on Windows."""

    def make_writable_and_retry(function, name, exc_info):
        try:
            os.chmod(name, os.stat(name).st_mode | stat.S_IWRITE)
            function(name)
        except OSError:
            raise exc_info[1]

    shutil.rmtree(path, onerror=make_writable_and_retry)


@pytest.fixture(scope="session")
def _template_repository(tmp_path_factory):
    """The tiny committed Git project every `bridge` test starts from, built once per run (a worker
    process under xdist) and copied, instead of running four git subprocesses for every test."""
    repo = tmp_path_factory.mktemp("template") / "repository"
    repo.mkdir()
    (repo / "app.py").write_text(
        "# original comment\ndef value():\n    return 1\n", encoding="utf-8"
    )
    for args in [
        ["init"],
        ["add", "."],
        ["-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-m", "initial"],
    ]:
        # The template is copied as soon as this fixture returns. Git's background maintenance
        # can otherwise create and remove locks while copytree is walking the template.
        subprocess.run(
            ["git", "-c", "maintenance.auto=false", "-c", "gc.auto=0", "-C", str(repo), *args],
            check=True, capture_output=True,
        )
    return repo


@pytest.fixture
def bridge(tmp_path, monkeypatch, _template_repository):
    repo = tmp_path / "repository"
    shutil.copytree(_template_repository, repo)
    service = CCCMCP(tmp_path / "home")
    service.register_project(repo, "demo", "建立可跨 Session 恢復的測試專案")
    monkeypatch.setattr(service, "spawn_worker", lambda execution_id: None)
    return service


@pytest.fixture
def human(monkeypatch):
    # Tests substitute the operator ceremony, never a production approved=true API.
    monkeypatch.setattr("ccc_mcp.core.approval.confirm_local", lambda *args: "test-principal")


def approve(bridge, task="TASK-0001", plan="PLAN-A"):
    version = bridge.latest("demo")["version"]
    bridge.propose_plan("demo", task, plan, "新增 value API；保留原始註解。", version)
    bridge.request_approval("demo", task, plan)
    return bridge.approve_local("demo", task, plan)


def dispatch(bridge, role="SA", **kwargs):
    return bridge.dispatch_agent(
        "demo",
        "TASK-0001",
        "codex" if role in {"SA", "REVIEW"} else "claude",
        role,
        bridge.latest("demo")["version"],
        "執行當前任務",
        adapter="fake",
        **kwargs,
    )


# Files whose tests start real worker processes, real pytest host tests or a real browser. They are the
# slow part of the suite and stay in the full run; `pytest -m "not integration"` is the fast loop.
INTEGRATION_FILES = {
    "test_goal_run.py", "test_goal_run_acceptance.py", "test_goal_run_crash.py",
    "test_goal_run_web_cli.py", "test_phase_acceptance.py", "test_phase_runner.py",
    "test_host_test_recovery.py", "test_goal_worker_kill.py", "test_orphan_provider.py",
    "test_work_e2e.py", "test_ui_browser.py",
}


# What the shape of the project must keep to: the tools ChatGPT is offered and their number, the console's files and
# their order, the release workflow's triggers, the clean test machine. Quick, so that `scripts/quick_check.py` runs them
# before every commit; the whole suite has to be a slower step of its own.
CONTRACT_FILES = {
    "test_ui_static.py", "test_release_workflows.py", "test_clean_machine.py", "test_net.py", "test_mcp_cli.py",
    "test_screenshots.py",
}
CONTRACT_TESTS = {"test_the_tunnel_launches_this_exact_server_and_ships_the_goal_tools_with_honest_annotations"}
# Only how the console looks or is worded: colour, position, what is folded, a phrase. Run on this computer, not on
# GitHub (`Package checks` leaves `look` out). A test that also shows something works or is protected does not belong
# here, even if it looks at the page too.
LOOK_TESTS = {
    "test_sidebar_locale_options_have_readable_opaque_colors_in_both_themes",
    "test_experience_cards_group_visual_issues_and_hide_measurements",
    "test_the_stop_page_says_where_the_run_is_and_shows_urgency_as_a_lamp",
    "test_a_stop_is_said_in_plain_words_with_the_original_folded_beneath",
    "test_a_card_shows_its_plain_wording_with_the_original_under_it",
    "test_an_error_that_is_translated_twice_says_it_once",
    "test_solved_problems_sit_closed_under_the_open_ones",
    "test_skills_installed_from_the_market_are_marked_apart_from_those_already_there",
    "test_the_chat_room_grows_so_alerts_and_the_composer_never_squeeze_the_messages_out",
    "test_nothing_moves_behind_the_glass",
}


def pytest_collection_modifyitems(config, items):
    for item in items:
        if item.path.name in INTEGRATION_FILES:
            item.add_marker(pytest.mark.integration)
        if item.path.name in CONTRACT_FILES or item.originalname in CONTRACT_TESTS:
            item.add_marker(pytest.mark.contract)
        if item.originalname in LOOK_TESTS:
            item.add_marker(pytest.mark.look)
    # `--shard INDEX/COUNT`: deal the tests out one by one, in a fixed order, so every part gets a share
    # of each slow file. The tests do not depend on one another (they already run on any worker under
    # xdist).
    index, count = (int(part) for part in config.getoption("--shard").split("/"))
    if count == 1:
        return
    ordered = sorted(items, key=lambda item: item.nodeid)
    mine = {id(item) for position, item in enumerate(ordered) if position % count == index - 1}
    skipped = [item for item in items if id(item) not in mine]
    config.hook.pytest_deselected(items=skipped)
    items[:] = [item for item in items if id(item) in mine]
