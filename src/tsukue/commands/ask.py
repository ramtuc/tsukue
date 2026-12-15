"""tsukue ask: hand the digest of a run to Claude (the `claude` CLI) and keep the answer.

What is sent: the verdict, the checks and the last lines of the serial log, all of
them already redacted. Nothing else: no config file, no image, no path on this PC.
`--dry-run` prints exactly what would be sent, without sending it.

Claude gets no tools (--tools ""), so it can only read what is piped in.
Every other tsukue command works without `claude` installed.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from .. import TsukueError, runs

DEFAULT_PROMPT = (
    "The input is the result of an automated test of a microcontroller board and the end of its "
    "serial log. Answer briefly: (1) what happened, in two or three lines, (2) anything that looks "
    "wrong, (3) up to three things to check next. Say clearly when something is a guess."
)


def register(sub) -> None:
    p = sub.add_parser("ask", help="hand a run's digest to Claude (claude -p) and save the answer")
    p.add_argument("question", nargs="?", help="what to ask (default: [claude] prompt, or a built-in one)")
    p.add_argument("--run", default="latest", help="run folder name under runs/ (default: latest test run)")
    p.add_argument("--dry-run", action="store_true", help="print what would be sent, and send nothing")
    p.set_defaults(func=run)


def build_digest(cfg, run_dir: Path) -> str:
    """The text that is sent. It is redacted once more here, whatever the files contain."""
    redactor = cfg.redactor()
    parts = ["# tsukue run digest"]
    result_path = run_dir / "result.json"
    if result_path.is_file():
        result = runs.read_json(result_path)
        parts.append(f"verdict: {result['verdict']}")
        if result.get("reason"):
            parts.append(f"reason: {result['reason']}")
        parts.append("checks:")
        for c in result["checks"]:
            detail = f" -- {c['detail']}" if c.get("detail") else ""
            parts.append(f"- [{'ok' if c['ok'] else 'FAIL'}] {c['name']}{detail}")
    log_path = run_dir / "serial.log"
    if log_path.is_file():
        lines = log_path.read_text(encoding="utf-8").splitlines()
        keep = cfg["claude"]["max_log_lines"]
        parts.append(f"\nserial log (last {min(keep, len(lines))} of {len(lines)} lines):")
        parts += lines[-keep:]
    if len(parts) == 1:
        raise TsukueError(f"nothing to send in {run_dir.name} (no result.json, no serial.log)")
    return redactor.apply("\n".join(parts)) + "\n"


def claude_command(cfg, prompt: str) -> list[str]:
    exe = shutil.which("claude")
    if not exe:
        raise TsukueError("the 'claude' command was not found (the other tsukue commands do not need it)")
    cmd = [exe, "-p", prompt, "--output-format", "json", "--tools", "",
           "--no-session-persistence", "--safe-mode"]
    if cfg["claude"]["model"]:
        cmd += ["--model", cfg["claude"]["model"]]
    return cmd


def ask_about(cfg, run_dir: Path, question: str | None, dry_run: bool, quiet: bool = False) -> int:
    prompt = question or cfg["claude"].get("prompt") or DEFAULT_PROMPT
    digest = build_digest(cfg, run_dir)
    if dry_run:
        print("--- prompt ---")
        print(prompt)
        print("--- stdin (this is everything that would be sent) ---")
        print(digest, end="")
        return 0
    cmd = claude_command(cfg, prompt)
    # An empty working folder: no project files, no project settings for claude to pick up.
    with tempfile.TemporaryDirectory(prefix="tsukue-ask-") as empty:
        try:
            proc = subprocess.run(cmd, input=digest, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", cwd=empty, timeout=cfg["claude"]["timeout_s"])
        except subprocess.TimeoutExpired:
            raise TsukueError(f"claude did not answer within {cfg['claude']['timeout_s']} s") from None
    try:
        reply = json.loads(proc.stdout)
    except json.JSONDecodeError:
        tail = (proc.stderr or proc.stdout).strip().splitlines()[-1:] or ["no output"]
        raise TsukueError(f"claude failed (exit {proc.returncode}): {tail[0]}") from None
    if proc.returncode != 0 or reply.get("is_error"):
        raise TsukueError(f"claude failed (exit {proc.returncode}): {str(reply.get('result', ''))[:200]}")
    answer = str(reply.get("result", "")).strip()
    (run_dir / "claude.md").write_text(answer + "\n", encoding="utf-8", newline="\n")
    runs.write_json(run_dir / "claude.json", {
        "models": sorted((reply.get("modelUsage") or {}).keys()),
        "cost_usd": reply.get("total_cost_usd"),
        "duration_ms": reply.get("duration_ms"),
        "prompt": prompt,
        "sent_chars": len(digest),
    })
    if not quiet:
        print(answer)
        print(f"\ntsukue: answer saved -> {cfg.show(run_dir / 'claude.md')}")
    return 0


def run(args, cfg) -> int:
    if args.run == "latest":
        run_dir = runs.latest_with(cfg.runs_dir, "result.json", "serial.log")
        if run_dir is None:
            raise TsukueError("no run with a log yet (run 'tsukue test' or 'tsukue monitor' first)")
    else:
        run_dir = runs.find_run(cfg.runs_dir, args.run)
    return ask_about(cfg, run_dir, args.question, args.dry_run)
