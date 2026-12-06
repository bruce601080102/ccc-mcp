"""The quick check to run before every commit (about 15 seconds): code style, JavaScript syntax, and the tests that
say what the project's shape must keep to. It does not replace the whole suite or the manual `Package checks` on
GitHub, which are what show differences between operating systems.

    python scripts/quick_check.py

To run it automatically before each `git commit`, once per clone:

    git config core.hooksPath .githooks
"""

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def step(title, argv):
    print(f"\n== {title}")
    if subprocess.run(argv, cwd=ROOT, check=False).returncode:
        print(f"\nQuick check FAILED at: {title}")
        sys.exit(1)


def main():
    step("ruff", [sys.executable, "-m", "ruff", "check", "--no-cache", "src", "tests"])
    node = shutil.which("node")
    if node:
        for script in sorted((ROOT / "src" / "ccc_mcp" / "interfaces" / "webui_static").glob("*.js")):
            step(f"node --check {script.name}", [node, "--check", str(script)])
    else:
        print("\n(node is not installed: the console's JavaScript was not checked)")
    step("project shape tests", [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-m", "contract"])
    print("\nQuick check passed. The whole suite and `Package checks` on GitHub are still separate steps.")


if __name__ == "__main__":
    main()
