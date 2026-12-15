"""Load tsukue.toml (plus tsukue.local.toml) and resolve paths against it.

tsukue.toml       - what the project needs (safe to share)
tsukue.local.toml - what only this PC knows: serial numbers, words to hide,
                    tool locations (keep it out of git)
"""
from __future__ import annotations

import copy
import os
import re
import tomllib
from pathlib import Path

from . import TsukueError
from .redact import BUILTIN, Redactor

CONFIG_NAME = "tsukue.toml"
LOCAL_NAME = "tsukue.local.toml"

DEFAULTS: dict = {
    "project": {"kind": "esp-idf", "dir": ".", "target": "", "build_dir": "build", "idf_args": []},
    "board": {"vid": None, "pid": None, "serial": "", "port": "", "baud": 115200, "reset": "rts"},
    "monitor": {"seconds": 10},
    "test": {"timeout_s": 15, "settle_s": 1.0, "expect": [], "fail": []},
    "scope": {"driver": "owon-vds", "host": "127.0.0.1", "port": 5188, "timeout_s": 5, "check": []},
    "spice": {"exe": "", "netlist": "", "sweep": {}, "keep_raw": False},
    "photo": {"max_px": 1600, "quality": 85},
    "redact": {"builtin": list(BUILTIN), "words": []},
    "claude": {"model": "", "max_log_lines": 200, "timeout_s": 180},
    "runs": {"dir": "runs"},
}


def deep_merge(base: dict, over: dict) -> dict:
    """Return base updated by over; nested tables are merged, the rest replaced."""
    out = copy.deepcopy(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def find_config(start: Path) -> Path | None:
    """Look for tsukue.toml in start and its parents."""
    for folder in (start, *start.parents):
        candidate = folder / CONFIG_NAME
        if candidate.is_file():
            return candidate
    return None


def _read(path: Path) -> dict:
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise TsukueError(f"{path.name}: {e}") from e


class Config:
    def __init__(self, data: dict, root: Path, path: Path | None):
        self.data = data
        self.root = root  # folder of tsukue.toml (or the current folder when there is none)
        self.path = path

    def __getitem__(self, section: str) -> dict:
        return self.data[section]

    def resolve(self, value: str) -> Path:
        """A path written in the config is relative to the config file."""
        p = Path(value)
        return p if p.is_absolute() else (self.root / p).resolve()

    @property
    def runs_dir(self) -> Path:
        return self.resolve(self.data["runs"]["dir"])

    @property
    def project_dir(self) -> Path:
        return self.resolve(self.data["project"]["dir"])

    def show(self, path: Path) -> str:
        """A path for messages: relative to the config (or to where the command was started)
        when possible, never the full home path."""
        full = path.resolve()
        for base in (self.root.resolve(), Path.cwd().resolve()):
            try:
                return full.relative_to(base).as_posix()
            except ValueError:
                continue
        return self.redactor().apply(str(path))

    def shorten(self, text: str) -> str:
        """Turn full paths below the config's folder into relative ones.

        Build tools print full paths. Relative ones are shorter, say nothing about
        this PC, and an editor can still open them from the project folder.
        """
        root = self.root.resolve()
        for form in {root.as_posix() + "/", str(root) + os.sep}:
            text = re.sub(re.escape(form), "", text, flags=re.IGNORECASE if os.name == "nt" else 0)
        return text

    def redactor(self) -> Redactor:
        r = self.data["redact"]
        try:
            return Redactor(builtin=r["builtin"], words=r["words"])
        except ValueError as e:
            raise TsukueError(f"[redact] builtin: {e}") from None


def load_config(explicit: str | None = None, cwd: Path | None = None) -> Config:
    cwd = cwd or Path.cwd()
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise TsukueError(f"config file not found: {explicit}")
    else:
        path = find_config(cwd)
    data = copy.deepcopy(DEFAULTS)
    if path is None:
        return Config(data, cwd, None)
    path = path.resolve()
    data = deep_merge(data, _read(path))
    local = path.with_name(LOCAL_NAME)
    if local.is_file():
        data = deep_merge(data, _read(local))
    unknown = sorted(set(data["redact"]["builtin"]) - set(BUILTIN))
    if unknown:
        # Found here, not when a log is written: a mistyped rule would leave things unhidden.
        raise TsukueError(f"[redact] builtin: unknown redact rule: {', '.join(unknown)} "
                          f"(known: {', '.join(BUILTIN)})")
    return Config(data, path.parent, path)
