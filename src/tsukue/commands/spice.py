"""tsukue spice: run a netlist in LTspice batch mode for every case of a sweep.

For each combination in [spice.sweep], the `.param NAME=...` lines of the netlist
are rewritten, LTspice runs it with -b, and the `.meas` results are read from the
.log file. All cases end up in one table (spice.csv, spice.json).
"""
from __future__ import annotations

import csv
import itertools
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .. import TsukueError, runs

_MEAS = re.compile(r"^(\w+):\s+.*?=\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)")
_FAILED = re.compile(r"^Measurement \"(\w+)\" FAIL'ed")
_MEAS_DECL = re.compile(r"(?im)^\s*\.meas(?:ure)?\s+(?:(?:ac|dc|op|tran|tf|noise)\s+)?(\w+)")


def register(sub) -> None:
    p = sub.add_parser("spice", help="run an LTspice netlist in batch for every case of [spice.sweep]")
    p.add_argument("--netlist", help="netlist file (default: [spice] netlist)")
    p.add_argument("--timeout", type=float, default=300, help="seconds allowed for one case (default 300)")
    p.set_defaults(func=run)


def find_ltspice(configured: str = "") -> Path:
    candidates = []
    if configured:
        candidates.append(Path(configured))
    on_path = shutil.which("LTspice")
    if on_path:
        candidates.append(Path(on_path))
    for var, tail in (("LOCALAPPDATA", r"Programs\ADI\LTspice\LTspice.exe"),
                      ("ProgramFiles", r"ADI\LTspice\LTspice.exe"),
                      ("ProgramFiles", r"LTC\LTspiceXVII\XVIIx64.exe")):
        base = os.environ.get(var)
        if base:
            candidates.append(Path(base) / tail)
    for c in candidates:
        if c.is_file():
            return c
    raise TsukueError("LTspice not found: install it, or set [spice] exe in tsukue.local.toml")


def set_params(netlist: str, params: dict[str, str]) -> str:
    """Rewrite `.param NAME=value` lines. Every name must already be in the netlist."""
    for name, value in params.items():
        pattern = re.compile(rf"(?im)^(\s*\.param\s+{re.escape(name)}\s*=\s*)(\S+)")
        netlist, count = pattern.subn(lambda m: m.group(1) + str(value), netlist)
        if count == 0:
            raise TsukueError(f"the netlist has no line '.param {name}=...'")
    return netlist


def meas_names(netlist: str) -> set[str]:
    """The names that the netlist's .meas statements define (lower case)."""
    return {name.lower() for name in _MEAS_DECL.findall(netlist)}


def parse_log(text: str, names: set[str] | None = None) -> dict[str, float | None]:
    """Read the .meas results of an LTspice .log ('name: EXPR=value ...').

    With `names`, only those are read: other lines of the log can look the same
    ('Warning: ... FROM=2 ...').
    """
    out: dict[str, float | None] = {}
    for line in text.splitlines():
        line = line.strip()
        failed = _FAILED.match(line)
        if failed:
            out[failed.group(1)] = None
            continue
        m = _MEAS.match(line)
        if m and (names is None or m.group(1).lower() in names):
            out[m.group(1)] = float(m.group(2))
    return out


def read_log(path: Path) -> str:
    data = path.read_bytes()
    if data[:2] == b"\xff\xfe" or data[1:2] == b"\x00":  # older LTspice wrote UTF-16
        return data.decode("utf-16", "replace")
    return data.decode("utf-8", "replace")


def is_binary(data: bytes) -> bool:
    """True for the binary files LTspice writes (.db, .wav, the state file of .savestate).

    Told by the content: the name of a state file is free. There is no path in them,
    and writing them back as text would break them.
    """
    utf16 = data[:2] == b"\xff\xfe" or data[1:2] == b"\x00"  # older LTspice wrote text as UTF-16
    return not utf16 and (b"\x00" in data or b"<Binary File>" in data[:20])


def run_ltspice(exe: Path, deck: Path, timeout: float) -> None:
    """Run one case. LTspice has ended when this returns or raises (timeout, Ctrl+C)."""
    end = time.monotonic() + timeout
    proc = subprocess.Popen([str(exe), "-b", deck.name], cwd=deck.parent)
    try:
        while proc.poll() is None:
            if time.monotonic() > end:
                raise TsukueError(f"LTspice did not finish within {timeout:g} s ({deck.parent.name})")
            time.sleep(0.05)  # short waits: on Windows, Ctrl+C does not interrupt one long wait
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()  # its files are closed only after it has ended


