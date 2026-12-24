"""One detached supervisor per delivery, also covering a frozen renderer or CLI."""
import subprocess
import sys
import time
from pathlib import Path

from .core import experience_store
from .core.experience import DEADLINE, interrupted
from .core.experience_session import Session, Unfinished
from .interfaces.walk import _wait_for_round
from .service import CCCMCP


def work(hub, row):
    try:
        Session(hub, row).execute()
    except Unfinished as exc:
        interrupted(hub, row["id"], str(exc))
    except Exception:
        interrupted(hub, row["id"], "unexpected")
        raise
    finally:
        experience_store.finish(hub.home, row["project_id"], row["id"])


def main():
    hub = CCCMCP(Path(sys.argv[1]))
    run = sys.argv[2]
    row = hub.store.one("SELECT * FROM experience_runs WHERE id=? AND status='running'", (run,))
    if not row:
        return
    if len(sys.argv) == 4:
        return work(hub, row)
    reason = "start"
    try:
        process = subprocess.Popen([sys.executable, "-P", "-m", "ccc_mcp.experience_worker",
                                    str(hub.home), run, "run"])
        stop_requested = None

        def stopped():
            nonlocal stop_requested
            pending = hub.store.one(
                "SELECT json_extract(report,'$.stage') AS stage FROM experience_runs "
                "WHERE id=? AND json_extract(report,'$.stopping')=1", (run,))
            if not pending:
                return False
            if pending["stage"] != "rendering":
                return True
            # Let the converter close its own document before hard-killing a stuck worker.
            if stop_requested is None:
                stop_requested = time.monotonic()
            return time.monotonic() - stop_requested >= 4

        code = _wait_for_round(process, DEADLINE - (time.time() - row["started"]), stopped)
        reason = "timeout" if code is None else "unexpected"
    finally:
        interrupted(hub, run, reason)
        if row["kind"] == "goal" and hub.store.one(
                "SELECT 1 FROM goal_runs WHERE id=? AND status='VERIFYING'", (row["source"],)):
            hub.wake_goal_run(row["source"])


if __name__ == "__main__":
    main()
