"""A stopped stage said again for someone who is not a programmer (core/plain.py)."""

import pytest
from phase_support import drive_goal, make_ready_goal, scripted_test
from starlette.testclient import TestClient

from ccc_mcp.adapters.agents.base import REPORT_MODELS
from ccc_mcp.core.plain_model import PlainNote
from ccc_mcp.interfaces.web import create_app


@pytest.fixture
def env(bridge, human, tmp_path, monkeypatch):
    bridge.planning_adapter_default = bridge.phase_adapter_default = bridge.goal_adapter_default = "fake"
    bridge.spawn_phase_worker = lambda run_id: None
    bridge.spawn_goal_worker = lambda run_id: None
    bridge.asked = []
    bridge.spawn_plain_worker = lambda project_id, run_id: bridge.asked.append((project_id, run_id))
    return bridge


def stopped(env, tmp_path):
    goal = make_ready_goal(env, scripted_test(tmp_path, ["fail"]), phases=1)
    run = env.start_goal_run("demo", goal["id"], adapter="fake", pm_scenario="needs_human")
    return drive_goal(env, run["id"])


def test_a_stop_is_asked_for_once_rewritten_and_then_shown(env, tmp_path):
    view = stopped(env, tmp_path)
    assert view["plain"]["status"] == "none"

    assert env.request_plain("demo", view["id"])["status"] == "pending"
    assert env.asked == [("demo", view["id"])]
    env.write_plain("demo", view["id"])                    # what the spawned process does

    shown = env.get_goal_run("demo", view["id"])["plain"]
    assert shown["status"] == "ok" and shown["summary"].startswith("Plain:")
    assert [item["level"] for item in shown["items"]] == ["must", "no_action"], "most important first"
    env.request_plain("demo", view["id"])
    assert len(env.asked) == 1, "the same words are not rewritten again"


def test_the_rewrite_reads_only_what_the_card_says_and_changes_nothing_about_the_run(env, tmp_path):
    view = stopped(env, tmp_path)
    source = env.plain_source("demo", view)
    assert source["report"]["why"], source
    assert "buttons" not in source, "the rewrite is given no button to name: only the page says what to press"

    env.write_plain("demo", view["id"])

    after = env.get_goal_run("demo", view["id"])
    assert (after["status"], after["reason"], after["detail"]) == (view["status"], view["reason"], view["detail"])
    assert REPORT_MODELS["plain_note"] is PlainNote


def test_a_rewrite_that_failed_says_so_and_is_tried_again_only_when_asked(env, tmp_path, monkeypatch):
    view = stopped(env, tmp_path)

    def broken(*args):
        raise RuntimeError("quota used up")

    monkeypatch.setattr(env, "_ask_plain", broken)
    env.write_plain("demo", view["id"])

    assert env.get_goal_run("demo", view["id"])["plain"]["status"] == "failed"
    assert env.request_plain("demo", view["id"])["status"] == "failed" and not env.asked
    assert env.request_plain("demo", view["id"], retry=True)["status"] == "pending" and env.asked


def test_the_page_asks_through_the_console(env, tmp_path, monkeypatch):
    view = stopped(env, tmp_path)
    app = create_app(env.home, token="t")
    monkeypatch.setattr(type(app.state.bridge), "spawn_plain_worker", lambda self, *args: None)
    client = TestClient(app)
    url = f"/api/projects/demo/goal-runs/{view['id']}/plain"

    assert client.post(url, json={}).status_code == 401
    answered = client.post(url, json={}, headers={"X-CCC-UI-Token": "t"})

    assert answered.status_code == 200 and answered.json()["status"] == "pending", answered.text


@pytest.mark.parametrize("text, language, expected", [
    ("帳號驗證與資料庫安全性尚未經獨立審查；請由審查代理檢查。", "en", True),
    ("套件在指定 Python 3.14 環境的安裝與程式行為尚未驗證", "en", True),
    ("Account checks are not reviewed yet", "en", False),
    ("Python 3.14 與 FastAPI 的設定", "en", False),          # a few Chinese words among code names: left as it is
    ("Account checks have not been reviewed by anyone yet.", "zh-TW", True),
    ("帳號驗證尚未審查", "zh-TW", False),
    ("pytest", "zh-TW", False),                              # too short to be a sentence
])
def test_only_a_text_in_another_language_than_the_projects_is_translated(text, language, expected):
    from ccc_mcp.core.plain import needs_translation

    assert needs_translation(text, language) is expected


def test_cards_are_put_into_plain_words_once_in_the_background_and_the_original_stays(env, tmp_path, monkeypatch):
    from ccc_mcp.core import plain

    view = stopped(env, tmp_path)
    cards = [item for item in view["issues"] if plain.wants_plain(item)]
    assert cards and view["translating"]["status"] == "none" and all("translation" not in c for c in cards)
    started = []
    monkeypatch.setattr(plain.subprocess, "Popen", lambda argv, **kw: started.append(argv))

    assert env.request_translation("demo", view["id"])["status"] == "pending"
    assert started and "--translate" in started[0]
    env.write_translations("demo", view["id"])             # what the spawned process does

    shown = env.get_goal_run("demo", view["id"])
    assert shown["translating"] is None
    assert all(item["translation"] == f"[translated] {item['text']}" for item in shown["issues"]
               if plain.wants_plain(item))
    env.request_translation("demo", view["id"])
    assert len(started) == 1, "what was translated is not translated again"


