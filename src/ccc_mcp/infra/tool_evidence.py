"""Keep identifiers and outcomes from CLI envelopes only, never prompts, arguments or tool output."""
import hashlib
import json
import re

_PREVIEWS = object()


def inventory(package):
    skills = package.get("content", {}).get("available_skills", [])
    locations = package.get("content", {}).get("code_locations") or {}
    roots = {hashlib.sha256(s["path"].replace("\\", "/").encode()).hexdigest(): s["id"]
             for s in skills if s.get("path") and s.get("content")}
    indexes = [s["id"] for s in skills if s.get("index_only") and s.get("content")]
    excerpts = [s["id"] for s in skills if s.get("excerpt") and s.get("content") and not s.get("index_only")]
    return {**({"guide_roots": roots} if roots else {}),
            **({"guide_indexes": indexes} if indexes else {}),
            **({"excerpts": excerpts} if excerpts else {}),
            "checked_content": True, "servers": sorted(package.get("mcp_servers") or {}),
            "index_matches": len(locations.get("verified_in_project", [])),
            "index_stale": locations.get("recheck_from_source", []),
            "included": [s["id"] for s in skills if s.get("content") and not s.get("index_only")],
            "omitted": [s["id"] for s in skills if not s.get("content")],
            "calls": [], "excluded": []}


def _present(value):
    if isinstance(value, str):
        return value.strip() not in ("", "{}", "[]", "null")
    if isinstance(value, list):
        return any(_present(part) for part in value)
    if isinstance(value, dict):
        if value.get("type") == "text":
            return _present(value.get("text"))
        return any(_present(part) for key, part in value.items() if key not in ("type", "_meta"))
    return value is not None


def _outcome(result):
    if result is None:
        return "unknown"
    if isinstance(result, dict):
        if result.get("isError") or result.get("is_error"):
            return "failed"
        return "ok" if any(_present(result.get(key)) for key in (
            "content", "structured_content", "structuredContent")) else "empty"
    return "ok" if _present(result) else "empty"


def observe(evidence, event, pending):
    if not evidence:
        return

    def preview(value):
        # Retain only an invocation-local fingerprint. Never persist image data or paths.
        key = hashlib.sha256(json.dumps(value, sort_keys=True).encode()).digest()
        seen = pending.setdefault(_PREVIEWS, set())
        if key not in seen:
            seen.add(key)
            evidence["visual_views"] = evidence.get("visual_views", 0) + 1

    def images(parts):
        for block in parts if isinstance(parts, list) else []:
            if isinstance(block, dict) and block.get("type") in ("image", "input_image", "image_url") and (
                block.get("data") or block.get("source") or block.get("image_url")
            ):
                preview(block.get("data") or block.get("source") or block.get("image_url"))

    def edit():
        server = evidence.get("required", {}).get("mcp")
        if server and not any(c["server"] == server and c["state"] == "ok" for c in evidence["calls"]):
            evidence["edit_before_call"] = True

    def add(server, tool, state):
        if (server not in evidence["servers"] or not isinstance(tool, str)
                or not re.fullmatch(r"[\w.:-]{1,128}", tool)):
            return
        if (state == "ok" and server in ("codebase-memory", "codebase-memory-mcp")
                and tool.replace("-", "_") in (
                    "list_projects", "index_status", "list_tools", "get_index_status", "index_repository")):
            state = "inventory"
        for entry in evidence["calls"]:
            if (entry["server"], entry["tool"], entry["state"]) == (server, tool, state):
                entry["count"] += 1
                return
        if len(evidence["calls"]) < 128:
            evidence["calls"].append({"server": server, "tool": tool, "state": state, "count": 1})

    kind = event.get("type")
    if kind == "tool_use" and isinstance(event.get("tool_id"), str):
        tool = str(event.get("tool_name", ""))
        if tool in ("write_file", "replace"):
            edit()
        params = event.get("parameters")
        if tool == "run_shell_command" and isinstance(params, dict):
            pending[event["tool_id"]] = (None, _skill_script(evidence, params.get("command")))
        for server in evidence["servers"]:
            prefix = f"mcp_{server}_"
            if tool.startswith(prefix):
                pending[event["tool_id"]] = (server, tool[len(prefix):])
    if kind == "tool_result":
        match = pending.pop(str(event.get("tool_id")), None)
        if match:
            ok = event.get("status") == "success" and not event.get("error")
            if match[0]:
                add(*match, "ok" if ok else "failed")
            elif ok:
                _record_script(evidence, match[1])
    item = event.get("item")
    if kind in ("item.started", "item.completed") and isinstance(item, dict) and item.get("type") == "file_change":
        edit()
    if kind == "item.completed" and isinstance(item, dict) and item.get("type") == "mcp_tool_call":
        result = item.get("result")
        state = ("failed" if item.get("error") or item.get("status") == "failed" else
                 _outcome(result) if item.get("status") == "completed" else "unknown")
        add(item.get("server"), item.get("tool"), state)
        if state == "ok" and item.get("server") in evidence["servers"] and isinstance(result, dict):
            images(result.get("content"))
    if (kind == "item.completed" and isinstance(item, dict) and item.get("type") == "image_view"
            and item.get("path") and not item.get("error") and item.get("status", "completed") == "completed"):
        preview(("path", item["path"]))
    if (kind == "item.completed" and isinstance(item, dict) and item.get("type") == "command_execution"
            and item.get("exit_code") == 0 and item.get("status") == "completed"):
        _record_script(evidence, _skill_script(evidence, item.get("command")))
    message = event.get("message")
    if kind not in ("assistant", "user") or not isinstance(message, dict):
        return
    content = message.get("content")
    for part in content if isinstance(content, list) else []:
        if not isinstance(part, dict):
            continue
        if kind == "assistant" and part.get("type") == "tool_use" and isinstance(part.get("id"), str):
            name = str(part.get("name"))
            if name in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
                edit()
            if name == "Bash" and isinstance(part.get("input"), dict):
                script = _skill_script(evidence, part["input"].get("command"))
                if script:
                    pending[part["id"]] = (None, script)
            if name == "Read":
                pending[part["id"]] = (None, name)
            for server in sorted(evidence["servers"], key=len, reverse=True):
                prefix = f"mcp__{server}__"
                if name.startswith(prefix):
                    pending[part["id"]] = (server, name[len(prefix):])
                    break
        if kind == "user" and part.get("type") == "tool_result":
            match = pending.pop(str(part.get("tool_use_id")), None)
            if match:
                state = "failed" if part.get("is_error") else _outcome(part.get("content"))
                if match[0]:
                    add(*match, state)
                if not match[0] and match[1] != "Read" and not part.get("is_error"):
                    _record_script(evidence, match[1])
                if state == "ok":
                    images(part.get("content"))


