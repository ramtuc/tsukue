"""tsukue report: put the latest results on one page (report.md and report.html).

It collects the newest test run, the newest spice run and the newest scope run
under runs/. The page is a plain file: no server, nothing to install to read it.
"""
from __future__ import annotations

import html
from pathlib import Path

from .. import TsukueError, __version__, runs

LOG_TAIL = 30

CSS = """
body { font-family: system-ui, sans-serif; max-width: 60rem; margin: 2rem auto; padding: 0 1rem; color: #222; }
h1 { font-size: 1.4rem; } h2 { font-size: 1.1rem; margin-top: 2rem; border-bottom: 1px solid #ccc; }
.verdict { display: inline-block; padding: .3rem 1rem; border-radius: .3rem; color: #fff; font-weight: bold; }
.PASS { background: #1a7f37; } .FAIL { background: #c62828; }
table { border-collapse: collapse; } th, td { border: 1px solid #ccc; padding: .25rem .6rem; text-align: left; }
th { background: #f2f2f2; } td.num { text-align: right; font-variant-numeric: tabular-nums; }
pre { background: #f6f6f6; padding: .8rem; overflow-x: auto; font-size: .85rem;
      font-family: Consolas, "Cascadia Mono", Menlo, "DejaVu Sans Mono", monospace; }
img { max-width: 100%; border: 1px solid #ccc; } .ok { color: #1a7f37; } .ng { color: #c62828; font-weight: bold; }
small { color: #666; }
"""


def register(sub) -> None:
    p = sub.add_parser("report", help="put the latest test / spice / scope results on one HTML page")
    p.add_argument("--out", help="output folder (default: the runs folder)")
    p.set_defaults(func=run)


def _fmt(value) -> str:
    if value is None:
        return "FAILED"
    if isinstance(value, float):
        return format(value, ".6g")
    return str(value)


def _redact_tree(value, redactor):
    """Redact every string inside lists and dicts (the files should be clean already; do it again)."""
    if isinstance(value, str):
        return redactor.apply(value)
    if isinstance(value, list):
        return [_redact_tree(v, redactor) for v in value]
    if isinstance(value, dict):
        return {k: _redact_tree(v, redactor) for k, v in value.items()}
    return value


def gather(cfg) -> dict:
    rd = cfg.runs_dir
    redactor = cfg.redactor()
    data: dict = {"test": None, "spice": None, "scope": None}
    test_run = runs.latest_with(rd, "result.json")
    if test_run:
        result = _redact_tree(runs.read_json(test_run / "result.json"), redactor)
        data["test"] = {"run": test_run, "result": result, "log": [], "claude": ""}
        if (test_run / "serial.log").is_file():
            text = redactor.apply((test_run / "serial.log").read_text(encoding="utf-8"))
            data["test"]["log"] = text.splitlines()
        if (test_run / "claude.md").is_file():
            data["test"]["claude"] = redactor.apply((test_run / "claude.md").read_text(encoding="utf-8").strip())
    spice_run = runs.latest_with(rd, "spice.json")
    if spice_run:
        data["spice"] = {"run": spice_run, **_redact_tree(runs.read_json(spice_run / "spice.json"), redactor)}
    scope_run = None
    if rd.is_dir():
        for folder in sorted((p for p in rd.iterdir() if p.is_dir()), reverse=True):
            images = sorted(folder.glob("scope_ch*.png"))
            if images:
                scope_run = {"run": folder, "images": images}
                break
    data["scope"] = scope_run
    return data


