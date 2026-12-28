"""Local Skill install/list/remove and selective delivery of installed guidance.

The ccc-mcp store is global. Automatic visual selection may also read a matching
guide installed for the target CLI. It does not share or execute those files.
"""

import json
import os
import re
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from ..infra.errors import BridgeError
from ..infra.net import tls_context
from ..infra.security import safe_path

FRONTMATTER = re.compile(r"\A---\s*\n(.*?\n)---\s*\n?", re.DOTALL)
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")


def identifier(value: str) -> str:
    if not IDENTIFIER.fullmatch(value):
        raise BridgeError("Identifier must contain only letters, digits, underscore or hyphen")
    return value


def _parse_skill_md(text: str) -> tuple[dict, str]:
    match = FRONTMATTER.match(text)
    if not match:
        return {}, text.strip()
    meta, folded = {}, None
    for line in match.group(1).splitlines():
        if folded and (not line.strip() or line[:1] in " \t"):
            # the lines of a `key: >` or `key: |` block, joined into one line
            meta[folded] = f"{meta[folded]} {line.strip()}".strip()
        elif ":" in line:
            key, _, value = line.partition(":")
            key, value = key.strip(), value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
            folded = key if value[:1] in (">", "|") and len(value) <= 2 else None
            meta[key] = "" if folded else value
        else:
            folded = None
    return meta, text[match.end():].strip()


def localized_descriptions(meta):
    """Optional short, offline descriptions from SKILL.md frontmatter."""
    result = {}
    for key, value in meta.items():
        locale = {"description-zh-tw": "zh-TW", "description-en": "en"}.get(key.lower().replace("_", "-"))
        if locale and value.strip():
            result[locale] = value.strip()[:300]
    return result


def _skills_dir(home: Path) -> Path:
    return Path(home) / "skills"


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", text).strip("-") or "skill"


def _write_skill(home: Path, name: str, skill_md_text: str, extra_files: dict[str, bytes]) -> dict:
    meta, body = _parse_skill_md(skill_md_text)
    skill_id = identifier(_slug(meta.get("name", name)))
    skill_dir = _skills_dir(home) / skill_id
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(skill_md_text, encoding="utf-8")
    for relative, content in extra_files.items():
        target = safe_path(skill_dir, relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return {
        "id": skill_id,
        "name": skill_id,
        "description": meta.get("description", ""),
        "path": str(skill_dir),
    }


def _install_from_path(home: Path, source: Path) -> dict:
    skill_md = source / "SKILL.md"
    if not skill_md.is_file():
        raise BridgeError(f"{source} does not contain a SKILL.md")
    extra_files = {}
    for path in source.rglob("*"):
        if path.is_file() and path != skill_md:
            extra_files[path.relative_to(source).as_posix()] = path.read_bytes()
    return _write_skill(home, source.name, skill_md.read_text(encoding="utf-8"), extra_files)


def _download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=120, context=tls_context()) as response:
        return response.read()


def _install_from_url(home: Path, url: str) -> dict:
    name = url.split("?")[0].rsplit("/", 1)[-1]
    if url.lower().endswith(".md"):
        content = _download(url).decode("utf-8")
        return _write_skill(home, Path(name).stem, content, {})
    if url.lower().endswith(".zip"):
        archive = _download(url)
        with tempfile.TemporaryDirectory() as tmp:
            archive_path = Path(tmp) / "skill.zip"
            archive_path.write_bytes(archive)
            extracted = Path(tmp) / "extracted"
            extracted.mkdir()
            with zipfile.ZipFile(archive_path) as zf:
                for entry in zf.infolist():
                    if entry.is_dir():
                        continue
                    target = safe_path(extracted, entry.filename)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(zf.read(entry))
            skill_md = next(extracted.rglob("SKILL.md"), None)
            if skill_md is None:
                raise BridgeError("Downloaded archive does not contain a SKILL.md")
            return _install_from_path(home, skill_md.parent)
    raise BridgeError("Skill URL must end in .md (single file) or .zip (archive)")


