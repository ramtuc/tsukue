"""Find a board by what it is (USB VID/PID, serial number), not by its COM number."""
from __future__ import annotations

from dataclasses import asdict, dataclass

from . import TsukueError


@dataclass
class PortInfo:
    device: str
    vid: int | None
    pid: int | None
    serial: str
    description: str

    @property
    def usb_id(self) -> str:
        if self.vid is None or self.pid is None:
            return "-"
        return f"{self.vid:04X}:{self.pid:04X}"

    def as_dict(self) -> dict:
        d = asdict(self)
        d["usb_id"] = self.usb_id
        return d


def scan() -> list[PortInfo]:
    from serial.tools import list_ports

    found = []
    for p in sorted(list_ports.comports(), key=lambda p: p.device):
        found.append(PortInfo(p.device, p.vid, p.pid, p.serial_number or "", p.description or ""))
    return found


def match(ports: list[PortInfo], vid=None, pid=None, serial: str = "") -> list[PortInfo]:
    out = []
    for p in ports:
        if vid is not None and p.vid != vid:
            continue
        if pid is not None and p.pid != pid:
            continue
        if serial and p.serial.upper() != serial.upper():
            continue
        out.append(p)
    return out


def resolve(board: dict, ports: list[PortInfo] | None = None) -> str:
    """Return the one port that the [board] table points at."""
    if board.get("port"):
        return board["port"]
    vid, pid, serial = board.get("vid"), board.get("pid"), board.get("serial", "")
    if vid is None and pid is None and not serial:
        raise TsukueError("no board is described: set [board] vid / pid in tsukue.toml")
    found = match(scan() if ports is None else ports, vid, pid, serial)
    want = f"VID:PID {vid or 0:04X}:{pid or 0:04X}" + (f" serial {serial}" if serial else "")
    if not found:
        raise TsukueError(f"no serial port matches {want} (is the board plugged in?)")
    if len(found) > 1:
        lines = "\n".join(f"  {p.device}  serial={p.serial or '-'}  {p.description}" for p in found)
        raise TsukueError(
            f"{len(found)} ports match {want}:\n{lines}\n"
            "add [board] serial = \"...\" to tsukue.local.toml to pick one"
        )
    return found[0].device
