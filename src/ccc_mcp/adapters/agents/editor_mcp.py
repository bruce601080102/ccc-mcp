"""Probe explicitly trusted editor servers using the same launch options as Copilot."""
import asyncio
import json
import os
from contextlib import AsyncExitStack

from ...infra.errors import BridgeError
from ..runtime_profiles import check_host
from .editor_sources import environment, instruction_patterns

READ_TOOLS = {"chub_list", "chub_search", "chub_get"}
_FAILED = "Could not connect to an MCP server. Check its command, address and permissions, then scan again."


def options(spec, network):
    if "url" in spec:
        check_host(network, spec["url"])
        return dict(spec)
    return dict(type="stdio", command=spec["command"], args=spec["args"],
                working_directory=spec["cwd"], env=environment() | spec["env"], tools=spec["tools"])


def total(response):
    if getattr(response, "isError", False) or getattr(response, "is_error", False):
        return None
    candidates = [getattr(response, k, None) for k in ("structuredContent", "structured_content")]
    for part in response.content:
        try:
            candidates.append(json.loads(getattr(part, "text", "")))
        except (ValueError, TypeError):
            pass
    for value in candidates:
        if isinstance(value, dict) and type(value.get("total")) is int:
            return value["total"]
    return None


async def _test(config, query):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async with asyncio.timeout(30), AsyncExitStack() as stack:
        if config["type"] == "stdio":
            params = StdioServerParameters(command=config["command"], args=config["args"],
                                           cwd=config["working_directory"], env=config["env"])
            stream = stdio_client(params, stack.enter_context(open(os.devnull, "w")))
        elif config["type"] == "sse":
            from mcp.client.sse import sse_client

            stream = sse_client(config["url"], headers=config["headers"])
        else:
            import httpx2
            from mcp.client.streamable_http import streamable_http_client

            http = await stack.enter_async_context(httpx2.AsyncClient(headers=config["headers"], trust_env=False))
            stream = streamable_http_client(config["url"], http_client=http)
        reader, writer, *_ = await stack.enter_async_context(stream)
        session = await stack.enter_async_context(ClientSession(reader, writer))
        await session.initialize()
        permitted = config["tools"]
        from mcp_types import PaginatedRequestParams

        page = await session.list_tools()
        available = list(page.tools)
        seen = set()
        while page.next_cursor:
            if page.next_cursor in seen or len(seen) >= 100:
                raise BridgeError(_FAILED)
            seen.add(page.next_cursor)
            page = await session.list_tools(params=PaginatedRequestParams(cursor=page.next_cursor))
            available.extend(page.tools)
        tools = sorted(t.name for t in available if "*" in permitted or t.name in permitted)
        if not tools:
            raise BridgeError(_FAILED)
        counts = {}
        if query:
            for name in ("chub_list", "chub_search"):
                if name in tools:
                    counts[name] = total(await session.call_tool(name, {"limit": 1}))
        readonly = [t.name for t in available if t.name in tools and (
            t.name in READ_TOOLS or getattr(t.annotations, "read_only_hint", False))]
        return {"allowed": tools, "readonly": sorted(readonly)}, counts


def probe(profiles, model, sources, *, query=False):
    servers = [s for s in sources if s["kind"] == "mcp"]
    inventory, counts = {}, {}
    if servers:
        _, network, _, _, prefs = profiles.resolve(model)
        if any(prefs.get(k) == "deny" for k in ("network", "mcp")):
            raise BridgeError(_FAILED)
        for source in servers:
            config = options(source["_data"], network)
            try:
                tools, totals = asyncio.run(_test(config, query))
            except Exception:
                raise BridgeError(_FAILED) from None
            inventory[source["name"]] = tools
            counts[source["name"]] = totals
    return inventory, counts


def attach(runtime, sources, config):
    runtime.editor_options = {}
    runtime.file_hooks = {}
    runtime.sent_rules = set()
    runtime.instruction_rules = []
    runtime.servers = dict(runtime.original_servers)
    for source in sources:
        kind, name = source["kind"], source["name"]
        private = source.get("_data", {})
        if kind == "mcp":
            server = options(private, runtime.network)
            selection = config["tools"][name]
            allowed = selection["readonly" if runtime.readonly else "allowed"]
            if name in runtime.servers:
                existing = runtime.servers.pop(name).get("allowed_tools", [])
                allowed = [t for t in allowed if t in existing]
            if not allowed:
                continue
            runtime.sensitive.update(v for v in private.get("headers", {}).values() if v)
            runtime.sensitive.update(v for v in private.get("env", {}).values() if len(v) >= 8)
            runtime.servers[name] = {"editor": server, "allowed_tools": allowed}
        elif kind == "event":
            runtime.file_hooks.setdefault(private["event"], []).append(private["spec"])
        elif kind == "skill":
            runtime.editor_options.setdefault("skill_directories", []).append(private["directory"])
        elif kind == "instructions":
            if "text" in private:
                runtime.instruction_rules.append(("**", private["text"]))
            for raw, body in private.get("rules", []):
                runtime.instruction_rules.extend((pattern, body) for pattern in instruction_patterns(raw) if pattern)
