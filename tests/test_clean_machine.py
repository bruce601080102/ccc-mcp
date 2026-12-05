"""The tests must not see this computer: see clean_machine."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from ccc_mcp.service import CCCMCP

pytestmark = pytest.mark.skipif(os.environ.get("CCC_TEST_REAL_MACHINE") == "1", reason="run on the real machine")


def test_a_run_sees_neither_the_developers_folder_nor_installed_ai_tools():
    assert str(Path.home()) == os.environ["CCC_TEST_HOME"]
    assert not CCCMCP._tool_installed("codex") and not CCCMCP._tool_installed("claude")
    if os.name != "nt":
        assert shutil.which("codex") is None and shutil.which("claude") is None
        assert shutil.which("git")                       # everything else is still there
        name = subprocess.run(["git", "config", "--global", "user.name"], capture_output=True, text=True, check=True)
        assert name.stdout.strip() == "ci"
