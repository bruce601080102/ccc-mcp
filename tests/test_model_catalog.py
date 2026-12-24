"""The model and thinking-level choices the console offers come from the installed CLIs."""

import json
import threading

import pytest
from starlette.testclient import TestClient

from ccc_mcp.adapters import model_catalog
from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.interfaces.web import create_app

TOKEN = "test-session-token"

CODEX_CATALOG = json.dumps({"models": [
    {"slug": "gpt-a", "display_name": "GPT A", "description": "Fast", "visibility": "list",
     "default_reasoning_level": "low",
     "supported_reasoning_levels": [{"effort": "low", "description": "Quick"},
                                    {"effort": "high", "description": "Deep"}]},
    {"slug": "internal-reviewer", "display_name": "Internal", "visibility": "hide",
     "supported_reasoning_levels": [{"effort": "low"}]},
    {"slug": "gpt-b", "display_name": "GPT B", "visibility": "list",
     "supported_reasoning_levels": [{"effort": "medium"}, {"effort": "high"}]},
]})

CLAUDE_HELP = """
  --effort <level>                      Effort level for the current session
                                        (low, medium, high, xhigh, max)
  --model <model>                       Model for the current session. Provide
                                        an alias for the latest model (e.g.
                                        'fable', 'opus', or 'sonnet') or a
                                        model's full name (e.g.
                                        'claude-fable-5').
"""


@pytest.fixture(autouse=True)
def fresh_cache():
    model_catalog._cache.clear()
    yield
    model_catalog._cache.clear()


def test_codex_catalog_lists_only_models_meant_for_use_with_their_own_levels():
    models = model_catalog.parse_codex_models(CODEX_CATALOG)
    assert [m["id"] for m in models] == ["gpt-a", "gpt-b"]
    assert models[0]["label"] == "GPT A" and models[0]["efforts"] == ["low", "high"]
    assert models[0]["effort_notes"]["high"] == "Deep" and models[0]["default_effort"] == "low"
    assert models[1]["efforts"] == ["medium", "high"]


@pytest.mark.parametrize("text", ["not json", "{}", '{"models": [{"visibility": "hide", "slug": "x"}]}'])
def test_an_unusable_codex_answer_is_an_error_not_an_empty_list(text):
    with pytest.raises(BridgeError):
        model_catalog.parse_codex_models(text)


def test_claude_aliases_and_levels_are_read_from_its_help_text():
    assert model_catalog.parse_claude_help(CLAUDE_HELP) == (
        ["fable", "opus", "sonnet"], ["low", "medium", "high", "xhigh", "max"])
    assert model_catalog.parse_claude_help("nothing useful here") == ([], [])


def test_the_catalog_comes_from_the_cli_and_is_kept_for_a_while(monkeypatch):
    calls = []

    def run(argv):
        calls.append(argv[1:])
        if "--list-models" in argv:
            return json.dumps([{"id": "gemini-test"}])
        return CODEX_CATALOG if argv[1] == "debug" else CLAUDE_HELP

    monkeypatch.setattr(model_catalog, "native_executable", lambda name: f"/bin/{name}")
    monkeypatch.setattr(model_catalog, "_run", run)
    first = model_catalog.provider_models()
    assert first["gemini"]["source"] == "cli" and first["gemini"]["models"][0]["id"] == "gemini-test"
    assert first["codex"]["source"] == "cli"
    assert first["codex"]["efforts"] == ["low", "high", "medium"]
    assert [m["id"] for m in first["claude"]["models"]] == ["fable", "opus", "sonnet", "haiku", "claude-haiku-5-5"]
    model_catalog.provider_models()
    assert len(calls) == 3                      # the second call used the cache
    model_catalog.provider_models(refresh=True)
    assert len(calls) == 6


