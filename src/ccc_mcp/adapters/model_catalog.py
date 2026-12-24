"""Models and effort levels the installed Codex / Claude Code CLIs say they support.

The console shows these as a drop-down so nobody has to know a model id by heart:

* Codex has a real catalog: `codex debug models` prints every model with its display name and
  the reasoning levels that model accepts.
* Claude Code returns aliases and pinned versions in the session initialization response.
  Older CLIs fall back to the examples in their help.

Anything the CLI does not answer (not installed, older version, unexpected output) falls back to a
short built-in list and says so (`source`), so the console never ends up with an empty drop-down it
cannot explain. What is stored and later passed to the CLI is still validated by
core/configuration.py; this module only offers choices.
"""

import json
import os
import re
import subprocess
import threading
import time
import tomllib
import urllib.request
from pathlib import Path

from ..infra.errors import BridgeError
from .agents.base import native_executable

CACHE_SECONDS = 600
COMMAND_TIMEOUT = 25

# Used when a CLI cannot be asked. Aliases are accepted by `claude --model`; effort names are the
# ones core/configuration.py accepts for the provider.
FALLBACK = {
    "gemini": {"models": [], "efforts": []},
    "claude": {
        "models": ["opus", "sonnet", "haiku", "claude-haiku-5-5"],
        "efforts": ["low", "medium", "high", "xhigh", "max"],
    },
    "codex": {"models": [], "efforts": ["low", "medium", "high", "xhigh"]},
}

_cache: dict[str, tuple[float, dict, tuple | None]] = {}
_lock = threading.Lock()
# One question at a time per CLI: whoever arrives while it is being asked takes the same answer.
_asking = {p: threading.Lock() for p in FALLBACK}
_renewals: list[threading.Thread] = []


def _run(argv):
    # A control request is not a user message. EOF terminates this non-persistent
    # process. Never log the response: it also carries account metadata.
    init = "--input-format" in argv
    request = {"type": "control_request", "request_id": "catalog", "request": {"subtype": "initialize"}}
    result = subprocess.run(
        argv, capture_output=True, encoding="utf-8", errors="replace", timeout=7 if init else COMMAND_TIMEOUT,
        check=False, cwd=Path.home(), stdin=None if init else subprocess.DEVNULL,
        input=json.dumps(request) + "\n" if init else None,
    )
    if result.returncode != 0:
        raise BridgeError(f"{Path(argv[0]).name} exited with status {result.returncode}")
    return result.stdout


def parse_codex_models(text):
    """Models Codex lists for use (hidden ones are internal), in the CLI's own order."""
    try:
        catalog = json.loads(text)
    except ValueError as exc:
        raise BridgeError("Codex returned a model list that is not JSON") from exc
    models = []
    for item in catalog.get("models", []) if isinstance(catalog, dict) else []:
        slug = item.get("slug") if isinstance(item, dict) else None
        if not isinstance(slug, str) or not slug or item.get("visibility") not in (None, "list"):
            continue
        levels = [
            level for level in item.get("supported_reasoning_levels") or []
            if isinstance(level, dict) and isinstance(level.get("effort"), str)
        ]
        models.append({
            "id": slug,
            "label": item.get("display_name") or slug,
            "description": item.get("description") or "",
            "efforts": [level["effort"] for level in levels],
            "effort_notes": {level["effort"]: level.get("description") or "" for level in levels},
            "default_effort": item.get("default_reasoning_level") or "",
        })
    if not models:
        raise BridgeError("Codex listed no models")
    return models


def parse_claude_help(text):
    """(model aliases, effort levels) named in `claude --help`; either may be empty."""
    flat = re.sub(r"\s+", " ", text)
    aliases = re.search(r"alias for the latest model \(e\.g\. ([^)]*)\)", flat)
    efforts = re.search(r"--effort <level> .*?\(([^)]*)\)", flat)
    return (
        re.findall(r"'([A-Za-z0-9][A-Za-z0-9._-]*)'", aliases.group(1)) if aliases else [],
        [part.strip() for part in efforts.group(1).split(",") if part.strip()] if efforts else [],
    )


def _claude_choice(name):
    label = "Haiku 5.5" if name == "claude-haiku-5-5" else name.capitalize()
    return {"id": name, "label": label, "description": "", "efforts": [], "effort_notes": {}, "default_effort": ""}


