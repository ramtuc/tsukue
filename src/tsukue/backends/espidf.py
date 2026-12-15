"""ESP-IDF: call idf.py.

Three ways to reach idf.py, tried in this order:
  1. `idf.py` is on PATH (an activated ESP-IDF shell on Linux / macOS)
  2. IDF_PATH is set (an activated ESP-IDF shell on Windows): python $IDF_PATH/tools/idf.py
  3. ESP-IDF Installation Manager: eim run "idf.py ..."

Things this module takes care of so that the caller does not have to:
  - When the variable MSYSTEM is set (Git Bash sets it), idf.py only prints a
    warning and exits with 0 without doing anything, so the variable is removed
    from the child's environment.
  - `eim run` returns 0 even when idf.py failed, so the real exit code is printed
    by the shell that eim starts and picked up here.
  - Output is read through a pipe and passed on line by line.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .. import TsukueError

EIM_DEFAULT = Path(r"C:\Program Files\eim\eim.exe")
RC_MARK = "TSUKUE_RC="
_PLAIN = re.compile(r"[A-Za-z0-9_./:=+\\-]+")


def find_eim() -> str | None:
    found = shutil.which("eim")
    if found:
        return found
    return str(EIM_DEFAULT) if EIM_DEFAULT.is_file() else None


def find_idf() -> tuple[str, list[str]]:
    """Return (how, base command). how is 'path', 'idf_path' or 'eim'."""
    direct = shutil.which("idf.py")
    if direct and sys.platform != "win32":
        return "path", [direct]
    idf_path = os.environ.get("IDF_PATH", "")
    if idf_path and (Path(idf_path) / "tools" / "idf.py").is_file():
        return "idf_path", ["python", str(Path(idf_path) / "tools" / "idf.py")]
    eim = find_eim()
    if eim:
        return "eim", [eim, "run"]
    raise TsukueError("idf.py not found: activate ESP-IDF, or install the ESP-IDF Installation Manager (eim)")


def _ps_quote(arg: str) -> str:
    """Quote one argument for the PowerShell that `eim run` starts."""
    if _PLAIN.fullmatch(arg):
        return arg
    return "'" + arg.replace("'", "''") + "'"


def idf_args(cfg, actions: list[str], port: str | None = None) -> list[str]:
    project = cfg["project"]
    folder = cfg.project_dir
    args = ["-C", folder.as_posix(), "-B", (folder / project["build_dir"]).as_posix()]
    if project["target"]:
        args += ["-D", f"IDF_TARGET={project['target']}"]
    # {project} in idf_args stands for the project folder, so the config needs no absolute path.
    args += [str(a).replace("{project}", folder.as_posix()) for a in project["idf_args"]]
    if port:
        args += ["-p", port.replace("\\", "/")]
    return args + list(actions)


def run(cfg, actions: list[str], port: str | None = None, out=print) -> int:
    """Run `idf.py <actions>` for the project. Every output line goes to out()."""
    if not (cfg.project_dir / "CMakeLists.txt").is_file():
        raise TsukueError(f"no CMakeLists.txt in {cfg.project_dir} (check [project] dir)")
    how, base = find_idf()
    args = idf_args(cfg, actions, port)
    if how == "eim":
        line = "idf.py " + " ".join(_ps_quote(a) for a in args)
        cmd = base + [f"{line}; echo {RC_MARK}$LASTEXITCODE"]
    else:
        cmd = base + args
    env = {k: v for k, v in os.environ.items() if k.upper() != "MSYSTEM"}
    out("$ idf.py " + " ".join(args))
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
                            text=True, encoding="utf-8", errors="replace")
    marked = None
    assert proc.stdout is not None
    for raw in proc.stdout:
        text = raw.rstrip("\r\n")
        if text.startswith(RC_MARK):
            tail = text[len(RC_MARK):].strip()
            marked = int(tail) if tail.lstrip("-").isdigit() else 1
            continue
        out(text)
    rc = proc.wait()
    if how == "eim":
        # No mark means the shell never got as far as running idf.py.
        return marked if marked is not None else (rc or 1)
    return rc


def build(cfg, out=print) -> int:
    return run(cfg, ["build"], out=out)


def flash(cfg, port: str, out=print, build_first: bool = False) -> int:
    return run(cfg, (["build"] if build_first else []) + ["flash"], port=port, out=out)
