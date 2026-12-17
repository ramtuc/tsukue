"""tsukue test: reset the board, read its log, decide PASS or FAIL.

PASS: every [test] expect pattern was seen, no [test] fail pattern was seen,
      and every [[scope.check]] value is inside its range.
The verdict is the exit code (0 = PASS, 1 = FAIL) and runs/<time>-test/result.json.
"""
from __future__ import annotations

import json
import time

from .. import TsukueError, __version__, runs, serialio
from .. import ports as portlib
from ..backends import get_backend


def register(sub) -> None:
    p = sub.add_parser("test", help="reset the board, watch its log, exit 0 on PASS / 1 on FAIL")
    p.add_argument("--port", help="use this port instead of the one from [board]")
    p.add_argument("--flash", action="store_true", help="build and flash before testing")
    p.add_argument("--timeout", type=float, default=None, help="seconds to wait (default: [test] timeout_s)")
    p.add_argument("--no-scope", action="store_true", help="skip the [[scope.check]] items")
    p.add_argument("--json", action="store_true", help="print only the result, as one line of JSON")
    p.add_argument("--ask-on-fail", action="store_true", help="on FAIL, hand the log to Claude (tsukue ask)")
    p.set_defaults(func=run)


def serial_checks(test_cfg: dict, cap: serialio.Capture) -> list[dict]:
    checks = []
    for pattern in dict.fromkeys(test_cfg["expect"]):
        line = cap.matched.get(pattern)
        checks.append({"name": f"serial: /{pattern}/", "ok": line is not None,
                       "detail": line or "not seen"})
    if cap.failed:
        pattern, line = cap.failed
        checks.append({"name": f"serial: no /{pattern}/", "ok": False, "detail": line})
    elif test_cfg["fail"]:
        checks.append({"name": "serial: no fail pattern", "ok": True, "detail": ""})
    return checks


def scope_checks(cfg) -> list[dict]:
    from .scope import connect

    checks = []
    try:
        with connect(cfg) as scope:
            if not scope.running():
                # A stopped scope keeps answering with the waveform it holds. Those values
                # say nothing about the program that was just started.
                return [{"name": "scope: running", "ok": False,
                         "detail": "the scope is stopped, its values are from an old waveform; press Run/Stop"}]
            for item in cfg["scope"]["check"]:
                channel, what = item.get("channel", 1), item["measure"]
                value, raw = scope.measure(channel, what)
                low, high = item.get("min", float("-inf")), item.get("max", float("inf"))
                ok = value is not None and low <= value <= high
                checks.append({"name": f"scope: CH{channel} {what} in [{low}, {high}]", "ok": ok,
                               "detail": raw, "value": value})
    except TsukueError as e:
        checks.append({"name": "scope: reachable", "ok": False, "detail": str(e)})
    return checks


def run(args, cfg) -> int:
    test_cfg = cfg["test"]
    if not test_cfg["expect"] and not test_cfg["fail"]:
        raise TsukueError("nothing to check: set [test] expect / fail in tsukue.toml")
    quiet = args.json
    say = (lambda line: None) if quiet else (lambda line: print(line, flush=True))
    redactor = cfg.redactor()
    port = args.port or portlib.resolve(cfg["board"])
    run_dir = runs.new_run(cfg.runs_dir, "test")
    started, t0 = runs.now_iso(), time.monotonic()
    checks: list[dict] = []
    reason = ""

    if args.flash:
        backend = get_backend(cfg["project"]["kind"])
        with open(run_dir / "build.log", "w", encoding="utf-8", newline="\n") as log:
            def out(line: str) -> None:
                line = redactor.apply(cfg.shorten(line))
                log.write(line + "\n")
                say(line)
            rc = backend.flash(cfg, port, out=out)
        checks.append({"name": "build and flash", "ok": rc == 0, "detail": f"exit code {rc}"})

    if all(c["ok"] for c in checks):
        timeout = test_cfg["timeout_s"] if args.timeout is None else args.timeout
        ser = serialio.open_port(port, cfg["board"]["baud"])
        try:
            serialio.pulse_reset(ser, cfg["board"]["reset"])
            with open(run_dir / "serial.log", "w", encoding="utf-8", newline="\n") as sink:
                cap = serialio.capture(ser, seconds=timeout, expect=test_cfg["expect"],
                                       fail=test_cfg["fail"], settle=test_cfg["settle_s"],
                                       redactor=redactor, sink=sink, echo=say)
        finally:
            ser.close()
        checks += serial_checks(test_cfg, cap)
        if cap.stopped_by == "timeout":
            reason = f"timed out after {timeout:g} s"
        elif cap.stopped_by == "fail":
            reason = "a fail pattern was seen"
        elif cap.stopped_by == "interrupt":
            reason = "interrupted"
            checks.append({"name": "not interrupted", "ok": False, "detail": "Ctrl+C"})

    if all(c["ok"] for c in checks) and cfg["scope"]["check"] and not args.no_scope:
        checks += scope_checks(cfg)

    passed = all(c["ok"] for c in checks)
    if not passed and not reason:
        reason = next(c["name"] for c in checks if not c["ok"])
    result = {
        "tool": "tsukue", "version": __version__, "command": "test", "started": started,
        "verdict": "PASS" if passed else "FAIL", "reason": "" if passed else reason,
        "seconds": round(time.monotonic() - t0, 1), "checks": checks, "run": run_dir.name,
    }
    runs.write_json(run_dir / "result.json", result)

    if args.json:
        print(json.dumps(result))  # ASCII only: safe in any console code page
    else:
        good = sum(1 for c in checks if c["ok"])
        print(f"\n{result['verdict']}  {good}/{len(checks)} checks in {result['seconds']} s"
              + (f"  ({reason})" if not passed else ""))
        for c in checks:
            print(f"  {'ok  ' if c['ok'] else 'FAIL'}  {c['name']}")
        print(f"result: {cfg.show(run_dir / 'result.json')}")

    if not passed and args.ask_on_fail:
        from . import ask

        ask.ask_about(cfg, run_dir, question=None, dry_run=False, quiet=quiet)
    return 0 if passed else 1
