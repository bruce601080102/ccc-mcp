"""Rewrites one stopped stage in plain words in its own process (started by PlainHub), so the console is not
kept waiting for the AI. It does one thing, once, and exits."""

import argparse

from .core.context import identifier
from .service import CCCMCP


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--translate", action="store_true")
    parser.add_argument("--automatic", action="store_true")
    args = parser.parse_args()
    bridge = CCCMCP(args.home)
    if args.translate:
        bridge.write_translations(args.project, identifier(args.run), automatic=args.automatic)
    else:
        bridge.write_plain(args.project, identifier(args.run))


if __name__ == "__main__":
    main()
