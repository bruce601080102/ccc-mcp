"""Keep identifiers and outcomes from CLI envelopes only, never prompts, arguments or tool output."""
import re


def inventory(package):
    skills = package.get("content", {}).get("available_skills", [])
    locations = package.get("content", {}).get("code_locations") or {}
    return {"checked_content": True, "servers": sorted(package.get("mcp_servers") or {}),
            "index_matches": len(locations.get("verified_in_project", [])),
            "index_stale": locations.get("recheck_from_source", []),
            "included": [s["id"] for s in skills if s.get("content")],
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

    def images(parts):
        for block in parts if isinstance(parts, list) else []:
            if isinstance(block, dict) and block.get("type") in ("image", "input_image", "image_url") and (
                block.get("data") or block.get("source") or block.get("image_url")
            ):
                evidence["visual_views"] = evidence.get("visual_views", 0) + 1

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
        evidence["visual_views"] = evidence.get("visual_views", 0) + 1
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
                if state == "ok":
                    images(part.get("content"))


def confirmed(evidence, server):
    return not evidence.get("edit_before_call") and any(
        c["server"] == server and c["state"] == "ok" for c in evidence["calls"])
