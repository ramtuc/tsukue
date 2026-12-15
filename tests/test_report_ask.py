"""Nothing private may reach the report or the text handed to Claude,
even when a file in the run folder was not written by tsukue."""
import argparse

from tsukue import runs
from tsukue.commands import ask, report
from tsukue.config import load_config

SECRETS = ("192.168.77.5", "24:6f:28:01:02:03", "garage-ap", "someone@example.com", "hanako")

RAW_LOG = """07:00:00.001 I (512) wifi: connecting to ssid: garage-ap
07:00:00.900 I (1412) esp_netif_handlers: sta ip: 192.168.77.5, mask: 255.255.255.0, gw: 192.168.77.1
07:00:00.901 I (1413) app: mac 24:6f:28:01:02:03 owner someone@example.com
07:00:00.902 I (1414) app: built in C:\\Users\\hanako\\fw\\build
07:00:01.000 SELFTEST net FAIL no reply from 192.168.77.1
"""


def make_run(tmp_path):
    (tmp_path / "tsukue.toml").write_text('[test]\nexpect = ["x"]\n[redact]\nwords = ["garage-ap"]\n',
                                          encoding="utf-8")
    cfg = load_config(cwd=tmp_path)
    run = runs.new_run(cfg.runs_dir, "test")
    (run / "serial.log").write_text(RAW_LOG, encoding="utf-8")
    runs.write_json(run / "result.json", {
        "tool": "tsukue", "version": "0", "command": "test", "started": "2026-01-01T07:00:00",
        "verdict": "FAIL", "reason": "a fail pattern was seen", "seconds": 1.0, "run": run.name,
        "checks": [{"name": "serial: no /SELFTEST \\w+ FAIL/", "ok": False,
                    "detail": "07:00:01.000 SELFTEST net FAIL no reply from 192.168.77.1"}],
    })
    return cfg, run


def test_digest_for_claude_is_redacted(tmp_path):
    cfg, run = make_run(tmp_path)
    digest = ask.build_digest(cfg, run)
    assert not any(s in digest for s in SECRETS)
    assert "verdict: FAIL" in digest and "SELFTEST net FAIL no reply from <ip>" in digest
    assert str(tmp_path) not in digest  # no path of this PC


def test_dry_run_prints_and_sends_nothing(tmp_path, capsys, monkeypatch):
    cfg, run = make_run(tmp_path)
    monkeypatch.setattr(ask.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("sent")))
    assert ask.ask_about(cfg, run, question="why?", dry_run=True) == 0
    out = capsys.readouterr().out
    assert "why?" in out and "# tsukue run digest" in out
    assert not (run / "claude.md").exists()


def test_claude_gets_no_tools_and_no_session(tmp_path, monkeypatch):
    cfg, _ = make_run(tmp_path)
    monkeypatch.setattr(ask.shutil, "which", lambda name: "claude")
    cmd = ask.claude_command(cfg, "q")
    assert cmd[:3] == ["claude", "-p", "q"]
    assert cmd[cmd.index("--tools") + 1] == ""
    assert "--no-session-persistence" in cmd and "--model" not in cmd


def test_report_pages_are_redacted(tmp_path):
    cfg, run = make_run(tmp_path)
    (run / "claude.md").write_text("ip 192.168.77.5 を確認\n", encoding="utf-8")
    assert report.run(argparse.Namespace(out=None), cfg) == 0
    for name in ("report.html", "report.md"):
        page = (cfg.runs_dir / name).read_text(encoding="utf-8")
        assert not any(s in page for s in SECRETS), name
        assert "FAIL" in page
    html_page = (cfg.runs_dir / "report.html").read_text(encoding="utf-8")
    assert "&lt;ip&gt;" in html_page  # shown as text, not swallowed as a tag
