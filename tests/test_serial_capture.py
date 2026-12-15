import io

from tsukue import serialio
from tsukue.commands.test import serial_checks
from tsukue.redact import Redactor


class FakeSerial:
    """Hands out prepared bytes in small pieces, like a slow serial port."""

    def __init__(self, data: bytes, piece: int = 7):
        self.data, self.piece = data, piece

    def read(self, n):
        out, self.data = self.data[: self.piece], self.data[self.piece:]
        return out


BOOT = (b"\x1b[0;32mI (312) main_task: Calling app_main()\x1b[0m\r\n"
        b"SELFTEST gpio PASS gpio=5 high=1 low=0\r\n"
        b"SELFTEST pwm PASS gpio=4 freq=1000\r\n"
        b"SELFTEST done pass=2 fail=0\r\n"
        b"tick 1\r\n")
EXPECT = ["SELFTEST gpio PASS", "SELFTEST pwm PASS", "SELFTEST done"]
FAIL = [r"SELFTEST \w+ FAIL", "Guru Meditation"]


def test_stops_as_soon_as_everything_was_seen():
    sink = io.StringIO()
    cap = serialio.capture(FakeSerial(BOOT), seconds=2, expect=EXPECT, fail=FAIL, sink=sink)
    assert cap.stopped_by == "expect"
    assert len(cap.lines) == 4  # "tick 1" is not read any more
    assert "\x1b" not in sink.getvalue()  # colour codes are removed
    assert all(c["ok"] for c in serial_checks({"expect": EXPECT, "fail": FAIL}, cap))


def test_fail_pattern_ends_the_capture():
    data = BOOT.replace(b"gpio PASS", b"gpio FAIL")
    cap = serialio.capture(FakeSerial(data), seconds=2, expect=EXPECT, fail=FAIL)
    assert cap.stopped_by == "fail"
    assert cap.failed[0] == r"SELFTEST \w+ FAIL"
    checks = serial_checks({"expect": EXPECT, "fail": FAIL}, cap)
    assert [c["ok"] for c in checks] == [False, False, False, False]


def test_timeout_reports_what_was_missing():
    cap = serialio.capture(FakeSerial(BOOT[:80]), seconds=0.3, expect=EXPECT, fail=FAIL)
    assert cap.stopped_by == "timeout"
    checks = serial_checks({"expect": EXPECT, "fail": FAIL}, cap)
    assert [c["ok"] for c in checks] == [True, False, False, True]
    assert checks[1]["detail"] == "not seen"


def test_until_and_redaction():
    r = Redactor(hostname="DESK-PC01", username="taro", home=r"C:\Users\taro")
    data = b"sta ip: 192.168.1.20\r\nready\r\nmore\r\n"
    cap = serialio.capture(FakeSerial(data), seconds=2, until="^ready", redactor=r)
    assert cap.stopped_by == "until"
    assert cap.lines[0].endswith("sta ip: <ip>")
    assert len(cap.lines) == 2


CRASH = (b"\r\nabort() was called at PC 0x42008c1f on core 0\r\n"
         b"Backtrace: 0x40375b2e:0x3fc98f70 0x4037a8dd:0x3fc98f90\r\n"
         b"Rebooting...\r\n")
FAIL_WITH_ABORT = FAIL + [r"abort\(\) was called"]


def test_a_crash_right_after_the_last_expected_line_is_caught():
    data = BOOT.replace(b"tick 1\r\n", b"") + CRASH
    # Without a settle time the capture stops at "SELFTEST done" and never sees the crash.
    cap = serialio.capture(FakeSerial(data), seconds=2, expect=EXPECT, fail=FAIL_WITH_ABORT)
    assert cap.stopped_by == "expect"
    # With it, the crash turns the result into a failure, and the lines after it are kept.
    cap = serialio.capture(FakeSerial(data), seconds=2, expect=EXPECT, fail=FAIL_WITH_ABORT, settle=0.2)
    assert cap.stopped_by == "fail"
    assert cap.failed[0] == r"abort\(\) was called"
    assert any("Backtrace:" in line for line in cap.lines)
    checks = serial_checks({"expect": EXPECT, "fail": FAIL_WITH_ABORT}, cap)
    assert [c["ok"] for c in checks] == [True, True, True, False]


def test_settle_time_ends_a_good_run_without_waiting_for_the_timeout():
    cap = serialio.capture(FakeSerial(BOOT), seconds=5, expect=EXPECT, fail=FAIL, settle=0.2)
    assert cap.stopped_by == "expect"
    assert 0.2 <= cap.seconds < 1.0
    assert cap.lines[-1].endswith("tick 1")  # read during the settle time


def test_lines_after_a_fail_pattern_are_kept():
    data = BOOT.replace(b"gpio PASS", b"gpio FAIL")
    cap = serialio.capture(FakeSerial(data), seconds=5, expect=EXPECT, fail=FAIL, settle=0.2)
    assert cap.stopped_by == "fail" and "gpio FAIL" in cap.failed[1]
    checks = serial_checks({"expect": EXPECT, "fail": FAIL}, cap)
    # the other tests still ran, and the report says so
    assert [c["ok"] for c in checks] == [False, True, True, False]


def test_control_bytes_do_not_reach_the_log():
    cap = serialio.capture(FakeSerial(b"\x00\x0fok\x00 \x1b[0;33mW (1) x: warn\x1b[0m\r\nnext\r\n"), seconds=0.2)
    assert cap.lines[0].endswith(" ok W (1) x: warn") and cap.lines[1].endswith(" next")
