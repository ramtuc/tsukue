"""One folder per run: runs/<time>-<label>/ holds the logs and result.json."""
from __future__ import annotations

import datetime
import json
from pathlib import Path

from . import TsukueError

LATEST = "latest.txt"


def now_iso() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def new_run(runs_dir: Path, label: str) -> Path:
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    run = runs_dir / f"{stamp}-{label}"
    n = 1
    while run.exists():  # two runs within the same second
        n += 1
        run = runs_dir / f"{stamp}-{label}-{n}"
    run.mkdir(parents=True)
    (runs_dir / LATEST).write_text(run.name + "\n", encoding="utf-8")
    return run


def find_run(runs_dir: Path, name: str = "latest") -> Path:
    if name == "latest":
        pointer = runs_dir / LATEST
        if not pointer.is_file():
            raise TsukueError(f"no run yet under {runs_dir.name}/ (run 'tsukue test' first)")
        name = pointer.read_text(encoding="utf-8").strip()
    run = runs_dir / name
    if not run.is_dir():
        raise TsukueError(f"run not found: {name}")
    return run


def latest_with(runs_dir: Path, *filenames: str) -> Path | None:
    """The newest run folder that holds at least one of the given files."""
    if not runs_dir.is_dir():
        return None
    for run in sorted((p for p in runs_dir.iterdir() if p.is_dir()), reverse=True):
        if any((run / name).is_file() for name in filenames):
            return run
    return None


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))
