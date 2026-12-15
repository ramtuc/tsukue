"""Build systems that tsukue can drive."""
from __future__ import annotations

from .. import TsukueError


def get_backend(kind: str):
    if kind == "esp-idf":
        from . import espidf

        return espidf
    raise TsukueError(f"[project] kind = \"{kind}\" is not supported (supported: esp-idf)")