def to_markdown(data: dict, stamp: str) -> str:
    out = [f"# tsukue report ({stamp})", ""]
    test = data["test"]
    if test:
        r = test["result"]
        out += [f"## Test: {r['verdict']}", "", f"- run: `{r['run']}` ({r['started']}, {r['seconds']} s)"]
        if r.get("reason"):
            out.append(f"- reason: {r['reason']}")
        out += ["", "| check | result | detail |", "| --- | --- | --- |"]
        for c in r["checks"]:
            detail = str(c.get("detail", "")).replace("|", "\\|")
            out.append(f"| {c['name'].replace('|', chr(92) + '|')} | {'ok' if c['ok'] else 'FAIL'} | {detail} |")
        if test["log"]:
            out += ["", f"### Serial log (last {min(LOG_TAIL, len(test['log']))} lines)", "", "```text"]
            out += test["log"][-LOG_TAIL:] + ["```"]
        if test["claude"]:
            out += ["", "### Note from Claude", "", test["claude"]]
    spice = data["spice"]
    if spice:
        cols = spice["columns"]
        out += ["", f"## SPICE: {spice['netlist']}", "", "| " + " | ".join(cols) + " |",
                "| " + " | ".join("---" for _ in cols) + " |"]
        out += ["| " + " | ".join(_fmt(row.get(c, "")) for c in cols) + " |" for row in spice["rows"]]
    scope = data["scope"]
    if scope:
        out += ["", "## Scope", ""] + [f"![{img.name}]({scope['run'].name}/{img.name})" for img in scope["images"]]
    return "\n".join(out) + "\n"


def to_html(data: dict, stamp: str) -> str:
    e = html.escape
    out = ["<!doctype html>", '<html lang="en"><head><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width, initial-scale=1">',
           f"<title>tsukue report {e(stamp)}</title><style>{CSS}</style></head><body>",
           f"<h1>tsukue report <small>{e(stamp)}</small></h1>"]
    test = data["test"]
    if test:
        r = test["result"]
        out.append(f'<h2>Test</h2><p><span class="verdict {e(r["verdict"])}">{e(r["verdict"])}</span> '
                   f'<small>{e(r["run"])} &middot; {e(r["started"])} &middot; {r["seconds"]} s</small></p>')
        if r.get("reason"):
            out.append(f"<p>Reason: {e(r['reason'])}</p>")
        out.append("<table><tr><th>check</th><th>result</th><th>detail</th></tr>")
        for c in r["checks"]:
            mark = '<span class="ok">ok</span>' if c["ok"] else '<span class="ng">FAIL</span>'
            out.append(f"<tr><td>{e(c['name'])}</td><td>{mark}</td><td>{e(str(c.get('detail', '')))}</td></tr>")
        out.append("</table>")
        if test["log"]:
            tail = test["log"][-LOG_TAIL:]
            out.append(f"<h2>Serial log <small>last {len(tail)} of {len(test['log'])} lines</small></h2>")
            out.append("<pre>" + e("\n".join(tail)) + "</pre>")
        if test["claude"]:
            out.append("<h2>Note from Claude</h2><pre>" + e(test["claude"]) + "</pre>")
    spice = data["spice"]
    if spice:
        cols = spice["columns"]
        out.append(f"<h2>SPICE <small>{e(spice['netlist'])}</small></h2><table><tr>"
                   + "".join(f"<th>{e(c)}</th>" for c in cols) + "</tr>")
        for row in spice["rows"]:
            cells = []
            for c in cols:
                v = row.get(c, "")
                cls = ' class="num"' if isinstance(v, (int, float)) and not isinstance(v, bool) else ""
                cells.append(f"<td{cls}>{e(_fmt(v))}</td>")
            out.append("<tr>" + "".join(cells) + "</tr>")
        out.append("</table>")
    scope = data["scope"]
    if scope:
        out.append("<h2>Scope</h2>")
        out += [f'<p><img src="{e(scope["run"].name)}/{e(img.name)}" alt="{e(img.name)}"></p>'
                for img in scope["images"]]
    out.append(f"<p><small>made by tsukue {e(__version__)}</small></p></body></html>")
    return "\n".join(out) + "\n"


def run(args, cfg) -> int:
    data = gather(cfg)
    if not any(data.values()):
        raise TsukueError("nothing to report yet (run 'tsukue test' or 'tsukue spice' first)")
    out_dir = Path(args.out) if args.out else cfg.runs_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = runs.now_iso().replace("T", " ")
    (out_dir / "report.md").write_text(to_markdown(data, stamp), encoding="utf-8", newline="\n")
    (out_dir / "report.html").write_text(to_html(data, stamp), encoding="utf-8", newline="\n")
    verdict = data["test"]["result"]["verdict"] if data["test"] else "-"
    print(f"tsukue: report (test {verdict}) -> {cfg.show(out_dir / 'report.html')}")
    return 0