def test_a_missing_or_unreadable_cli_falls_back_to_a_built_in_list_and_says_so(monkeypatch):
    def gone(name):
        raise BridgeError("not installed")

    monkeypatch.setattr(model_catalog, "native_executable", gone)
    result = model_catalog.provider_models()
    assert result["codex"]["source"] == "builtin" and result["codex"]["reason"] == "not_installed"
    assert result["codex"]["models"] == []       # no list to offer: the console shows a text box
    assert [m["id"] for m in result["claude"]["models"]] == ["opus", "sonnet", "haiku", "claude-haiku-5-5"]

    model_catalog._cache.clear()
    monkeypatch.setattr(model_catalog, "native_executable", lambda name: f"/bin/{name}")
    monkeypatch.setattr(model_catalog, "_run", lambda argv: "garbage")
    assert model_catalog.provider_models()["claude"]["source"] == "builtin"


def test_the_console_serves_the_catalog_to_the_session_only(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr("ccc_mcp.interfaces.web.provider_models",
                        lambda refresh: seen.append(refresh) or {"codex": {"models": []}})
    app = create_app(tmp_path / "home", token=TOKEN)
    anonymous = TestClient(app)
    client = TestClient(app, headers={"X-CCC-UI-Token": TOKEN})
    assert anonymous.get("/api/provider-models").status_code == 401
    assert client.get("/api/provider-models").json() == {"providers": {"codex": {"models": []}}}
    client.get("/api/provider-models?refresh=1")
    assert seen == [False, True]


def test_the_defaults_come_from_the_users_own_cli_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(model_catalog.Path, "home", classmethod(lambda cls: tmp_path))
    assert model_catalog.configured_defaults("codex") == {"model": "", "effort": ""}
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex" / "config.toml").write_text(
        'model = "gpt-x"\nmodel_reasoning_effort = "high"\n', encoding="utf-8")
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text('{"model": "opus"}', encoding="utf-8")
    assert model_catalog.configured_defaults("codex") == {"model": "gpt-x", "effort": "high"}
    assert model_catalog.configured_defaults("claude") == {"model": "opus", "effort": ""}
    # A model of another provider is not passed on (its setup is not carried into a run), nor shown as ours.
    (tmp_path / ".codex" / "config.toml").write_text(
        'model = "llama"\nmodel_provider = "ollama"\nmodel_reasoning_effort = "nonsense"\n', encoding="utf-8")
    assert model_catalog.own_defaults("codex") == {"model": "", "effort": ""}
    (tmp_path / ".codex" / "config.toml").write_text('model = "--oops"\n', encoding="utf-8")
    assert model_catalog.own_defaults("codex")["model"] == ""
    (tmp_path / ".codex" / "config.toml").write_text("not = [valid", encoding="utf-8")
    assert model_catalog.configured_defaults("codex") == {"model": "", "effort": ""}


def test_an_old_list_is_shown_at_once_and_renewed_behind_it(monkeypatch):
    calls, release = [], threading.Event()
    release.set()

    def run(argv):
        release.wait(5)
        calls.append(argv[1:])
        if "--list-models" in argv:
            return json.dumps([{"id": "gemini-test"}])
        return CODEX_CATALOG if argv[1] == "debug" else CLAUDE_HELP

    monkeypatch.setattr(model_catalog, "native_executable", lambda name: f"/bin/{name}")
    monkeypatch.setattr(model_catalog, "_run", run)
    first = model_catalog.provider_models()
    monkeypatch.setattr(model_catalog, "CACHE_SECONDS", 0)
    release.clear()                                    # the CLIs now take their time

    again = model_catalog.provider_models()            # does not wait for them

    assert again == first and len(calls) == 3
    release.set()
    model_catalog.wait_for_renewal(5)
    assert len(calls) == 6


