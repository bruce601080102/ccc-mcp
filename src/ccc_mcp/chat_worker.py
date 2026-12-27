"""Detached chat worker. The console may send more turns for this conversation."""

import argparse
import sys
from contextlib import suppress

from .core.context import identifier
from .service import CCCMCP


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", required=True)
    parser.add_argument("--turn", required=True)
    parser.add_argument("--follow", action="store_true")
    args = parser.parse_args()
    hub = CCCMCP(args.home)
    turn = identifier(args.turn)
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
