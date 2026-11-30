"""Runs one chat turn in its own process (started by ChatHub), so a long answer does not block the console.
It does one thing, once, and exits."""

import argparse

from .core.context import identifier
from .service import CCCMCP


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", required=True)
    parser.add_argument("--turn", required=True)
    args = parser.parse_args()
    CCCMCP(args.home).run_chat_turn(identifier(args.turn))


if __name__ == "__main__":
    main()
