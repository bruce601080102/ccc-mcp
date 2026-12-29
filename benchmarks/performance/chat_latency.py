"""Measure real Chrome click → first visible reply → ready with a fixed local CLI.

Run from a checkout using the dev environment, e.g. python benchmarks/performance/chat_latency.py claude.
The POSIX fixture replaces only the provider, never the UI, worker or index.
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

STUB = r'''
import json, sys, time
args = sys.argv[1:]
if "--help" in args:
    print("--input-format --system-prompt-snapshot --json")
elif "--version" in args:
    print("fixture 1.0")
elif "status" in args:
    print(json.dumps({"loggedIn":True}))
else:
    def emit(**d):
        print(json.dumps(d), flush=True)
    for line in sys.stdin if "--input-format" in args else [sys.stdin.read()]:
        if "control_request" in line:
            emit(type="control_response", response=dict(subtype="success",response=dict(models=[])))
            break
        time.sleep(.080)
        if sys.argv[0].endswith("claude"):
            emit(type="system", subtype="init", session_id="session-9")
            emit(type="assistant",message=dict(content=[dict(type="text",text="BenchReply")]))
            time.sleep(.040)
            emit(type="result",session_id="session-9",subtype="success",is_error=False,usage=dict(input_tokens=12,output_tokens=3),result="BenchReply")
        else:
            emit(type="thread.started", thread_id="thread-1")
            emit(type="item.completed", item=dict(type="agent_message",text="BenchReply"))
            time.sleep(.040)
            emit(type="turn.completed", usage={})
'''

MEASURE = """
const q = s => document.querySelector(s);
const count = () => [...document.querySelectorAll('.chat-answer')].filter(e => e.innerText.includes('BenchReply')).length;
const box = q('#chat-text'), button = q('#chat-send'), prev = count();
box.value = MESSAGE;
box.dispatchEvent(new Event('input',{bubbles:true}));
if(button.disabled) throw Error("send disabled");
const start = performance.now();
button.click();
return new Promise((resolve,reject)=>{
 let first;
 function check() {
  const t = performance.now() - start;
  if(t > 15000) return reject(Error(document.body.innerText.slice(-600)));
  if(!first && count() > prev) first = t;
  if(first && q('#chat-send:not(:disabled)')) return resolve([first,t]);
  requestAnimationFrame(check);
 }
 requestAnimationFrame(check);
});
"""


def run(folder, tool, rooms, turns, samples):
    import clean_machine
    clean_machine.apply()
    from test_ui_browser import env, open_page

    folder = Path(folder)
    cli = folder / tool
    cli.write_text(f"#!{sys.executable}\n" + STUB, encoding="utf-8")
    cli.chmod(0o700)
    os.environ["PATH"] = str(folder) + os.pathsep + os.environ["PATH"]

    class Temp:
        def mktemp(self, name):
            return folder

    server = env.__wrapped__(Temp())
    app = next(server)
    try:
        hub = app["bg"]
        hub.authorize_project_web("demo", "demo")
        for room in range(rooms):
            key = hub.create_chat("demo", tool)["id"]
            page = open_page(app, f"#/p/demo/chat/{key}")
            try:
                page.wait_for("document.querySelector('#chat-send:not(:disabled)')")
                time.sleep(0.6)
                for turn in range(turns):
                    text = ["請簡短解釋什麼是彩虹？", "為什麼下雨後比較容易看到？", "用一句話解釋折射。"][turn % 3]
                    first, ready = page.eval(MEASURE.replace("MESSAGE", json.dumps(text)))
                    state = hub.get_chat("demo", key)
                    assert state["turns"][-1]["status"] == "DONE" and len(state["turns"]) == turn + 1
                    assert [e["text"] for e in state["events"] if e["kind"] == "text"] == ["BenchReply"] * (turn+1)
                    sample = dict(tool=tool, room=room, turn=turn, first=round(first, 2), ready=round(ready, 2))
                    if samples:
                        with samples.open("a", encoding="utf-8") as out:
                            print(json.dumps(sample), file=out)
                    print(json.dumps(sample if not samples else [tool, room, turn, "DONE", "BenchReply"]), flush=True)
                    time.sleep(.15)
            finally:
                page.close()
    finally:
        next(server, None)


if __name__ == "__main__":
    sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
    os.environ["PYTHONPATH"] = str(ROOT / "src")
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("tool", choices=["claude", "codex"])
    parser.add_argument("--rooms", type=int, default=3)
    parser.add_argument("--turns", type=int, default=3)
    parser.add_argument("--samples", type=Path, help="Append timings separately for stable Fast Anything stdout")
    args = parser.parse_args()
    if os.name == "nt":
        parser.error("The local executable fixture requires POSIX.")
    with tempfile.TemporaryDirectory() as temp:
        run(temp, args.tool, args.rooms, args.turns, args.samples)