def install_skill(home: Path, source: str) -> dict:
    if source.startswith(("http://", "https://")):
        return _install_from_url(home, source)
    path = Path(source).expanduser()
    if is_prompt_file(path):
        return _write_skill(home, prompt_name(path), *skill_source(path))
    if not path.is_dir():
        raise BridgeError(f"{source} is not a directory")
    return _install_from_path(home, path)


def list_skills(home: Path, *, localized=False) -> list[dict]:
    return [{k: v for k, v in skill.items() if k != "content"}
            for skill in available_skills(home, localized=localized)]


def readable_skill_count(home: Path) -> int:
    """Preflight needs only file access, not a parse of every installed playbook."""
    root = _skills_dir(home)
    if not root.is_dir():
        return 0
    return sum(path.is_file() and not path.is_symlink() and os.access(path, os.R_OK)
               for path in (folder / "SKILL.md" for folder in root.iterdir()))


def remove_skill(home: Path, skill_id: str) -> dict:
    skill_dir = _skills_dir(home) / identifier(skill_id)
    if not skill_dir.is_dir():
        raise BridgeError(f"Skill not installed: {skill_id}")
    shutil.rmtree(skill_dir)
    return {"id": skill_id, "removed": True}


def _read_guide(folder, *, native=False, localized=False):
    """Read a single installed guide. A broken optional install must not break a handoff."""
    path = folder / "SKILL.md"
    try:
        if not path.is_file() or path.is_symlink():
            return None
        source = path.read_text(encoding="utf-8")
        meta, body = _parse_skill_md(source)
    except (OSError, UnicodeError):
        return None
    if not body:
        return None
    guide = {"id": folder.name, "name": meta.get("name", folder.name),
             "description": meta.get("description", ""), "path": str(folder), "content": body}
    if localized:
        guide["descriptions"] = localized_descriptions(meta)
    if native:
        # Count stripped frontmatter and blank lines from the same file snapshot.
        guide["body_line"] = source.count("\n", 0, source.rindex(body)) + 1
    return guide


def available_skills(home: Path, *, exclude=(), localized=False) -> list[dict]:
    """Full ccc-mcp inventory for explicit callers. Exclude before reading any bodies."""
    root = _skills_dir(home)
    if not root.is_dir():
        return []
    return [guide for folder in sorted(root.iterdir()) if folder.name not in exclude
            and folder.is_dir() and (guide := _read_guide(folder, localized=localized))]


def selected_guides(home, groups, required=None, *, provider=None):
    """One readable guide per target, with explicit local requirements taking priority.

    Probe known paths only. Repository skills, plugin caches and arbitrary downloaded
    folders are never searched or copied. Discovery does not grant tools or permissions.
    """
    local = _skills_dir(home)
    if required:
        guide = _read_guide(local / identifier(required))
        return [guide] if guide else []
    roots = [local]
    tool = TOOL_FOLDERS.get("claude-code" if provider == "claude" else provider)
    if tool:
        roots.extend(root for label, root in _provider_skill_roots() if label == tool[0])
        if provider == "copilot":
            roots.append(Path.home() / ".agents" / "skills")
    chosen = {}
    for names in groups:
        for root in roots:
            for name in names:
                if name in chosen:
                    break
                folder = root / name
                if guide := _read_guide(folder, native=root != local and provider in ("codex", "claude", "gemini")):
                    chosen[name] = guide
                    break
            else:
                continue
            break
    return list(chosen.values())


_PROGRAMS = {".py", ".sh", ".bash", ".zsh", ".js", ".mjs", ".cjs", ".ts", ".rb", ".ps1", ".bat", ".cmd", ".exe",
             ".go", ".php", ".pl", ".r", ".java", ".rs", ".swift", ".lua"}
