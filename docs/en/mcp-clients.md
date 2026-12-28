# Use MemoWagon from another chat or app

[繁體中文](../ch/mcp-clients.md) · [Quick start](../../README.md#quick-start)

MCP lets another app look up a project, start work and read progress. Connect to the same MemoWagon home and choose the same registered project to pick up its records. Private conversations held by another service stay there.

| Client | Connection |
|---|---|
| ChatGPT | [Secure MCP Tunnel](2-connect-chatgpt.md) |
| [Claude Desktop](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop) | Start a local process. No public URL needed. |
| [Claude.ai](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp) | Settings → Connectors → Add custom connector |
| [Gemini web](https://support.google.com/gemini/answer/17209137) | Settings → Connected Apps → Custom apps. Personal accounts currently require US access, English, age 18+ and History on. |
| Your own app | Local stdio or remote Streamable HTTP |

## On the same computer

1. In the MemoWagon console, open **Settings → ChatGPT · Claude · Gemini → Set up a chat connection**. Copy the local configuration.
2. In Claude Desktop, open **Settings → Developer → Edit Config**. For an empty configuration, paste the whole block. Otherwise merge just the `MemoWagon` entry into the existing `mcpServers` object. Save and restart Claude Desktop. Other local clients can launch the same command with the same arguments.
3. Select MemoWagon in a new chat. Try “List existing work in hello-demo without creating a task.” Substitute your project ID.

Local stdio exposes write tools. Only give this configuration to trusted clients and keep the machine-specific paths private.

## From a web chat

The chat service needs a reachable HTTPS MCP endpoint. If you already have one, enter its URL, such as `https://bridge.example.com/mcp`, in the connector settings above and follow the sign-in prompts. The console can copy a configured URL when it sees your OAuth settings. This does not verify connectivity. A ChatGPT tunnel ID, console URL or localhost address won't work here.

For a self-hosted deployment, point a TLS reverse proxy at `http://127.0.0.1:8765/mcp` and preserve the public Host and Authorization headers. Provide an MCP-compatible OAuth authorization server with discovery, authorization code and PKCE support. Register the client's redirect URI with that service if needed. Replace the following example values with your issuer, resource and key set.

```bash
export MEMOWAGON_OAUTH_ISSUER=https://identity.example.com/
export MEMOWAGON_OAUTH_AUDIENCE=https://bridge.example.com/mcp
export MEMOWAGON_OAUTH_JWKS_URL=https://identity.example.com/.well-known/jwks.json
memowagon serve --transport streamable-http
```

Start read-only. Add `--enable-writes` only when you want to dispatch work. MemoWagon verifies JWTs carrying the `ccc-mcp` scope. You supply the login service and TLS. Clients using one home share access to its projects. Use separate homes and deployments for separate trust boundaries.

## Integrate your app

Initialize an MCP session with your SDK and use `tools/list` to discover the available tools and argument schemas. For a read-only first request, pass these parameters to `tools/call`.

```json
{"name":"get_context","arguments":{"project_id":"hello-demo","query":"invoice_export.py"}}
```

The response includes project purpose, rules and any relevant references. Check existing work with `get_work_overview`. Use `start_project_request` for one new deliverable or `start_goal` for dependent stages. Reuse the same GOAL `request_key` on retries. Check progress before continuing existing work to avoid duplicates. The person approves plans locally.
