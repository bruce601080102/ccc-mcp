# 2. Connect ChatGPT

MemoWagon runs locally. A Secure MCP Tunnel lets the ChatGPT web app call that local server without exposing an unauthenticated endpoint.

**Model API key vs. Tunnel runtime key:** `chatgpt-only` never uses a metered OpenAI *model* API key — it runs on your existing ChatGPT plan, with no separate per-token billing to set up. The only key this page asks for is the Tunnel's **runtime API key**, which only lets the Tunnel relay MCP calls to your local server; it is not a model key, and MemoWagon never bills tokens against it.

## Connect

1. Create a Tunnel in the OpenAI Platform and copy its `tunnel_...` ID and runtime API key.
2. In the terminal where MemoWagon is installed, run:

   ```bash
   memowagon connect tunnel_your_actual_id
   ```

3. Enter the runtime API key into the hidden terminal prompt—never paste it into chat or a repository.
4. Keep the terminal running, then add/select the corresponding MemoWagon connection in ChatGPT.

`connect` verifies the local CLI and Tunnel before work begins. Fix a failed check before attempting a project request.

Add `--reload` to keep that terminal running across a later `memowagon update`: it watches the installed MemoWagon package (version and file timestamps) and automatically restarts the tunnel connection the moment it changes, reusing the runtime key already entered so you are never prompted for it again. Without `--reload`, an update to MemoWagon requires Ctrl+C and a fresh `connect` (and a fresh key prompt) to take effect.

**Connecting again from the console.** Settings lists your saved connections; **Connect** on one needs no typing. The latest one is also filled into the form, and the key box says it is saved. The key stays on this computer and is never sent back to the page. The box is not a browser password field, so the browser's password manager does not ask who you are before filling it.

**Where this is in the console.** Settings opens with a "Where do I start?" card; choose *I want to work through ChatGPT* to jump to the connection part. [The Settings page](19-settings-page.md)

## Diagnose a connection

- A 401 from Tunnel poll normally means the runtime key or Tunnel ID is wrong; recreate or copy the current value and reconnect.
- If ChatGPT cannot see tools such as `list_workspace` or `read_workspace`, verify that the correct connection is selected and that the local `connect` process is still running.
- For a local probe, use the repository's `examples/mcp_probe.py` after the server is running.

An HTTPS + OAuth deployment is possible for an externally hosted service, but the Secure MCP Tunnel is the intended path for a personal local setup.

Continue with [Create a first project](3-first-project.md).