# A guide with no program of its own can still tell its reader to run one.
_COMMANDS = re.compile(
    r"^```(?:bash|sh|shell|zsh|console|powershell|cmd)\b|^allowed-tools:.*\bBash\b"
    r"|\b(?:python3?|node|bash|sh)\s+\S+\.(?:py|js|cjs|mjs|sh)\b|\b(?:npx|pip3? install|npm (?:run|install))\s+[\w@-]",
    re.MULTILINE)


def text_only(folder) -> bool:
    """Whether a skill is only writing: nothing in it has to be run, so a chat that cannot run programs can
    still follow it."""
    if is_prompt_file(Path(folder)):
        return True
    for path in Path(folder).rglob("*"):
        if path.suffix.lower() in _PROGRAMS or path.name in ("requirements.txt", "package.json"):
            return False
        if not path.suffix and path.is_file():
            try:
                with path.open("rb") as handle:
                    if handle.read(2) == b"#!":
                        return False
            except OSError:
                return False
    return True


def asks_for_commands(folder) -> bool:
    """Whether the guide itself says to run commands. Judged from its words, so it can miss a plain sentence."""
    try:
        return bool(_COMMANDS.search(skill_text(Path(folder))))
    except (OSError, UnicodeError):
        return False


def share_skill(home: Path, source: str, shared: bool) -> dict:
    """Put a text-only skill in ccc-mcp's own store, which ChatGPT and every AI role read, or take that copy out.
    Taking it out removes only a copy that still equals the skill it came from."""
    folder = Path(source)
    text = skill_text(folder)
    meta, _ = _parse_skill_md(text)
    skill_id = identifier(_slug(meta.get("name", folder.name)))
    kept = _skills_dir(home) / skill_id / "SKILL.md"
    if shared:
        if not text_only(folder):
            raise BridgeError("This skill has programs to run, so ChatGPT cannot use it by reading it")
        if kept.is_file() and kept.read_bytes() != text.encode("utf-8"):
            raise BridgeError("A different skill of this name is already shared. Remove it under Skills first")
        return {**install_skill(home, str(folder)), "shared": True}
    if kept.is_file():
        if kept.read_bytes() != text.encode("utf-8"):
            raise BridgeError("The shared copy differs from this skill. Remove it under Skills instead")
        remove_skill(home, skill_id)
    return {"id": skill_id, "shared": False}


# Where each AI tool reads its own skills, as `<folder>/<id>/SKILL.md`. A skill found under one can be copied to
# the others unchanged: all of them use the same Agent Skills layout. Codex reads ~/.agents/skills; so does Copilot.
TOOL_FOLDERS = {
    "gemini": ("Gemini CLI", Path(".gemini") / "skills"),
    "claude-code": ("Claude Code", Path(".claude") / "skills"),
    "codex": ("Codex", Path(".agents") / "skills"),
    "copilot": ("GitHub Copilot", Path(".copilot") / "skills"),
}
PROMPT_SUFFIX = ".prompt.md"
_INPUT = re.compile(r"\$\{input:([A-Za-z0-9_-]+)(?::[^}]*)?\}")
_EDITOR_VARIABLES = re.compile(r"\$\{(?:selection|selectedText|file|fileBasename|fileDirname|fileBasenameNoExtension"
                               r"|workspaceFolder|workspaceFolderBasename)\}")


def _provider_skill_roots() -> list[tuple[str, Path]]:
    """Global skill directories other tools install into: `~/.claude/skills/<id>/SKILL.md`
    for Claude Code, `~/.codex/skills/<id>/SKILL.md` and `~/.agents/skills/<id>/SKILL.md` for Codex (the
    latter is where `npx skills add -a codex -g` puts them), and `~/.copilot/skills/<id>/SKILL.md` for GitHub
    Copilot. All follow the same Agent Skills convention ccc-mcp's own store uses, so a discovered skill's SKILL.md
    can be installed into ccc-mcp unchanged via `install_skill(home, <its directory>)`."""
    home = Path.home()
    return [
        ("Gemini CLI", home / ".gemini" / "skills"),
        ("Claude Code", home / ".claude" / "skills"),
        ("Codex", home / ".codex" / "skills"),
        ("Codex", home / ".agents" / "skills"),
        ("GitHub Copilot", Path(os.environ.get("COPILOT_HOME") or home / ".copilot") / "skills"),
    ]


