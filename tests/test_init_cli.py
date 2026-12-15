"""`tsukue init` in an empty folder, what the package ships, and the exit codes of the CLI."""
import shutil
import subprocess
from importlib import resources
from pathlib import Path

import pytest

from tsukue import TsukueError, cli
from tsukue.commands import ports as ports_command
from tsukue.config import load_config

REPO = Path(__file__).resolve().parents[1]


def test_init_writes_both_files_into_an_empty_folder(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["init"]) == 0
    assert (tmp_path / "tsukue.toml").is_file() and (tmp_path / ".vscode" / "tasks.json").is_file()
    cfg = load_config(cwd=tmp_path)                 # the starter file is a valid config
    assert cfg["project"]["kind"] == "esp-idf" and cfg["test"]["expect"]

    (tmp_path / "tsukue.toml").write_text("# mine\n", encoding="utf-8")
    assert cli.main(["init"]) == 0                  # existing files are kept ...
    assert (tmp_path / "tsukue.toml").read_text(encoding="utf-8") == "# mine\n"
    assert cli.main(["init", "--force"]) == 0       # ... unless asked
    assert "[project]" in (tmp_path / "tsukue.toml").read_text(encoding="utf-8")
    assert "wrote  tsukue.toml" in capsys.readouterr().out


def test_every_template_is_in_the_package_and_in_git():
    names = {f.name for f in (resources.files("tsukue") / "templates").iterdir()}
    assert {"tsukue.toml", "tasks.json"} <= names
    # A .gitignore line once kept the starter tsukue.toml out of the repository, and nothing
    # noticed: the file was still there on the PC where the tests ran. So ask git as well.
    if not shutil.which("git") or not (REPO / ".git").exists():
        pytest.skip("not a git checkout")
    ignored = subprocess.run(["git", "status", "--porcelain", "--ignored", "--", "src/tsukue"],
                             cwd=REPO, capture_output=True, text=True, check=True).stdout
    left_out = [line for line in ignored.splitlines()
                if line.startswith("!!") and "__pycache__" not in line and ".egg-info" not in line]
    assert left_out == []


def test_unexpected_error_is_not_reported_as_a_fail(monkeypatch, capsys):
    def boom(args, cfg):
        raise RuntimeError("something nobody thought of")

    monkeypatch.setattr(ports_command, "run", boom)
    monkeypatch.delenv("TSUKUE_DEBUG", raising=False)
    assert cli.main(["ports"]) == 2                 # 1 would mean "the thing checked is not OK"
    assert "unexpected RuntimeError" in capsys.readouterr().err


def test_unknown_redact_rule_is_a_usage_error(tmp_path):
    (tmp_path / "tsukue.toml").write_text('[redact]\nbuiltin = ["wify"]\n', encoding="utf-8")
    # Whatever the command: a mistyped rule must not go unnoticed until a log is written.
    with pytest.raises(TsukueError, match="unknown redact rule: wify"):
        load_config(cwd=tmp_path)


def test_init_says_what_gitignore_lacks(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["init"]) == 0
    out = capsys.readouterr().out
    assert "add to .gitignore:  runs/  tsukue.local.toml" in out
    assert not (tmp_path / ".gitignore").exists()            # init only tells; it does not write it

    (tmp_path / ".gitignore").write_text("build/\n/runs/\n", encoding="utf-8")
    assert cli.main(["init"]) == 0
    out = capsys.readouterr().out
    assert "add to .gitignore:  tsukue.local.toml" in out and "runs/" not in out.split("add to .gitignore:")[1]

    (tmp_path / ".gitignore").write_text("runs/\ntsukue.local.toml\n", encoding="utf-8")
    assert cli.main(["init"]) == 0
    assert ".gitignore" not in capsys.readouterr().out
