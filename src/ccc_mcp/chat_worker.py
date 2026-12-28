"""Detached chat worker. The console may send more turns for this conversation."""

import argparse
import os
import sys
from contextlib import suppress

from .core.context import identifier
from .service import CCCMCP


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", required=True)
    first = parser.add_mutually_exclusive_group(required=True)
    first.add_argument("--turn")
    first.add_argument("--standby", action="store_true")
    parser.add_argument("--follow", action="store_true")
    args = parser.parse_args()
    if args.standby:
        # Only import Python modules in advance. No database, project or AI
        # session is opened until the console assigns this process a turn.
        message = sys.stdin.readline()
        if not message:
            return
        args.turn = message.strip()
    turn = identifier(args.turn)
    hub = CCCMCP(args.home)
    if args.standby:
        log = hub._chat_worker_log(turn)
        log.parent.mkdir(parents=True, exist_ok=True)
        with os.fdopen(os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "ab") as err:
            os.dup2(err.fileno(), 2)
    if not args.follow:
        return hub.run_chat_turn(turn)

    from .core.chat_stream import ClaudeStream

    def notify(marker="+"):
        with suppress(OSError):
            print(marker, flush=True)

    hub.chat_notify = notify
    hub.chat_stream = ClaudeStream()
    key = None
    try:
        # Keep prepared statements between messages. There is no open
        # transaction while blocked on the next ID or the model.
        with hub.store.reading(), hub.store.worker_writes():
            while True:
                current = hub.store.one("SELECT project_id,chat_id FROM chat_turns WHERE id=? AND status='RUNNING'", (turn,))
                if not current or (key and key != current):
                    return
                key = current
                hub.run_chat_turn(turn)
                notify(turn)
                message = sys.stdin.readline()
                if not message:
                    return
                turn = identifier(message.strip())
    finally:
        hub.chat_stream.close()


if __name__ == "__main__":
    main()
