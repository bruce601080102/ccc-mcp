"""Read Copilot / VS Code sources in place. Discovery never launches a program.

The browser gets only labels, paths and opaque review IDs. Private launch options
are resolved again in the worker and never put in a task handoff or preference.
"""
import fnmatch
import hashlib
import json
import os
import re
import shlex
import shutil
import sys
from pathlib import Path

from ...infra.security import credential_findings
from ..mcp_servers import NAME, _app_support, copilot_home
from ..skills import _parse_skill_md
from ..vscode_import import jsonc


def digest(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def read(path, limit=1_000_000):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError
    return path.read_text(encoding="utf-8-sig")


def document(path):
    try:
        value = jsonc(read(path))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def expand(value, root):
    def lookup(match):
        key = match[1]
        if key == "workspaceFolder":
            return str(root)
        if key == "userHome":
            return str(Path.home())
        if key == "workspaceFolderBasename":
            return root.name
        if key in ("pathSeparator", "/"):
            return os.sep
        if key.startswith("env:"):
            key = key[4:]
        if not re.fullmatch(r"[a-zA-Z_]\w*", key) or key not in os.environ:
            raise ValueError
        return os.environ[key]

    if not isinstance(value, str) or "\x00" in value:
        raise ValueError
    return re.sub(r"\$\{([^}]+)\}", lookup, value)


def location(value, root):
    return (root / Path(expand(value, root)).expanduser()).absolute()


def environment():
    # Preserve profile and local registry locations for trusted helpers only.
    # Never give the model runtime the operator's entire home or process environment.
    keys = {"PATH", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "SYSTEMROOT", "WINDIR", "TEMP", "TMP",
            "TMPDIR", "LANG", "LC_ALL", "COPILOT_HOME", "VIRTUAL_ENV", "PROGRAMDATA", "HOMEDRIVE", "HOMEPATH",
            "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "CHUB_DIR", "CHUB_HOME", "CHUB_CONFIG",
            "CHUB_CONFIG_DIR", "CHUB_CACHE_DIR", "CHUB_REGISTRY", "PATHEXT", "COMSPEC"}
    result = {k: v for k, v in os.environ.items() if k.upper() in keys}
    for key in ("HOME", "USERPROFILE"):
        result.setdefault(key, str(Path.home()))
    return result


def mapping(values, root, pattern=r"[A-Za-z_]\w*"):
    if not isinstance(values, dict) or not all(re.fullmatch(pattern, k) for k in values):
        raise ValueError
    return {k: expand(v, root) for k, v in values.items()}


def launch(spec, root, *, hook=False):
    cwd = location(spec.get("cwd", "."), root)
    if not cwd.is_dir():
        raise ValueError
    variables = {}
    if spec.get("envFile"):
        for line in read(location(spec["envFile"], root)).splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            k, sep, v = line.removeprefix("export ").partition("=")
            if not sep:
                raise ValueError
            variables[k.strip()] = v.strip().strip('"').strip("'")
    if not isinstance(spec.get("env", {}), dict):
        raise ValueError
    variables.update(spec.get("env", {}))
    env = mapping(variables, root)
    command = spec.get("exec") or spec.get("command")
    args = spec.get("args", [])
    if not isinstance(args, list):
        raise ValueError
    if hook and not spec.get("exec"):
        platform = "windows" if os.name == "nt" else "osx" if sys.platform == "darwin" else "linux"
        command = spec.get(platform) or spec.get("powershell" if os.name == "nt" else "bash") or command
        if not isinstance(command, str) or re.search(r"[&;|<>\n\r`]", command):
            raise ValueError
        # Preserve backslashes in Windows paths, including quoted ones.
        tokens = shlex.split(command, posix=os.name != "nt")
        if not tokens:
            raise ValueError
        command, *args = [s.strip('"') if os.name == "nt" else s for s in tokens]
    command = expand(command, root)
    args = [expand(arg, root) for arg in args]
    if "/" in command or "\\" in command or (cwd / command).suffix in {".py", ".sh", ".ps1"}:
        binary = (cwd / Path(command).expanduser()).absolute()
    else:
        resolved = shutil.which(command) or (shutil.which("python3") if command == "python" else None)
        if not resolved:
            raise ValueError
        binary = Path(resolved).absolute()
    if not binary.is_file() or binary.is_symlink() and binary.is_relative_to(root):
        raise ValueError
    # Hash local script arguments too. An unchanged JSON command is not approval
    # to run a replacement program checked out into the same directory.
    files = []
    for arg in args:
        if not arg or arg.startswith("-") or len(arg) > 1024:
            continue
        p = cwd / arg
        if p.suffix.lower() in {".py", ".ps1", ".sh", ".bash", ".js", ".mjs", ".cjs", ".cmd", ".bat", ".rb", ".ts"}:
            if p.is_symlink() or not p.is_file() or p.stat().st_size > 8_000_000:
                raise ValueError
            files.append((str(p.resolve()), hashlib.sha256(p.read_bytes()).hexdigest()))
    if binary.suffix.lower() in (".py", ".ps1", ".sh"):
        exe = shutil.which({".py": "python", ".ps1": "pwsh", ".sh": "bash"}[binary.suffix.lower()])
        if not exe and binary.suffix.lower() == ".ps1":
            exe = shutil.which("powershell")
        if not exe:
            raise ValueError
        files.append((str(binary), digest(read(binary, 2_000_000))))
        args = (["-NoProfile", "-File"] if binary.suffix.lower() == ".ps1" else []) + [str(binary)] + args
        binary = Path(exe)
    stat = binary.stat()
    key = (str(binary.resolve()), stat.st_size, stat.st_mtime_ns, files)
    return dict(command=str(binary), args=args, cwd=str(cwd), env=env), key


def item(kind, path, title, data, *fingerprint):
    return dict(id=digest(kind, str(path), title, data, *fingerprint), name=title, filename=title,
                kind=kind, source=str(path), manual=False, _data=data)


def locations(root, setting, defaults):
    folders = dict.fromkeys(defaults, True)
    for config in (_app_support("Code") / "User/settings.json", root / ".vscode/settings.json"):
        extra = document(config).get(setting, {})
        if not isinstance(extra, dict):
            continue
        for folder, enabled in extra.items():
            try:
                path = location(folder, root).resolve()
                if config.is_relative_to(root) and not path.is_relative_to(root):
                    continue
                folders[path] = enabled is True
            except (ValueError, OSError, RuntimeError):
                continue
    return [p for p, on in folders.items() if on and p.is_dir() and not p.is_symlink()
            and (not p.is_relative_to(root) or p.resolve().is_relative_to(root))]


_EVENTS = {"preToolUse", "postToolUse", "postToolUseFailure", "userPromptSubmitted", "agentStop",
           "subagentStop", "sessionEnd", "errorOccurred", "PreToolUse", "PostToolUse", "PostToolUseFailure",
           "UserPromptSubmit", "Stop", "SubagentStop", "SessionEnd", "SubagentStart", "PreCompact"}


def event_hooks(path, block, root, skipped):
    # Only pass reviewed entries to Copilot. Passing the original directory would
    # run every neighbour, and re-run SessionStart on every model invocation.
    for event, entries in block.items():
        if event in ("sessionStart", "SessionStart"):
            continue
        if event not in _EVENTS or not isinstance(entries, list):
            skipped.append(str(path))
            continue
        for index, spec in enumerate(entries):
            try:
                if not isinstance(spec, dict) or spec.get("type") != "command":
                    raise ValueError
                cmd, key = launch(spec, root, hook=True)
                yield item("event", path, event, {"event": event, "spec": spec}, key, index, cmd)
            except (ValueError, TypeError, OSError, RuntimeError):
                skipped.append(str(path))


def discover(root, legacy):
    home = copilot_home()
    skipped = []
    result = []
    gh = root / ".github"
    inline = [home / "settings.json", gh / "copilot/settings.json", gh / "copilot/settings.local.json"]
    hooks = locations(root, "chat.hookFilesLocations", [home / "hooks", gh / "hooks"])
    paths = [*sorted((home / "hooks").glob("*.json"))] if home / "hooks" in hooks else []
    paths += inline[:1]
    for folder in hooks:
        if folder != home / "hooks":
            paths.extend(sorted(folder.glob("*.json")))
    paths += inline[1:]
    by_command = {(h["name"], h["_entry"]): h for h in legacy}
    for path in dict.fromkeys(paths):
        doc = document(path)
        if path.is_relative_to(root) and not path.resolve().is_relative_to(root):
            skipped.append(str(path))
            continue
        if doc.get("version", 1) != 1 and path.parent in hooks:
            skipped.append(str(path))
            continue
        if doc.get("disableAllHooks") is True:
            result.clear()
            break
        block = doc.get("hooks", {})
        if not isinstance(block, dict):
            continue
        result.extend(event_hooks(path, block, root, skipped))
        entries = block.get("sessionStart", block.get("SessionStart", []))
        if not isinstance(entries, list):
            continue
        for idx, spec in enumerate(entries):
            try:
                if not isinstance(spec, dict) or spec.get("type") != "command":
                    raise ValueError
                if path.parent == home / "hooks" and not (set(spec) - {"type", "command", "timeoutSec"}):
                    old = by_command.get((path.stem, digest(spec)))
                    if old:
                        result.append(dict(old, kind="hook", source=str(path)))
                        continue
                cmd, key = launch(spec, root, hook=True)
                script = key[-1][0][0] if key[-1] else cmd["command"]
                timeout = max(1, min(30, int(spec.get("timeoutSec", spec.get("timeout", 10)))))
                result.append(item("hook", path, Path(script).name, cmd, key, idx, spec)
                              | dict(script=script, python=cmd["command"], timeout=timeout))
            except (OSError, TypeError, ValueError, RuntimeError):
                skipped.append(str(path))
    configs = [(_app_support("Code") / "User/mcp.json", "servers"),
               (home / "mcp-config.json", "mcpServers"),
               (root / ".vscode/mcp.json", "servers"), (root / ".mcp.json", "mcpServers")]
    servers = {}
    for path, field in configs:
        if path.is_relative_to(root) and not path.resolve().is_relative_to(root):
            skipped.append(str(path))
            continue
        table = document(path).get(field)
        if not isinstance(table, dict):
            continue
        for name, spec in table.items():
            servers.pop(name, None)
            if not NAME.fullmatch(name) or name.lower() in {"ccc-mcp", "memowagon"}:
                continue
            if not isinstance(spec, dict) or spec.get("disabled") or spec.get("enabled") is False:
                continue
            try:
                if "url" in spec:
                    url = expand(spec["url"], root)
                    if not url.startswith(("https://", "http://")) or spec.get("type", "http") not in ("http", "sse"):
                        raise ValueError
                    cmd = dict(url=url, type=spec.get("type", "http"),
                               headers=mapping(spec.get("headers", {}), root, r"[\w-]+"))
                    key = ()
                else:
                    cmd, key = launch(spec, root)
                tools = spec.get("tools", ["*"])
                if not isinstance(tools, list) or not all(isinstance(t, str) for t in tools):
                    raise ValueError
                cmd["tools"] = tools
                servers[name] = item("mcp", path, name, cmd, key, spec)
            except (OSError, TypeError, ValueError, RuntimeError):
                skipped.append(str(path))
    result.extend(servers.values())
    for folder in skill_roots(root):
        add_folder(result, folder, "skill", "*/SKILL.md")
    for folder in locations(root, "chat.instructionsFilesLocations",
                            [home / "instructions", gh / "instructions"]):
        add_folder(result, folder, "instructions", "*.instructions.md")
    for path in [home / "copilot-instructions.md", gh / "copilot-instructions.md", root / "AGENTS.md"]:
        try:
            if path.is_relative_to(root) and not path.resolve().is_relative_to(root):
                skipped.append(str(path))
                continue
            if path.is_file() and not path.is_symlink():
                text = read(path)
                if credential_findings(text):
                    raise ValueError
                result.append(item("instructions", path, path.name, {"text": text}))
        except (ValueError, OSError):
            skipped.append(str(path))
    return list({h["id"]: h for h in result}.values()), sorted(set(skipped))


def skill_roots(root):
    home = copilot_home()
    return locations(root, "chat.agentSkillsLocations", [
        root / ".github/skills", root / ".agents/skills", root / ".claude/skills",
        home / "skills", Path.home() / ".agents/skills", Path.home() / ".claude/skills",
    ])


def add_folder(result, folder, kind, pattern):
    stamps, rules = [], []
    for f in sorted(folder.rglob(pattern) if kind == "instructions" else folder.glob(pattern)):
        if f.is_file() and not f.is_symlink() and not f.parent.is_symlink() and f.resolve().is_relative_to(folder.resolve()):
            try:
                content = read(f)
                if credential_findings(content):
                    return
                stamps.append((f.relative_to(folder).as_posix(), digest(content)))
                if kind == "instructions":
                    meta, body = _parse_skill_md(content)
                    patterns = meta.get("applyTo", "")
                    if body and patterns:
                        rules.append((patterns, body))
            except (ValueError, OSError):
                return
    if stamps:
        data = {"directory": str(folder)} if kind == "skill" else {"rules": rules}
        if kind == "skill" or rules:
            result.append(item(kind, folder, folder.name, data, stamps) | {"count": len(stamps) if kind == "skill" else len(rules)})


def instruction_patterns(value):
    """VS Code applyTo accepts comma-separated globs, including extension groups."""
    for item in re.split(r",(?=[^}]*?(?:\{|$))", value):
        group = re.search(r"\{([^{}]+)\}", item)
        if group:
            for option in group[1].split(","):
                yield (item[:group.start()] + option + item[group.end():]).strip()
        else:
            yield item.strip()


def _matches(path, pattern):
    # Path.match treats ** as just one directory before Python 3.13.
    # Keep the same zero-or-more semantics on every supported platform.
    parts = path.parts
    positions = {0}
    for component in pattern.removeprefix("./").split("/"):
        if not positions:
            return False
        if component == "**":
            positions = set(range(min(positions), len(parts) + 1))
        else:
            positions = {i + 1 for i in positions if i < len(parts) and fnmatch.fnmatch(parts[i], component)}
    return len(parts) in positions


def instructions_for(runtime, path=None):
    """Deliver scoped rules only on a matching file, once per SDK session."""
    selected = []
    for pattern, text in runtime.instruction_rules:
        if text in runtime.sent_rules:
            continue
        if pattern in ("*", "**", "**/*") or (path and _matches(path, pattern)):
            selected.append(text)
            runtime.sent_rules.add(text)
    if not selected:
        return ""
    return "Project instructions (within the current task and permissions):\n" + "\n".join(selected)
