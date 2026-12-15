"""tsukue ports: list serial ports with their USB IDs; pick the board from the config."""
from __future__ import annotations

import json

from .. import ports as portlib


def register(sub) -> None:
    p = sub.add_parser("ports", help="list serial ports with VID:PID and serial number")
    p.add_argument("--json", action="store_true", help="print the list as JSON")
    p.add_argument("--pick", action="store_true",
                   help="print only the port that [board] in tsukue.toml points at")
    p.set_defaults(func=run)


def run(args, cfg) -> int:
    found = portlib.scan()
    if args.pick:
        print(portlib.resolve(cfg["board"], found))
        return 0
    if args.json:
        print(json.dumps([p.as_dict() for p in found]))  # ASCII only: safe in any console code page
        return 0
    if not found:
        print("no serial ports")
        return 0
    rows = [("PORT", "VID:PID", "SERIAL", "DESCRIPTION")]
    rows += [(p.device, p.usb_id, p.serial or "-", p.description) for p in found]
    widths = [max(len(r[i]) for r in rows) for i in range(3)]
    for r in rows:
        print(f"{r[0]:<{widths[0]}}  {r[1]:<{widths[1]}}  {r[2]:<{widths[2]}}  {r[3]}")
    board = cfg["board"]
    if board.get("port") or board.get("vid") is not None:
        try:
            print(f"\n[board] -> {portlib.resolve(board, found)}")
        except Exception as e:  # show why, but listing ports is still a success
            print(f"\n[board] -> {e}")
    return 0
