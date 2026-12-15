"""Serial port helpers: open without resetting the board, read lines until done."""
from __future__ import annotations

import datetime
import re
import time
from dataclasses import dataclass, field

from . import TsukueError

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")  # keep the log a plain text file


def open_port(device: str, baud: int):
    import serial

    ser = serial.Serial()
    ser.port = device
    ser.baudrate = baud
    ser.timeout = 0.05
    # Lower DTR and RTS before opening. With the defaults (both asserted), opening
    # the port can reset a board or hold it in reset, depending on how its DTR / RTS
    # lines are wired to EN and GPIO0.
    ser.dtr = False
    ser.rts = False
    try:
        ser.open()
    except serial.SerialException as e:
        raise TsukueError(f"cannot open {device}: {e}") from e
    return ser


def pulse_reset(ser, method: str = "rts") -> None:
    """Reset the board through the USB-serial adapter (RTS drives EN on ESP32 boards)."""
    if method == "none":
        return
    if method != "rts":
        raise TsukueError(f"unknown reset method: {method} (use \"rts\" or \"none\")")
    ser.dtr = False
    ser.rts = True
    time.sleep(0.1)
    ser.rts = False
    # Drop what arrived before and during the reset (the pins are not driven while
    # EN is low, so noise bytes show up). The boot message comes after this.
    ser.reset_input_buffer()


def compile_patterns(patterns) -> list[re.Pattern]:
    out = []
    for text in patterns:
        try:
            out.append(re.compile(text))
        except re.error as e:
            raise TsukueError(f"bad pattern {text!r}: {e}") from e
    return out


@dataclass
class Capture:
    lines: list[str] = field(default_factory=list)       # as saved: time stamp + redacted text
    matched: dict[str, str] = field(default_factory=dict)  # expect pattern -> the line that matched
    failed: tuple[str, str] | None = None                 # (fail pattern, line)
    stopped_by: str = "timeout"                           # expect / fail / until / timeout / interrupt
    seconds: float = 0.0


def capture(ser, *, seconds: float, expect=(), fail=(), until: str | None = None,
            settle: float = 0.0, redactor=None, sink=None, echo=None) -> Capture:
    """Read lines until every `expect` pattern was seen, a `fail` pattern was seen,
    the `until` pattern was seen, or `seconds` passed (0 = no limit, stop with Ctrl+C).

    After the last `expect` pattern, or after a `fail` pattern, reading goes on for
    `settle` seconds: a program that crashes right after its last "ok" line is still
    caught, and the lines after an error (a backtrace, for example) are kept.

    Each line gets the PC time and goes through the redactor before it is stored,
    written to `sink` or passed to `echo`.
    """
    expect_re = compile_patterns(expect)
    fail_re = compile_patterns(fail)
    until_re = compile_patterns([until])[0] if until else None
    cap = Capture()
    start = time.monotonic()
    pending = b""
    settle_until: float | None = None

    def handle(raw: bytes) -> bool:
        """Store one line. Return True when the capture should stop."""
        text = _CONTROL.sub("", _ANSI.sub("", raw.decode("utf-8", "replace").rstrip("\r")))
        stamp = datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]
        line = f"{stamp} {redactor.apply(text) if redactor else text}"
        cap.lines.append(line)
        if sink:
            sink.write(line + "\n")
            sink.flush()
        if echo:
            echo(line)
        nonlocal settle_until
        if cap.failed is None:
            for pattern in fail_re:
                if pattern.search(text):
                    cap.failed = (pattern.pattern, line)
                    cap.stopped_by = "fail"
                    if not settle:
                        return True
                    settle_until = time.monotonic() + settle
                    break
        for pattern in expect_re:
            if pattern.pattern not in cap.matched and pattern.search(text):
                cap.matched[pattern.pattern] = line
        if (cap.failed is None and settle_until is None and expect_re
                and len(cap.matched) == len({p.pattern for p in expect_re})):
            cap.stopped_by = "expect"
            if not settle:
                return True
            settle_until = time.monotonic() + settle
        if until_re and until_re.search(text) and cap.failed is None:
            cap.stopped_by = "until"
            return True
        return False

    try:
        done = False
        while not done:
            now = time.monotonic()
            if settle_until is not None and now >= settle_until:
                done = True  # stopped_by already says why (expect or fail)
                break
            if seconds and now - start >= seconds:
                if settle_until is None:
                    cap.stopped_by = "timeout"
                break
            pending += ser.read(4096)
            while b"\n" in pending and not done:
                raw, pending = pending.split(b"\n", 1)
                done = handle(raw)
        if not done and pending.strip():
            handle(pending)
    except KeyboardInterrupt:
        cap.stopped_by = "interrupt"
    cap.seconds = round(time.monotonic() - start, 2)
    return cap
