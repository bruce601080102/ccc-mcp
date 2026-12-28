import os
from pathlib import Path

# The most characters one thing a person or a planner writes may hold: a requirement, the scope of a
# stage, a reply, a note, a message. One number, so nothing that was accepted is cut further down.
LONG_TEXT = 100_000


def bridge_home(home: str | Path | None = None) -> Path:
    default = Path.home() / ".memowagon"
    if not default.exists() and (Path.home() / ".ccc-mcp").is_dir():
        default = Path.home() / ".ccc-mcp"
    legacy = Path.home() / ".agentbridge"
    if not default.exists() and legacy.exists():
        default = legacy
    path = Path(home or setting_env("HOME") or default)
    path = path.expanduser().resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def setting_env(name, default=None):
    """New names take precedence; existing operator environments remain usable."""
    for prefix in ("MEMOWAGON_", "CCC_MCP_", "AGENTBRIDGE_"):
        if prefix + name in os.environ:
            return os.environ[prefix + name]
    return default


def cli_language(default="zh-TW"):
    """The CLI's own displayed language (help text, usage errors) via CCC_MCP_LANG —
    independent from a project's `language` setting, which controls what Codex/Claude/
    ChatGPT receive in their reports, not what the operator's terminal shows. Mirrors
    the same three values a project's `language` setting accepts (zh-TW/ch/en)."""
    value = setting_env("LANG", default)
    return value if value in {"zh-TW", "ch", "en"} else default


def metadata_name(root):
    """Keep historical report paths intact; new projects use the new brand."""
    root = Path(root)
    if not (root / ".ccc-mcp").exists() and (root / ".agentbridge").exists():
        return ".agentbridge"
    return ".ccc-mcp"
