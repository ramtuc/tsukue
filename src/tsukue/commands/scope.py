"""tsukue scope: read the oscilloscope (measurements, waveform)."""
from __future__ import annotations

import json
import sys

from .. import TsukueError, runs
from ..scope_owon import ITEMS, OwonVds


def register(sub) -> None:
    p = sub.add_parser("scope", help="read the oscilloscope through its PC software (OWON VDS, SCPI)")
    actions = p.add_subparsers(dest="action", metavar="<action>", required=True)

    a = actions.add_parser("idn", help="ask the scope who it is (*IDN?)")
    a.set_defaults(func=cmd_idn)

    a = actions.add_parser("send", help="send one raw SCPI command and print the reply")
    a.add_argument("scpi", help="for example ':TIMebase:SCALe?'")
    a.set_defaults(func=cmd_send)

    a = actions.add_parser("measure", help="read measurement values, e.g. frequency duty pkpk")
    a.add_argument("items", nargs="+", metavar="item", help=", ".join(ITEMS))
    a.add_argument("--ch", type=int, default=1, help="channel (default 1)")
    a.add_argument("--json", action="store_true")
    a.set_defaults(func=cmd_measure)

    a = actions.add_parser("wave", help="save the waveform on the screen as CSV and PNG")
    a.add_argument("--ch", type=int, default=1, help="channel (default 1)")
    a.set_defaults(func=cmd_wave)


def connect(cfg) -> OwonVds:
    scope = cfg["scope"]
    if scope["driver"] != "owon-vds":
        raise TsukueError(f"[scope] driver = \"{scope['driver']}\" is not supported (supported: owon-vds)")
    return OwonVds(scope["host"], scope["port"], scope["timeout_s"])


def note_if_stopped(scope: OwonVds) -> None:
    if not scope.running():
        print("tsukue: note: the scope is stopped; this is the waveform it holds, not the signal now",
              file=sys.stderr)


def cmd_idn(args, cfg) -> int:
    with connect(cfg) as scope:
        print(scope.idn())
    return 0


def cmd_send(args, cfg) -> int:
    with connect(cfg) as scope:
        print(scope.query_text(args.scpi))
    return 0


def measure_many(cfg, channel: int, items: list[str]) -> dict:
    out = {}
    with connect(cfg) as scope:
        note_if_stopped(scope)
        for item in items:
            value, raw = scope.measure(channel, item)
            out[item] = {"value": value, "raw": raw}
    return out


def cmd_measure(args, cfg) -> int:
    values = measure_many(cfg, args.ch, args.items)
    if args.json:
        print(json.dumps({"channel": args.ch, "measure": values}))
    else:
        for item, v in values.items():
            print(f"CH{args.ch} {item}: {v['raw']}")
    return 0 if all(v["value"] is not None for v in values.values()) else 1


def draw_wave(samples: list[int], path, title: str) -> None:
    from PIL import Image, ImageDraw

    width, height, pad = 1000, 400, 30
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([pad, pad, width - pad, height - pad], outline=(160, 160, 160))
    mid = height // 2
    draw.line([pad, mid, width - pad, mid], fill=(210, 210, 210))
    span_x = width - 2 * pad
    span_y = (height - 2 * pad) / 2
    points = []
    for i, s in enumerate(samples):
        x = pad + span_x * i / max(1, len(samples) - 1)
        y = mid - span_y * max(-128, min(127, s)) / 128
        points.append((x, y))
    if len(points) > 1:
        draw.line(points, fill=(200, 40, 40), width=2)
    draw.text((pad, 8), title, fill=(60, 60, 60))
    img.save(path, optimize=True)


def cmd_wave(args, cfg) -> int:
    with connect(cfg) as scope:
        note_if_stopped(scope)
        samples = scope.wave(args.ch)
    run_dir = runs.new_run(cfg.runs_dir, "scope")
    csv_path = run_dir / f"scope_ch{args.ch}.csv"
    with open(csv_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("index,adc\n")
        f.writelines(f"{i},{s}\n" for i, s in enumerate(samples))
    png_path = run_dir / f"scope_ch{args.ch}.png"
    draw_wave(samples, png_path, f"CH{args.ch}  {len(samples)} samples")
    print(f"tsukue: {len(samples)} samples -> {cfg.show(csv_path)}, {cfg.show(png_path)}")
    return 0
