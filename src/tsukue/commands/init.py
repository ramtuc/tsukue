"""tsukue init: write a starting tsukue.toml and .vscode/tasks.json into the current folder."""
from __future__ import annotations

from importlib import resources
from pathlib import Path

from ..config import CONFIG_NAME

FILES = (("tsukue.toml", CONFIG_NAME), ("tasks.json", ".vscode/tasks.json"))


def register(sub) -> None:
    p = sub.add_parser("init", help="write tsukue.toml and .vscode/tasks.json into the current folder")
    p.add_argument("--force", action="store_true", help="overwrite files that already exist")
    p.set_defaults(func=run)


def run(args, cfg) -> int:
    templates = resources.files("tsukue") / "templates"
    for template, target in FILES:
        dst = Path.cwd() / target
        if dst.exists() and not args.force:
            print(f"keep   {target} (already there; --force to overwrite)")
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text((templates / template).read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
        print(f"wrote  {target}")
    print("next: edit tsukue.toml ([project] and [board]), then try 'tsukue ports' and 'tsukue run'")
    return 0