def test_a_translation_that_fails_is_not_tried_again_at_once_and_the_cards_stay_as_written(env, tmp_path, monkeypatch):
    from ccc_mcp.core import plain

    view = stopped(env, tmp_path)
    monkeypatch.setattr(type(env), "_ask_translation", lambda *args: (_ for _ in ()).throw(RuntimeError("no tool")))
    started = []
    monkeypatch.setattr(plain.subprocess, "Popen", lambda argv, **kw: started.append(argv))

    env.write_translations("demo", view["id"])

    shown = env.get_goal_run("demo", view["id"])
    assert shown["translating"]["status"] == "failed" and not any("translation" in i for i in shown["issues"])
    env.request_translation("demo", view["id"])
    assert not started


def test_reading_aids_count_partial_codex_usage_even_on_failure_and_cache_hits_are_free(env, tmp_path, monkeypatch):
    import json

    from ccc_mcp.infra.telemetry import record_output

    view = stopped(env, tmp_path)
    original = env._plain_tool

    def tool(current):
        fake, settings = original(current)
        run = fake.run

        def report(package, *args):
            record_output("codex", json.dumps({"type": "turn.completed", "usage": {
                "input_tokens": 1000, "cached_input_tokens": 100, "output_tokens": 200}}))
            if package["report_schema"] == "plain_note":
                raise RuntimeError("invalid response")
            return run(package, *args)

        monkeypatch.setattr(fake, "run", report)
        return fake, settings

    monkeypatch.setattr(env, "_plain_tool", tool)
    for _ in range(2):
        env.write_plain("demo", view["id"])
        env.write_translations("demo", view["id"])
    report = env.goal_run_usage("demo", view["id"])
    assert report["costs"]["plain_usage"] == report["costs"]["translation_usage"] == 1200
    assert report["spent"]["input"] == 2000 and report["spent"]["output"] == 400
    assert report["lineage"]["current"] == 2400 and report["lineage"]["estimated"] == 2


def test_reading_aids_use_a_real_subprocess_and_the_selected_provider(env, monkeypatch):
    import json
    import sys

    from ccc_mcp.adapters.agents import codex
    from ccc_mcp.adapters.agents.base import run_process

    goal = env.create_goal("demo", "Explain a stop")
    view = {"goal_id": goal["id"], "adapter": "real"}
    monkeypatch.setattr(env, "_plain_tool", lambda _: (codex.CodexAdapter(), {"provider": "codex"}))
    monkeypatch.setattr(codex, "probe", lambda *args: sys.executable)
    replies = iter([{"summary": "Please review", "items": []}, {"texts": ["Ready"]}])

    def cli(argv, cwd, prompt, timeout, cancelled):
        path = argv[argv.index("--output-last-message") + 1]
        code = ("import pathlib, sys; pathlib.Path(sys.argv[1]).write_text(sys.argv[2], encoding='utf-8');"
                "print(sys.argv[3])")
        event = {"type": "turn.completed", "usage": {"input_tokens": 42, "output_tokens": 8}}
        return run_process([sys.executable, "-c", code, path, json.dumps(next(replies)), json.dumps(event)],
                           cwd, prompt, timeout, cancelled)

    monkeypatch.setattr(codex, "run_process", cli)
    source = {"language": "en", "situation": "WAITING_USER", "report": {"why": "Check this"}}
    assert env._ask_plain("demo", view, source)["summary"] == "Please review"
    assert env._ask_translation("demo", view, "en", ["準備完成"]) == ["Ready"]
    usage = env.goal_planning_usage("demo", goal["id"])
    assert usage["costs"] == {"plain_usage": 50, "translation_usage": 50}
    assert usage["cli_starts"] == 2


def test_reading_preferences_default_off_and_only_opt_in_can_switch_tools(env, monkeypatch):
    from ccc_mcp.core import plain
    from ccc_mcp.infra.errors import BridgeError

    seen = []

    def installed(name):
        seen.append(name)
        if name == "codex":
            raise BridgeError("missing")

    monkeypatch.setattr(plain, "native_executable", installed)
    monkeypatch.setattr(env, "_goal_run", lambda _: {"project_id": "demo", "goal_id": "goal",
                                                   "id": "run", "adapter": "real", "pm_settings": "{}"})
    monkeypatch.setattr(env, "goal_pm_settings", lambda *args: {"provider": "codex"})
    assert not any(env.reading_settings("demo").values())
    with pytest.raises(BridgeError, match="unavailable"):
        env._plain_tool({"id": "run"})
    assert seen == ["codex"]
    env.save_reading_settings("demo", {"explain": False, "translate": False, "fallback": True})
    assert env._plain_tool({"id": "run"})[1]["provider"] == "claude"
    assert seen == ["codex", "codex", "claude"]


def test_automatic_card_help_only_translates_foreign_text_after_opt_in(env, monkeypatch):
    goal = env.create_goal("demo", "Translate only foreign cards")
    local = "這項檢查發現有一些測試尚未完成，請先查看原因。"
    foreign = "The project is missing the configuration file."
    view = {"goal_id": goal["id"], "issues": [{"text": local}, {"text": foreign}]}
    monkeypatch.setattr(env, "get_goal_run", lambda *args: view)
    monkeypatch.setattr(env, "get_project_settings", lambda *args: {"language": "zh-TW"})
    calls = []

    def translate(project, current, language, batch):
        calls.append(batch)
        return ["請先檢查設定檔。"]

    monkeypatch.setattr(env, "_ask_translation", translate)
    env.write_translations("demo", "run", automatic=True)
    assert not calls
    env.save_reading_settings("demo", {"explain": False, "translate": True, "fallback": False})
    env.write_translations("demo", "run", automatic=True)
    env.write_translations("demo", "run", automatic=True)
    assert calls == [[foreign]]
    view["goal_id"] = env.create_goal("demo", "Capped goal", token_limit=500)["id"]
    view["issues"] = [{"text": "A different translation that should not run."}]
    env.write_translations("demo", "run", automatic=True)
    assert calls == [[foreign]]