def test_warming_at_start_and_a_page_asking_meanwhile_ask_each_cli_once(monkeypatch):
    calls, release = [], threading.Event()

    def run(argv):
        release.wait(5)
        calls.append(argv[1:])
        if "--list-models" in argv:
            return json.dumps([{"id": "gemini-test"}])
        return CODEX_CATALOG if argv[1] == "debug" else CLAUDE_HELP

    monkeypatch.setattr(model_catalog, "native_executable", lambda name: f"/bin/{name}")
    monkeypatch.setattr(model_catalog, "_run", run)
    model_catalog.warm()
    answers = []
    page = threading.Thread(target=lambda: answers.append(model_catalog.provider_models()))
    page.start()
    release.set()
    page.join(5)
    model_catalog.wait_for_renewal(5)

    assert answers and answers[0]["codex"]["source"] == "cli"
    assert len(calls) == 3


def test_models_on_this_computer_are_offered_under_codex_and_run_through_their_server(monkeypatch):
    import http.server

    from ccc_mcp.adapters.agents.codex import codex_model_flags

    answers = {"/api/tags": {"models": [{"name": "gemma4:31b"}, {"name": "bad name"}]},
               "/v1/models": {"data": [{"id": "qwen3-coder"}]}}

    class Server(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps(answers[self.path]).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        monkeypatch.setattr(model_catalog, "LOCAL_SERVERS", {
            "ollama": ("Ollama", base + "/api/tags", "models", "name"),
            "lmstudio": ("LM Studio", base + "/v1/models", "data", "id"),
        })
        assert model_catalog.local_models() == []                     # the tests never ask the real servers
        monkeypatch.delenv("CCC_MCP_LOCAL_MODELS")
        found = model_catalog.local_models()
    finally:
        server.shutdown()
    assert [(item["id"], item["local"], item["efforts"]) for item in found] == [
        ("ollama:gemma4:31b", True, []), ("lmstudio:qwen3-coder", True, [])]
    assert codex_model_flags("ollama:gemma4:31b", "high") == ["-c", 'model_provider="ollama"', "--model", "gemma4:31b"]
    assert codex_model_flags("gpt-5.5", "high") == ["--model", "gpt-5.5", "-c", "model_reasoning_effort=high"]
    assert codex_model_flags("", "") == []


def test_replacing_cli_refreshes_only_its_models_immediately(tmp_path, monkeypatch):
    codex = tmp_path / "codex"
    codex.write_text("old")
    monkeypatch.setattr(model_catalog, "native_executable", lambda name: str(tmp_path / name))
    calls = []

    def read(argv):
        calls.append(argv[0])
        return CODEX_CATALOG.replace("gpt-a", codex.read_text()) if argv[1] == "debug" else CLAUDE_HELP

    monkeypatch.setattr(model_catalog, "_run", read)
    assert model_catalog.provider_models()["codex"]["models"][0]["id"] == "old"
    codex.write_text("new-model")
    assert model_catalog.provider_models()["codex"]["models"][0]["id"] == "new-model"
    assert calls == [str(codex), str(tmp_path / "claude"), str(tmp_path / "gemini"), str(codex)]


def test_claude_initialization_keeps_versions_and_effort_without_account_data(monkeypatch):
    def run(argv):
        assert "--input-format" in argv and "--no-session-persistence" in argv and "--strict-mcp-config" in argv
        response = {"request_id": "catalog", "subtype": "success", "response": {
            "account": "private", "models": [
                {"value": "default"}, {"value": "opus", "resolvedModel": "claude-opus-5-5",
                                       "displayName": "Opus 5.5", "supportedEffortLevels": ["low", "high"]},
                {"value": "claude-sonnet-4-6", "displayName": "Sonnet 4.6", "supportsEffort": False},
                {"value": "--invalid"}, None]}}
        return "ignored\n" + json.dumps({"type": "control_response", "response": response})

    monkeypatch.setattr(model_catalog, "_run", run)
    models, _ = model_catalog._claude("test")
    assert [m["id"] for m in models] == ["opus", "claude-opus-5-5", "claude-sonnet-4-6"]
    assert models[1]["efforts"] == ["low", "high"] and models[2]["supports_effort"] is False
    assert "private" not in str(models)