def _copilot_prompt_roots() -> list[Path]:
    """VS Code's own folder of the person's Copilot prompt files (`*.prompt.md`), for the normal and Insiders builds."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return [base / product / "User" / "prompts" for product in ("Code", "Code - Insiders")]


def is_prompt_file(path: Path) -> bool:
    return path.name.endswith(PROMPT_SUFFIX) and path.is_file()


def prompt_name(path: Path) -> str:
    return _slug(path.name[: -len(PROMPT_SUFFIX)])


def prompt_to_skill(text: str, name: str) -> str:
    """A Copilot prompt file written as a SKILL.md other tools can read. Copilot's own settings in its header (agent,
    model, tools) mean nothing to them and are left out; what VS Code would fill in is asked of the person."""
    meta, body = _parse_skill_md(text)
    description = " ".join(str(meta.get("description") or f"GitHub Copilot prompt {name}").split())
    notes = []
    asked = list(dict.fromkeys(_INPUT.findall(body)))
    if asked:
        notes.append(f"Before you start, ask the person for: {', '.join(asked)}. "
                     "Where the steps below say ${input:NAME}, use their answer.")
    if _EDITOR_VARIABLES.search(body):
        notes.append("This was written for VS Code, which fills in ${selection}, ${file} and ${workspaceFolder}. "
                     "Here, use the project's files, or ask the person which file or text is meant.")
    note = "".join(f"{line}\n\n" for line in notes)
    return (f"---\nname: {name}\ndescription: {json.dumps(description, ensure_ascii=False)}\n---\n\n"
            f"<!-- Converted by ccc-mcp from the GitHub Copilot prompt file {name}{PROMPT_SUFFIX} -->\n\n{note}{body}\n")


def skill_text(path: Path) -> str:
    """Only the SKILL.md text of a skill folder (or of a converted Copilot prompt file). A page that lists skills
    needs just this; reading every file of every skill, as `skill_source` does, took seconds on big skills."""
    path = Path(path)
    if is_prompt_file(path):
        return prompt_to_skill(path.read_bytes().decode("utf-8"), prompt_name(path))
    return (path / "SKILL.md").read_bytes().decode("utf-8")


def skill_source(path: Path) -> tuple[str, dict[str, bytes]]:
    """The SKILL.md text and other files of a skill folder, or of a Copilot prompt file converted to one."""
    path = Path(path)
    if is_prompt_file(path):
        return prompt_to_skill(path.read_bytes().decode("utf-8"), prompt_name(path)), {}
    skill_md = path / "SKILL.md"
    extra = {item.relative_to(path).as_posix(): item.read_bytes()
             for item in path.rglob("*") if item.is_file() and item != skill_md}
    return skill_md.read_bytes().decode("utf-8"), extra


def tool_copy(tool: str, skill_id: str) -> Path:
    return Path.home() / TOOL_FOLDERS[tool][1] / identifier(skill_id)


def copy_to_tool(source: str, tool: str) -> dict:
    """Put a found skill where another AI tool reads its skills. A different skill of the same name already there is
    left alone."""
    if tool not in TOOL_FOLDERS:
        raise BridgeError("Choose Claude Code, Codex or GitHub Copilot")
    text, extra = skill_source(Path(source))
    meta, _ = _parse_skill_md(text)
    skill_id = identifier(_slug(meta.get("name") or Path(source).name))
    folder = tool_copy(tool, skill_id)
    name = TOOL_FOLDERS[tool][0]
    kept = folder / "SKILL.md"
    if kept.is_file():
        if kept.read_bytes() == text.encode("utf-8"):
            return {"id": skill_id, "tool": tool, "path": str(folder), "copied": False}
        raise BridgeError(f"{name} already has a different skill named {skill_id}. Remove that one first")
    folder.mkdir(parents=True, exist_ok=True)
    kept.write_bytes(text.encode("utf-8"))
    for relative, content in extra.items():
        target = safe_path(folder, relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return {"id": skill_id, "tool": tool, "path": str(folder), "copied": True}


def _in_tools(skill_id: str) -> list[str]:
    """The tools that already have a skill of this name."""
    try:
        return [tool for tool in TOOL_FOLDERS if (tool_copy(tool, skill_id) / "SKILL.md").is_file()]
    except BridgeError:
        return []


def _found_prompts(installed_ids: set) -> list[dict]:
    found = []
    for root in _copilot_prompt_roots():
        if not root.is_dir():
            continue
        for path in sorted(root.glob(f"*{PROMPT_SUFFIX}")):
            if not path.is_file():
                continue
            skill_id = prompt_name(path)
            try:
                text = skill_text(path)
            except (OSError, UnicodeError) as exc:
                found.append({"id": skill_id, "key": skill_id, "name": skill_id, "description": "",
                              "provider": "GitHub Copilot", "format": "copilot-prompt", "path": str(path),
                              "usable": False, "reason": f"Could not read the prompt file: {exc}",
                              "already_installed": False, "in_tools": []})
                continue
            meta, body = _parse_skill_md(text)
            usable = bool(_parse_skill_md(path.read_bytes().decode("utf-8"))[1].strip())
            found.append({
                "id": skill_id, "key": skill_id, "name": skill_id, "description": meta.get("description", ""),
                "provider": "GitHub Copilot", "format": "copilot-prompt", "path": str(path), "usable": usable,
                "text_only": usable, "has_commands": usable and bool(_COMMANDS.search(body)),
                "reason": None if usable else "The prompt file has no text below its header",
                "already_installed": skill_id in installed_ids, "in_tools": _in_tools(skill_id),
            })
    return found


def discover_skills(home: Path, *, localized=False) -> list[dict]:
    """Skills already installed on this machine for Claude Code, Codex or GitHub Copilot, outside ccc-mcp's
    own store (for example by a third-party installer run as `npx <tool> init --global`), and the person's
    Copilot prompt files, which are converted to a SKILL.md when they are copied or shared.

    ccc-mcp cannot see these automatically: a dispatched Claude Code/Codex CLI run is locked
    down (no --setting-sources, slash commands disabled) and never reads either directory, so
    a skill only reaches an agent once an operator installs it into ccc-mcp's own store. This
    lists what is findable so that decision can be made from the UI/CLI instead of by hand.

    Each entry reports `usable` (a readable SKILL.md with real content — the only thing that
    determines whether ccc-mcp *can* install it; which provider it came from doesn't matter,
    since the content is copied as-is), `already_installed` (same id already in ccc-mcp's
    store) and `in_tools` (the AI tools that already have a skill of that name). Entries sharing one resolved
    SKILL.md path (installed for both providers at once, as `--providers=claude,codex` tools do) are reported once.
    """
    installed_ids = {skill["id"] for skill in list_skills(home)}
    found = []
    seen_paths = set()
    for provider, skills_dir in _provider_skill_roots():
        if not skills_dir.is_dir():
            continue
        for entry in sorted(skills_dir.iterdir()):
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            skill_md = entry / "SKILL.md"
            if not skill_md.is_file():
                found.append(
                    {
                        "id": _slug(entry.name), "key": entry.name, "name": entry.name, "description": "",
                        "provider": provider, "format": "skill", "path": str(entry),
                        "usable": False, "reason": "No SKILL.md in this directory",
                        "already_installed": False, "in_tools": [],
                    }
                )
                continue
            resolved = skill_md.resolve()
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            try:
                text = skill_md.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                found.append(
                    {
                        "id": _slug(entry.name), "key": entry.name, "name": entry.name, "description": "",
                        "provider": provider, "format": "skill", "path": str(entry),
                        "usable": False, "reason": f"Could not read SKILL.md: {exc}",
                        "already_installed": False, "in_tools": [],
                    }
                )
                continue
            meta, body = _parse_skill_md(text)
            skill_id = _slug(meta.get("name", entry.name))
            usable = bool(body.strip())
            found.append(
                {
                    "id": skill_id,
                    "key": entry.name,
                    "name": meta.get("name", entry.name),
                    "description": meta.get("description", ""),
                    **({"descriptions": localized_descriptions(meta)} if localized else {}),
                    "provider": provider,
                    "format": "skill",
                    "path": str(entry),
                    "usable": usable,
                    "text_only": usable and text_only(entry),
                    "has_commands": usable and asks_for_commands(entry),
                    "reason": None if usable else "SKILL.md has no content below its frontmatter",
                    "already_installed": skill_id in installed_ids,
                    "in_tools": _in_tools(skill_id),
                }
            )
    return found + _found_prompts(installed_ids)


def visual_guides(home, groups, required=None, *, provider=None):
    """Select at guide level. Section headings cannot identify which methods matter."""
    return selected_guides(home, groups, required, provider=provider)


def has_skill_path(request):
    """Leave an explicitly supplied file to the agent. Never resolve paths from prompt text here."""
    return bool(re.search(r"(?:^|[/\\])skills[/\\][^/\\\r\n]+[/\\]SKILL[.]md(?![\w-]|[.]\w)", request, re.I))


def automatic_guides_allowed(request):
    # A named project file must not be shadowed by another copy from the operator's home.
    return not has_skill_path(request) and not re.search(
        r"(?:不要|不用|禁止|不使用|不套用|無需)\s*(?:任何|自動|使用|載入|套用)*\s*(?:技能|skills?\b)|"
        r"\b(?:no|without|do not use|don't use) (?:any )?skills?\b", request, re.I)


def matching_guides(home, request, *, exclude=(), legacy=False):
    """Match the operator's local guides by name or declared triggers, without reading unrelated bodies."""
    root = _skills_dir(home)
    if not root.is_dir():
        return []
    matches, unscoped = [], []
    for folder in sorted(root.iterdir()):
        if folder.name in exclude:
            continue
        path = folder / "SKILL.md"
        if path.is_symlink() or not path.is_file() or not IDENTIFIER.fullmatch(folder.name):
            continue
        try:
            with path.open(encoding="utf-8") as source:
                header = source.read(4096)
        except (OSError, UnicodeError):
            continue
        meta, _ = _parse_skill_md(header)
        if legacy and not meta.get("triggers"):
            unscoped.append(folder)
        # Deliberately avoid guessing from loosely related words in marketing descriptions.
        for phrase in (folder.name, *meta.get("triggers", "").split(",")):
            phrase = phrase.strip()
            if len(phrase) < 2:
                continue
            pattern = r"(?<![a-z0-9_-])" + re.escape(phrase) + r"(?![a-z0-9_-])"
            if re.search(pattern, request, re.I):
                if guide := _read_guide(folder):
                    matches.append(guide)
                break
    # Existing operator-installed, unscoped workflow instructions still apply when nothing matches.
    return matches or [guide for folder in unscoped if (guide := _read_guide(folder))]


def nested_guides(root, request):
    """Match only local, explicitly named manuals at the registered parent, never arbitrary prompt paths."""
    from ..infra.security import reject_secrets

    for provider in (".agents", ".claude", ".gemini"):
        try:
            folder = safe_path(Path(root), provider + "/skills")
            if not folder.is_dir():
                continue
            for item in folder.iterdir():
                if not re.fullmatch(r"[a-zA-Z0-9_-]+", item.name):
                    continue
                relative = f"{provider}/skills/{item.name}/SKILL.md"
                if relative not in request or item.is_symlink():
                    continue
                path = safe_path(Path(root), relative)
                if not path.is_file() or path.stat().st_size > 64000:
                    continue
                guide = _read_guide(item)
                if guide:
                    reject_secrets(json.dumps(guide, ensure_ascii=False))
                    yield {**guide, "project_reference": True}
        except (BridgeError, OSError, ValueError):
            continue
