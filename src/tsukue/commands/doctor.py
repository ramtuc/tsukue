"""tsukue doctor: which tools are on this PC, and which versions."""
from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import sys

from ..backends import espidf
from . import spice


def register(sub) -> None:
    p = sub.add_parser("doctor", help="show which tools tsukue can find on this PC, with versions")
    p.add_argument("--md", action="store_true", help="print a Markdown table (to paste into a report)")
    p.set_defaults(func=run)


def _first_line(cmd: list[str], timeout: float = 30, pick: str | None = None) -> str | None:
    """Run a command and return its first output line (or the first line that matches pick)."""
    env = {k: v for k, v in os.environ.items() if k.upper() != "MSYSTEM"}
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, env=env, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = [ln.strip() for ln in (proc.stdout + "\n" + proc.stderr).splitlines() if ln.strip()]
    if pick:
        lines = [ln for ln in lines if re.search(pick, ln)]
    return lines[0] if lines else None


def _tool(name: str, args: list[str], pick: str | None = None) -> tuple[str, str]:
    exe = shutil.which(name)
    if not exe:
        return "missing", "not on PATH"
    return "ok", _first_line([exe] + args, pick=pick) or "found (no version output)"


def checks(cfg) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = [("Python", "ok", sys.version.split()[0])]
    for label, module, attr in (("pyserial", "serial", "__version__"), ("Pillow", "PIL", "__version__")):
        try:
            rows.append((label, "ok", getattr(__import__(module), attr)))
        except ImportError:
            rows.append((label, "missing", "pip install tsukue brings it in"))
    rows.append(("VS Code", *_tool("code", ["--version"])))

    eim = espidf.find_eim()
    if eim:
        rows.append(("eim (ESP-IDF Installation Manager)", "ok", _first_line([eim, "--version"]) or "found"))
        selected = _first_line([eim, "list"], pick=r"\(selected\)")
        rows.append(("ESP-IDF", "ok" if selected else "missing",
                     re.sub(r"^-\s*|\s*\[.*$", "", selected) if selected else "no version selected in eim"))
    elif os.environ.get("IDF_PATH"):
        rows.append(("ESP-IDF", "ok", "IDF_PATH is set (activated shell)"))
    else:
        rows.append(("ESP-IDF", "missing", "no eim, no IDF_PATH"))

    rows.append(("west (Zephyr)", *_tool("west", ["--version"])))
    rows.append(("arduino-cli", *_tool("arduino-cli", ["version"])))
    try:
        exe = spice.find_ltspice(cfg["spice"]["exe"])
        rows.append(("LTspice", "ok", _first_line([str(exe), "-version"]) or "found"))
    except Exception:
        rows.append(("LTspice", "missing", "not in the usual places; set [spice] exe"))
    rows.append(("claude (Claude Code)", *_tool("claude", ["--version"])))

    scope = cfg["scope"]
    try:
        with socket.create_connection((scope["host"], scope["port"]), timeout=1.0):
            rows.append(("scope software", "ok", f"listening on port {scope['port']}"))
    except OSError:
        rows.append(("scope software", "missing", f"nothing on port {scope['port']} (start the PC software)"))
    return rows


def run(args, cfg) -> int:
    redactor = cfg.redactor()
    rows = [(name, status, redactor.apply(detail)) for name, status, detail in checks(cfg)]
    if args.md:
        print("| tool | status | version / note |")
        print("| --- | --- | --- |")
        for name, status, detail in rows:
            print(f"| {name} | {status} | {detail} |")
    else:
        width = max(len(name) for name, _, _ in rows)
        for name, status, detail in rows:
            print(f"{name:<{width}}  {status:<7}  {detail}")
    return 0