def confirmed(evidence, server):
    return not evidence.get("edit_before_call") and any(
        c["server"] == server and c["state"] == "ok" for c in evidence["calls"])


def _skill_script(evidence, command):
    """Recognize a successful direct interpreter invocation, never mentions or shell output."""
    import shlex

    if not evidence.get("guide_roots") or not isinstance(command, str):
        return None
    # A shell pipeline can return zero even if its first command failed. Retain only
    # publicly known tool names as a separate observation, never the command text.
    for guide, names in (("ui-ux-pro-max", ("search.py",)),
                         ("ppt-master", ("attribution_guard.py", "svg_to_pptx.py"))):
        if guide in evidence["included"] or guide in evidence.get("guide_indexes", ()):
            for name in names:
                if f"scripts/{name}" in command.replace("\\", "/"):
                    key = f"{guide}/{name}"
                    if key not in evidence.get("skill_scripts", []) and key not in evidence.get("script_mentions", []):
                        evidence.setdefault("script_mentions", []).append(key)
    try:
        args = shlex.split(command)
        if len(args) == 3 and args[1] in ("-lc", "-c") and args[0].split("/")[-1] in ("sh", "bash", "zsh"):
            command = re.sub(r'^export PYTHONDONTWRITEBYTECODE=1(?: TMPDIR="\$PWD")?;\s*', '', args[2])
            args = shlex.split(command)
        while len(args) >= 2 and args[1] in ("-B", "-I"):
            args.pop(1)
    except ValueError:
        return None
    if (len(args) < 2 or not re.fullmatch(r"(python[\d.]*|node)(\.exe)?", args[0].split("/")[-1])
            or re.search(r"[;&|\n]", command)):
        return None
    path = args[1].replace("\\", "/")
    if "/scripts/" not in path:
        return None
    directory, script = path.rsplit("/scripts/", 1)
    if not re.fullmatch(r"[\w-]+\.(py|js|mjs)", script):
        return None
    name = evidence["guide_roots"].get(hashlib.sha256(directory.encode()).hexdigest())
    return f"{name}/{script}" if name else None


def _record_script(evidence, script):
    if script:
        if script in evidence.get("script_mentions", []):
            evidence["script_mentions"].remove(script)
            if not evidence["script_mentions"]:
                del evidence["script_mentions"]
        seen = evidence.setdefault("skill_scripts", [])
        if script not in seen and len(seen) < 32:
            seen.append(script)
