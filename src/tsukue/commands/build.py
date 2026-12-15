"""tsukue build / flash / run: drive the project's own build tool."""
from __future__ import annotations

from .. import ports as portlib
from ..backends import get_backend
from . import monitor


def register(sub) -> None:
    p = sub.add_parser("build", help="build the project with its own tool (idf.py)")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("flash", help="build if needed, then write to the board found by VID:PID")
    p.add_argument("--port", help="use this port instead of the one from [board]")
    p.set_defaults(func=cmd_flash)

    p = sub.add_parser("run", help="build -> flash -> monitor in one go")
    p.add_argument("--port", help="use this port instead of the one from [board]")
    p.add_argument("--seconds", type=float, default=None,
                   help="how long to monitor (default: [monitor] seconds; 0 = until Ctrl+C)")
    p.set_defaults(func=cmd_run)


def _printer(cfg):
    redactor = cfg.redactor()
    return lambda line: print(redactor.apply(cfg.shorten(line)), flush=True)


def cmd_build(args, cfg) -> int:
    backend = get_backend(cfg["project"]["kind"])
    return 1 if backend.build(cfg, out=_printer(cfg)) else 0


def cmd_flash(args, cfg) -> int:
    backend = get_backend(cfg["project"]["kind"])
    port = args.port or portlib.resolve(cfg["board"])
    return 1 if backend.flash(cfg, port, out=_printer(cfg)) else 0


def cmd_run(args, cfg) -> int:
    backend = get_backend(cfg["project"]["kind"])
    port = args.port or portlib.resolve(cfg["board"])
    if backend.flash(cfg, port, out=_printer(cfg)):
        print("tsukue: build or flash failed; not starting the monitor")
        return 1
    seconds = cfg["monitor"]["seconds"] if args.seconds is None else args.seconds
    return monitor.watch(cfg, port, seconds=seconds, reset=True, label="run")
