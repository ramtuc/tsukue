"""tsukue monitor: read the serial port for a while, then stop by itself."""
from __future__ import annotations

from .. import ports as portlib
from .. import runs, serialio


def register(sub) -> None:
    p = sub.add_parser("monitor", help="read the serial port; ends by itself after --seconds or --until")
    p.add_argument("--port", help="use this port instead of the one from [board]")
    p.add_argument("--seconds", type=float, default=None,
                   help="stop after this many seconds (default: [monitor] seconds; 0 = until Ctrl+C)")
    p.add_argument("--until", metavar="REGEX", help="stop when a line matches")
    p.add_argument("--reset", action="store_true", help="reset the board first")
    p.set_defaults(func=run)


def watch(cfg, port: str, *, seconds: float, reset: bool, until: str | None = None,
          label: str = "monitor") -> int:
    run_dir = runs.new_run(cfg.runs_dir, label)
    ser = serialio.open_port(port, cfg["board"]["baud"])
    try:
        if reset:
            serialio.pulse_reset(ser, cfg["board"]["reset"])
        with open(run_dir / "serial.log", "w", encoding="utf-8", newline="\n") as sink:
            cap = serialio.capture(ser, seconds=seconds, until=until, redactor=cfg.redactor(),
                                   sink=sink, echo=lambda line: print(line, flush=True))
    finally:
        ser.close()
    print(f"tsukue: {len(cap.lines)} lines in {cap.seconds} s ({cap.stopped_by}) -> "
          f"{cfg.show(run_dir / 'serial.log')}")
    # With --until, not seeing the line is a failure; otherwise running out of time is normal.
    return 1 if until and cap.stopped_by != "until" else 0


def run(args, cfg) -> int:
    port = args.port or portlib.resolve(cfg["board"])
    seconds = cfg["monitor"]["seconds"] if args.seconds is None else args.seconds
    return watch(cfg, port, seconds=seconds, reset=args.reset, until=args.until)