def tidy_outputs(cfg, deck: Path, keep_raw: bool) -> str | None:
    """Make the files of one case safe to keep. Returns the log text, or None if there is no log.

    Called after LTspice has ended, however it ended (also after a timeout or Ctrl+C).

    - The copy of the netlist: one exported from a schematic names the schematic
      and the library files by their full path. LTspice needed those to run; the
      copy that stays in runs/ is rewritten with relative paths and the usual redaction.
    - The .log and every other text file (the one of .savebias, for example), which
      LTspice writes with the full path of the netlist: the same. Binary files are
      left as they are.
    - The waveform files (.raw, .op.raw) carry the path in a binary header, so they
      are removed unless [spice] keep_raw is set.
    """
    redactor = cfg.redactor()
    texts: dict[Path, str] = {}
    for f in sorted(deck.parent.iterdir()):
        try:  # file by file: one that cannot be written must not keep the others as they are
            if f.suffix.lower() == ".raw":
                if not keep_raw:
                    f.unlink()
            elif f.is_file() and not is_binary(f.read_bytes()):
                texts[f] = redactor.apply(cfg.shorten(read_log(f).replace("\r\n", "\n")))
                f.write_text(texts[f], encoding="utf-8", newline="\n")
        except OSError as e:
            print(f"tsukue: warning: could not tidy {cfg.show(f)} ({type(e).__name__}); "
                  "it may carry the full path of this PC", file=sys.stderr)
    return texts.get(deck.with_suffix(".log"))


def cases(sweep: dict) -> list[dict[str, str]]:
    if not sweep:
        return [{}]
    names = list(sweep)
    return [dict(zip(names, combo)) for combo in itertools.product(*(sweep[n] for n in names))]


def run(args, cfg) -> int:
    spice = cfg["spice"]
    netlist_path = Path(args.netlist) if args.netlist else None
    if netlist_path is None:
        if not spice["netlist"]:
            raise TsukueError("no netlist: set [spice] netlist in tsukue.toml or pass --netlist")
        netlist_path = cfg.resolve(spice["netlist"])
    if not netlist_path.is_file():
        raise TsukueError(f"netlist not found: {cfg.show(netlist_path)}")
    exe = find_ltspice(spice["exe"])
    source = netlist_path.read_text(encoding="utf-8")
    names = meas_names(source)
    # Check the sweep names before anything is written, so a typo leaves no half-made run.
    for params in cases(spice["sweep"]):
        set_params(source, params)
    run_dir = runs.new_run(cfg.runs_dir, "spice")
    rows = []
    bad = False
    for index, params in enumerate(cases(spice["sweep"]), 1):
        label = "_".join(f"{k}-{v}" for k, v in params.items()) or "case"
        case_dir = run_dir / f"{index:02d}_{re.sub(r'[^A-Za-z0-9._-]', '', label)}"
        case_dir.mkdir()
        deck = case_dir / netlist_path.name
        deck.write_text(set_params(source, params), encoding="utf-8", newline="\n")
        log_text = None
        try:
            run_ltspice(exe, deck, args.timeout)
        finally:
            # Also after a timeout or Ctrl+C: what stays in runs/ is tidied.
            log_text = tidy_outputs(cfg, deck, spice["keep_raw"])
        if log_text is None:
            raise TsukueError(f"LTspice wrote no log for {label}")
        measures = parse_log(log_text, names)
        # A case with no result, or with a failed .meas, makes the whole command fail.
        bad = bad or not measures or any(v is None for v in measures.values())
        rows.append({"case": index, **params, **measures})
        shown = "  ".join(f"{k}={'FAILED' if v is None else format(v, '.6g')}" for k, v in measures.items())
        print(f"[{index}] {label}: {shown or 'no .meas result'}", flush=True)

    columns = list(dict.fromkeys(key for row in rows for key in row))
    with open(run_dir / "spice.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    runs.write_json(run_dir / "spice.json", {"netlist": netlist_path.name, "columns": columns, "rows": rows})
    if spice["keep_raw"]:
        print("tsukue: note: the kept .raw files carry the full path of this PC in their header")
    print(f"tsukue: {len(rows)} cases -> {cfg.show(run_dir / 'spice.csv')}")
    return 1 if bad else 0
