"""Command line entry point.

Every command ends by itself and reports through its exit code:
  0 = done / PASS,  1 = FAIL (the thing checked is not OK),  2 = wrong usage or environment
"""
from __future__ import annotations

import argparse
import os
import sys

from . import TsukueError, __version__
from .commands import ask, build, doctor, init, monitor, photo, ports, report, scope, spice, test
from .config import load_config

MODULES = (doctor, ports, build, monitor, test, scope, spice, photo, report, ask, init)


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tsukue",
        description="One CLI for the chores on an embedded developer's desk.",
        epilog="Settings are read from tsukue.toml (searched upward from the current folder).",
    )
    parser.add_argument("--version", action="version", version=f"tsukue {__version__}")
    parser.add_argument("-c", "--config", metavar="FILE", help="use this tsukue.toml")
    sub = parser.add_subparsers(dest="command", metavar="<command>")
    for module in MODULES:
        module.register(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # a log line the console cannot show must not crash us
        except (AttributeError, ValueError):
            pass
    parser = make_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 2
    try:
        cfg = load_config(args.config)
        return int(args.func(args, cfg) or 0)
    except TsukueError as e:
        print(f"tsukue: error: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("tsukue: interrupted", file=sys.stderr)
        return 130
    except Exception as e:
        # A bug or an environment nobody thought of. It says nothing about the thing
        # that was being checked, so it must not look like a FAIL (1).
        if os.environ.get("TSUKUE_DEBUG"):
            raise
        from .redact import Redactor

        print(f"tsukue: error: unexpected {type(e).__name__}: {Redactor().apply(str(e))}"
              " (set TSUKUE_DEBUG=1 to see the traceback)", file=sys.stderr)
        return 2