def _claude_versions(text):
    """Keep only model choices and capabilities from our own initialization reply."""
    for line in text.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("type") != "control_response":
            continue
        result = event.get("response")
        if not isinstance(result, dict) or result.get("request_id") != "catalog" or result.get("subtype") != "success":
            continue
        data = result.get("response")
        if not isinstance(data, dict) or not isinstance(data.get("models"), list):
            continue
        entries = {}
        for item in data["models"]:
            if not isinstance(item, dict):
                continue
            name = _text(item.get("value"))
            resolved = _text(item.get("resolvedModel"))
            if name == "default" or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:/+-]{0,159}", name):
                continue
            label = _text(item.get("displayName"))[:100]
            levels = item.get("supportedEffortLevels")
            choices = [name]
            if resolved != name and re.fullmatch(r"claude-[a-zA-Z0-9_.-]{1,153}", resolved):
                choices.append(resolved)
            for code in choices:
                choice = _claude_choice(code)
                if label and (code == resolved or name.startswith("claude-") or not resolved):
                    choice["label"] = label
                choice["advertised"] = True
                if item.get("supportsEffort") is False:
                    choice["supports_effort"] = False
                elif isinstance(levels, list):
                    choice["efforts"] = [e for e in FALLBACK["claude"]["efforts"] if e in levels]
                entries[code] = choice
        return list(entries.values())
    return []


def _claude(executable):
    try:
        text = _run([executable, "--safe-mode", "--print", "--verbose", "--input-format", "stream-json",
                     "--output-format", "stream-json", "--no-session-persistence", "--strict-mcp-config",
                     "--mcp-config", '{"mcpServers":{}}', "--tools", "", "--setting-sources", ""])
        if models := _claude_versions(text):
            return models, FALLBACK["claude"]["efforts"].copy()
    except (BridgeError, OSError, subprocess.SubprocessError):
        text = ""
    aliases, efforts = parse_claude_help(text if "--model <model>" in text else _run([executable, "--help"]))
    if not aliases and not efforts:
        raise BridgeError("Claude Code's help did not name models or effort levels")
    # --help shows examples, not an exhaustive catalog. Keep both the rolling alias and the pinned ID.
    models = [_claude_choice(name) for name in dict.fromkeys([*aliases, *FALLBACK["claude"]["models"]])]
    for model in models:
        model["advertised"] = model["id"] in aliases and bool(efforts)
    return models, efforts or FALLBACK["claude"]["efforts"]


def _codex(executable):
    models = parse_codex_models(_run([executable, "debug", "models"]))
    levels = []
    for model in models:
        levels.extend(level for level in model["efforts"] if level not in levels)
    return models, levels or FALLBACK["codex"]["efforts"]


def _fallback(provider, reason):
    spec = FALLBACK[provider]
    models = [_claude_choice(name) for name in spec["models"]] if provider == "claude" else []
    return {"source": "builtin", "models": models, "efforts": list(spec["efforts"]), "reason": reason}


def _discover(provider):
    try:
        executable = native_executable(provider)
    except BridgeError:
        return _fallback(provider, "not_installed")
    try:
        if provider == "gemini":
            from .gemini_cli import command, model_choices
            models = model_choices(_run([*command(executable), "--list-models", "--output-format", "json"]))
            efforts = []
        else:
            models, efforts = (_codex if provider == "codex" else _claude)(executable)
    except (BridgeError, OSError, subprocess.SubprocessError) as exc:
        return _fallback(provider, str(exc))
    return {"source": "cli", "models": models, "efforts": efforts, "reason": ""}


def _text(value):
    return value.strip() if isinstance(value, str) and value.strip() else ""


def configured_defaults(provider):
    """The model and thinking level the person set for the CLI, shown in the console as "Default":
    {"model": ..., "effort": ...}.

    Read from the user's own CLI settings (Codex: ~/.codex/config.toml; Claude Code:
    ~/.claude/settings.json). ccc-mcp runs both without those files, so it passes these two itself
    (own_defaults). An empty string means the file does not say, so the CLI's built-in default applies
    and only the CLI knows it. A Codex model that belongs to another model provider is left out: that
    provider's setup is not carried into a run. Read on every call: the files change without us.
    """
    home = Path.home()
    try:
        if provider == "gemini":
            from .gemini_cli import default_model
            return {"model": default_model(), "effort": ""}
        if provider == "codex":
            data = tomllib.loads((home / ".codex" / "config.toml").read_text(encoding="utf-8"))
            own_provider = _text(data.get("model_provider")) in ("", "openai")
            return {"model": _text(data.get("model")) if own_provider else "",
                    "effort": _text(data.get("model_reasoning_effort"))}
        data = json.loads((home / ".claude" / "settings.json").read_text(encoding="utf-8"))
        data = data if isinstance(data, dict) else {}
        return {"model": _text(data.get("model")), "effort": _text(data.get("effortLevel"))}
    except (OSError, ValueError):
        return {"model": "", "effort": ""}


