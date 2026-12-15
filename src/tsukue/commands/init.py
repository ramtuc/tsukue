"""tsukue init: write a starting tsukue.toml and .vscode/tasks.json into the current folder."""
from __future__ import annotations

from importlib import resources
from pathlib import Path

from ..config import CONFIG_NAME

FILES = (("tsukue.toml", CONFIG_NAME), ("tasks.json", ".vscode/tasks.json"))
# What a project's .gitignore needs: the results, and the settings of this PC only.
IGNORE = ("runs/", "tsukue.local.toml")


def missing_ignores(folder: Path) -> list[str]:
    """The lines of IGNORE that the .gitignore of `folder` does not have yet."""
    path = folder / ".gitignore"
    have: set[str] = set()
    if path.is_file():
        have = {line.strip().strip("/") for line in path.read_text(encoding="utf-8", errors="replace").splitlines()}
    return [name for name in IGNORE if name.strip("/") not in have]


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
    missing = missing_ignores(Path.cwd())
    if missing:
        # init does not touch .gitignore itself; it only says what is not there yet.
        print(f"      if this folder is in git, add to .gitignore:  {'  '.join(missing)}")
    return 0
