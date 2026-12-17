"""OWON VDS series PC oscilloscopes, through the SCPI server of the PC software.

The scope itself is not reached directly: OWON's PC software (VDS_S2 etc.) opens
a TCP port on the PC while it runs (5188 with VDS_S2 2.0.13) and accepts the commands of
"VDS Series SCPI Protocol". No VISA library is needed, a plain socket is enough.
"""
from __future__ import annotations

import re
import socket
import struct

from . import TsukueError

_NUMBER = re.compile(r"^\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*([A-Za-zµ%]*)\s*$")
_PREFIX = {"n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9}
_UNITS = ("Hz", "s", "S", "V", "v", "A", "%")

# Names accepted by `tsukue scope measure`, mapped to the SCPI item names.
ITEMS = {
    "period": "PERiod", "frequency": "FREQuency", "average": "AVERage", "max": "MAX", "min": "MIN",
    "top": "VTOP", "base": "VBASe", "amplitude": "VAMP", "pkpk": "PKPK", "rms": "CYCRms",
    "rise": "RTime", "fall": "FTime", "duty": "PDUTy", "nduty": "NDUTy",
    "width": "PWIDth", "nwidth": "NWIDth", "overshoot": "OVERshoot", "preshoot": "PREShoot",
}


def parse_value(text: str) -> float | None:
    """'1.000KHz' -> 1000.0, '500.0us' -> 0.0005, '0.5' -> 0.5, '?' -> None."""
    m = _NUMBER.match(text)
    if not m:
        return None
    value, unit = float(m.group(1)), m.group(2)
    for name in _UNITS:
        if unit.endswith(name):
            unit = unit[: -len(name)]
            if name == "%":
                value /= 100.0
            break
    if not unit:
        return value
    if unit in _PREFIX:
        return value * _PREFIX[unit]
    return None


class OwonVds:
    def __init__(self, host: str = "127.0.0.1", port: int = 5188, timeout: float = 5.0):
        self.host, self.port, self.timeout = host, port, timeout
        self.sock: socket.socket | None = None

    def __enter__(self):
        try:
            self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        except OSError as e:
            raise TsukueError(
                f"cannot reach the scope software at {self.host}:{self.port} ({e}); "
                "start the OWON PC software and connect the scope"
            ) from e
        return self

    def __exit__(self, *exc):
        if self.sock:
            self.sock.close()
            self.sock = None

    def _recv_some(self) -> bytes:
        assert self.sock is not None
        try:
            return self.sock.recv(65536)
        except socket.timeout:
            return b""

    def query_text(self, command: str) -> str:
        """Send one command and return its text reply (replies end with a line break)."""
        assert self.sock is not None
        self.sock.sendall(command.encode("ascii"))
        data = b""
        while not data.rstrip(b" ").endswith((b"\n", b"\r")):
            chunk = self._recv_some()
            if not chunk:
                break
            data += chunk
        if not data:
            raise TsukueError(f"no reply to {command!r} within {self.timeout} s")
        return data.decode("ascii", "replace").strip()

    def query_block(self, command: str) -> bytes:
        """Send a command whose reply is a 4-byte big-endian length followed by that many bytes."""
        assert self.sock is not None
        self.sock.sendall(command.encode("ascii"))
        data = b""
        while len(data) < 4:
            chunk = self._recv_some()
            if not chunk:
                raise TsukueError(f"no reply to {command!r} within {self.timeout} s")
            data += chunk
        (length,) = struct.unpack(">I", data[:4])
        if length > 64 * 1024 * 1024:
            # Not a length: the software answered with text (an error message).
            raise TsukueError(f"unexpected reply to {command!r}: {data[:60]!r}")
        while len(data) < 4 + length:
            chunk = self._recv_some()
            if not chunk:
                raise TsukueError(f"reply to {command!r} stopped at {len(data) - 4} of {length} bytes")
            data += chunk
        return data[4:4 + length]

    def idn(self) -> str:
        return self.query_text("*IDN?")

    def running(self) -> bool:
        """False while the scope is stopped. It still answers then, with the waveform it holds."""
        return self.query_text("*RUNStop?").upper() == "RUN"

    def measure(self, channel: int, item: str) -> tuple[float | None, str]:
        """Return (value in base units, raw reply) for one measurement item."""
        if item not in ITEMS:
            raise TsukueError(f"unknown measurement: {item} (known: {', '.join(ITEMS)})")
        scpi = ITEMS[item]
        self.query_text(f":MEASure:SOURce CH{channel}")
        self.query_text(f":MEASure:ADD {scpi}")
        raw = self.query_text(f":MEASure{channel}:{scpi}?")
        return parse_value(raw), raw

    def wave(self, channel: int) -> list[int]:
        """The samples on the screen as signed 8-bit values (0 = the centre of the channel)."""
        block = self.query_block(f"*ADC? CH{channel}")
        return list(struct.unpack(f"{len(block)}b", block))