def own_defaults(provider):
    """The configured defaults that can be passed to the CLI when a role names none. Running without the
    person's settings file would otherwise use the CLI's built-in default while the console shows theirs."""
    found = configured_defaults(provider)
    model = found["model"]
    if len(model) > 160 or model.startswith("-") or any(char.isspace() for char in model):
        model = ""
    return {"model": model,
            "effort": found["effort"] if found["effort"] in FALLBACK[provider]["efforts"] else ""}


# Models running on this computer, which Codex runs with `--oss --local-provider <server>`. Each is offered under
# Codex as "<server>:<model>" (core/configuration.py accepts that name; adapters/agents/codex.py splits it again).
LOCAL_SERVERS = {
    "ollama": ("Ollama", "http://127.0.0.1:11434/api/tags", "models", "name"),
    "lmstudio": ("LM Studio", "http://127.0.0.1:1234/v1/models", "data", "id"),
}


def local_model(model):
    """(server, model name) for a model run on this computer, else None."""
    server, _, name = str(model or "").partition(":")
    return (server, name) if server in LOCAL_SERVERS and name else None


def local_models(timeout=1.5):
    """The models Ollama and LM Studio have on this computer, when they are running. Asked every time: it is quick,
    and a model pulled a minute ago should be offered."""
    if os.environ.get("CCC_MCP_LOCAL_MODELS") == "0":
        return []
    found = []
    for server, (label, url, key, field) in LOCAL_SERVERS.items():
        try:
            # straight to this computer, never through a proxy set for the internet
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=timeout) as response:
                items = json.load(response).get(key) or []
        except (OSError, ValueError, AttributeError):
            continue
        for item in items:
            name = item.get(field) if isinstance(item, dict) else None
            if isinstance(name, str) and name and len(name) < 140 and not any(char.isspace() for char in name):
                found.append({"id": f"{server}:{name}", "label": f"{name} · {label}",
                              "description": f"Runs on this computer through {label}", "efforts": [],
                              "effort_notes": {}, "default_effort": "", "local": True})
    return found


def _identity(provider):
    try:
        path = Path(native_executable(provider)).resolve()
        stat = path.stat()
        return str(path), stat.st_ino, stat.st_size, stat.st_mtime_ns
    except (BridgeError, OSError):
        return None


def invalidate(provider):
    with _asking[provider], _lock:
        _cache.pop(provider, None)


def _ask(provider, not_before):
    """Ask the CLI and keep the answer, unless someone else got one at or after `not_before`."""
    with _asking[provider]:
        with _lock:
            hit = _cache.get(provider)
        identity = _identity(provider)
        if hit and hit[2] != identity:
            hit = None
        if hit and hit[0] >= not_before:
            return hit[1]
        found = _discover(provider)
        # A CLI that failed to answer this once does not take away the list it gave before.
        if (hit and hit[1]["source"] == "cli" and found["source"] == "builtin"
                and found["reason"] != "not_installed"):
            found = hit[1]
        with _lock:
            _cache[provider] = (time.monotonic(), found, identity)
        return found


def _in_background(provider):
    thread = threading.Thread(target=_ask, args=(provider, time.monotonic()), daemon=True,
                              name=f"model-list-{provider}")
    with _lock:
        _renewals[:] = [item for item in _renewals if item.is_alive()]
        if any(item.name == thread.name for item in _renewals):
            return
        _renewals.append(thread)
    thread.start()


def wait_for_renewal(timeout=None):
    """Wait for the questions running in the background (tests)."""
    with _lock:
        running = list(_renewals)
    for thread in running:
        thread.join(timeout)


def warm():
    """Ask both CLIs now, without waiting: called when the console starts, so the first dialog that offers
    models already has them."""
    for provider in ("codex", "claude", "gemini"):
        _in_background(provider)


def provider_models(refresh=False):
    """{"codex": {...}, "claude": {...}}: models, effort levels and where they came from.

    Asking a CLI can take seconds, so an answer is kept. After ten minutes the kept one is still given at
    once while the CLI is asked again behind it; `refresh` asks and waits.
    """
    now = time.monotonic()
    result = {}
    for provider in ("codex", "claude", "gemini"):
        with _lock:
            hit = _cache.get(provider)
        if hit and not refresh and hit[2] == _identity(provider):
            if now - hit[0] >= CACHE_SECONDS:
                _in_background(provider)
            result[provider] = hit[1]
            continue
        # With nothing kept, an answer another caller is getting right now is good enough.
        result[provider] = _ask(provider, now if refresh else 0)
    local = local_models()
    result["codex"] = {**result["codex"], "models": [*result["codex"]["models"], *local]}
    return {name: {**found, "defaults": configured_defaults(name)} for name, found in result.items()}
