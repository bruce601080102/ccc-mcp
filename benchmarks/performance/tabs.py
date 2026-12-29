"""Run with PYTHONPATH=src:tests python benchmarks/performance/tabs.py (real Chrome, temporary projects)."""
import json
import tempfile
import time
from pathlib import Path

import clean_machine

PAGES = [
    ("/p/demo/tasks", "#work-search"),
    ("/p/demo/chat", "#chat-settings-toggle"),
    ("/p/demo/memory", ".memory-card"),
    ("/p/demo/overview", "#btn-copy-path"),
    ("/skills", "#skills-project"),
    ("/settings", "#set-chatgpt"),
    ("/backlog/demo", ".title-row a[href='#/backlog']"),
    ("/", "#btn-add-project"),
]


def measure(page, path, selector):
    return page.eval(f"""
        performance.clearResourceTimings();
        const start = performance.now();
        location.hash = '#' + {json.dumps(path)};
        return new Promise((resolve, reject) => {{
          function tick() {{
            if (performance.now() - start > 10000) return reject(Error(location.hash));
            if (!document.querySelector({json.dumps(selector)})) return requestAnimationFrame(tick);
            requestAnimationFrame(() => resolve([
              performance.now() - start,
              performance.getEntriesByType("resource").map(r => [new URL(r.name).pathname, r.duration])
            ]));
          }}
          requestAnimationFrame(tick);
        }});
    """)


def main():
    clean_machine.apply()
    from test_ui_browser import env, open_page

    with tempfile.TemporaryDirectory() as tmp:
        class Temp:
            def mktemp(self, name):
                return Path(tmp)

        session = env.__wrapped__(Temp())
        app = next(session)
        try:
            hub = app["bg"]
            for i in range(13):
                root = Path(tmp) / f"sample{i}"
                root.mkdir()
                hub.register_project(root, root.name, "test")
            hub.authorize_project_web("demo", "demo")
            for i in range(12):
                hub.create_task("demo", f"Check item {i}")
            for i in range(14):
                hub.create_goal("demo", f"Plan step {i}")
            page = open_page(app, "#/")
            page.wait_for("document.getElementById('btn-add-project')")
            for i in range(6):
                for path, selector in PAGES:
                    time.sleep(0.35)
                    elapsed, calls = measure(page, path, selector)
                    print(json.dumps([i, path, round(elapsed, 1), calls]), flush=True)
            page.close()
        finally:
            next(session, None)


if __name__ == "__main__":
    main()
