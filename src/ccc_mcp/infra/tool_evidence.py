"""Keep identifiers and outcomes from CLI envelopes only, never prompts, arguments or tool output."""
import re


def inventory(package):
    skills = package.get("content", {}).get("available_skills", [])
    locations = package.get("content", {}).get("code_locations") or {}
    return {"servers": sorted(package.get("mcp_servers") or {}),
            "index_matches": len(locations.get("verified_in_project", [])),
            "index_stale": locations.get("recheck_from_source", []),
            "included": [s["id"] for s in skills if s.get("content")],
            "omitted": [s["id"] for s in skills if not s.get("content")],
            "calls": [], "excluded": []}


def observe(evidence, event, pending):
    if not evidence:
        return

    def edit():
        server = evidence.get("required", {}).get("mcp")
        if server and not any(c["server"] == server and c["state"] == "ok" for c in evidence["calls"]):
            evidence["edit_before_call"] = True

    def add(server, tool, state):
        if (server not in evidence["servers"] or not isinstance(tool, str)
                or not re.fullmatch(r"[\w.:-]{1,128}", tool)):
            return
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
        failed = item.get("error") or item.get("status") == "failed" or (
            isinstance(result, dict) and (result.get("isError") or result.get("is_error")))
        empty = isinstance(result, dict) and result.get("content") == [] and not (
            result.get("structured_content") or result.get("structuredContent"))
        add(item.get("server"), item.get("tool"), "failed" if failed else "empty" if empty else
            "ok" if item.get("status") == "completed" else "unknown")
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
            for server in sorted(evidence["servers"], key=len, reverse=True):
                prefix = f"mcp__{server}__"
                if name.startswith(prefix):
                    pending[part["id"]] = (server, name[len(prefix):])
                    break
        if kind == "user" and part.get("type") == "tool_result":
            match = pending.pop(str(part.get("tool_use_id")), None)
            if match:
                empty = part.get("content") in ([], "")
                add(*match, "failed" if part.get("is_error") else "empty" if empty else "ok")


def confirmed(evidence, server):
    return not evidence.get("edit_before_call") and any(
        c["server"] == server and c["state"] == "ok" for c in evidence["calls"])
