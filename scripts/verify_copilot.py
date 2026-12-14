"""Manual SDK check. Uses a real runtime, a scripted loopback model and disposable files."""
import asyncio
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ccc_mcp.adapters.agents.copilot import CopilotRuntime
from ccc_mcp.adapters.runtime_profiles import Profiles
from ccc_mcp.interfaces.runtime import manage


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.tools = [t["function"]["name"] for t in request["tools"]]
        results = [m["content"] for m in request["messages"] if m["role"] == "tool"]
        index = len(results)
        if results:
            self.server.results.append(str(results[-1]))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        delta = {"role": "assistant"}
        if index < len(self.server.steps):
            name, args = self.server.steps[index]
            delta["tool_calls"] = [{"index": 0, "id": f"call_{index}", "type": "function",
                                    "function": {"name": name, "arguments": json.dumps(args)}}]
            finish = "tool_calls"
        else:
            delta["content"] = "OK"
            finish = "stop"
        for part, reason in [(delta, None), ({}, finish)]:
            event = {"id": "s", "model": "sample", "object": "chat.completion.chunk",
                     "choices": [{"delta": part, "finish_reason": reason, "index": 0}]}
            self.wfile.write(b"data: " + json.dumps(event).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")


def verify(server, home, root):
    store = Profiles(home)
    net = store.save("network", "", {"name": "test", "mode": "direct"})
    key = store.save("model", "", dict(name="test", provider="compatible", model="sample", network=net,
                                       url=f"http://127.0.0.1:{server.server_port}/v1"))
    with store.db() as db:
        db.execute("INSERT INTO prefs VALUES('runtime',?)", (str(Path(sys.argv[1]).absolute()),))
        db.executemany("INSERT INTO prefs VALUES(?,?)",
                       [(k, "allow") for k in ["terminal", "network", "write", "git", "install"]])
    print(asyncio.run(manage(home, {"action": "diagnose", "id": key})))
    server.results = []
    shell = ("powershell", "if (!(Test-Path demo.txt)) { exit 1 }") if os.name == "nt" else ("bash", "test -f demo.txt")
    server.steps = [("create", {"path": "demo.txt", "file_text": "HELLO"}),
                    ("view", {"path": "demo.txt"}), (shell[0], {"command": shell[1], "description": "test file"})]
    runtime = CopilotRuntime(home, key)
    events = []
    asyncio.run(runtime.execute("Run fixture", root, lambda *args: events.append(args), lambda: False, 45))
    assert (Path(root) / "demo.txt").read_text().strip() == "HELLO"
    assert "HELLO" in server.results[1] and "exit code 0" in server.results[2]
    assert runtime.streamed
    print("PASS SDK BYOK, streaming, file creation, reading and terminal test")
    server.steps = [("connection_probe", {})]
    runtime = CopilotRuntime(home, key, probe=True)
    asyncio.run(runtime.execute("Run probe", root, lambda *_: None, lambda: False, 45))
    assert runtime.called
    print("PASS SDK custom tool callback (scripted model)")


    helper = Path(home) / "helper.py"
    helper.write_text("""from mcp.server.mcpserver import MCPServer
server = MCPServer("fixture")
@server.tool()
def hello() -> str:
    return "verified-hello"
@server.tool()
def hidden() -> str:
    return "not-enabled"
server.run()
""")
    with store.db() as db:
        db.executemany("INSERT INTO prefs VALUES(?,?)", [(k, "allow") for k in ["mcp", "browser", "desktop"]])
    server.steps = [("fixture-hello", {})]
    runtime = CopilotRuntime(home, key, servers={"fixture": {
        "command": sys.executable, "args": [str(helper)], "allowed_tools": ["hello"]}})
    asyncio.run(runtime.execute("Run MCP", root, lambda *_: None, lambda: False, 45))
    assert "verified-hello" in server.results[-1] and "fixture-hidden" not in server.tools
    print("PASS SDK MCP tool and allow list")
    with store.db() as db:
        db.execute("UPDATE prefs SET v='deny' WHERE k='write'")
    server.steps = [("create", {"path": "forbidden.txt", "file_text": "DENIED"})]
    runtime = CopilotRuntime(home, key)
    asyncio.run(runtime.execute("Denied write", root, lambda *_: None, lambda: False, 45))
    assert not (Path(root) / "forbidden.txt").exists()
    print("PASS SDK denied write")


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Model) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as root:
                verify(server, home, root)
        finally:
            server.shutdown()
