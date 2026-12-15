"""tsukue photo: take the EXIF (location, device, time) out of photos and shrink them.

The input files are never changed. After writing each output file, it is opened
again to make sure nothing is left in it.
"""
from __future__ import annotations

from pathlib import Path

from .. import TsukueError

EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
GPS_IFD = 0x8825


def register(sub) -> None:
    p = sub.add_parser("photo", help="strip EXIF (location etc.) from photos and shrink them")
    p.add_argument("paths", nargs="+", help="image files or folders")
    p.add_argument("--out", help="output folder (default: a 'clean' folder next to each input)")
    p.add_argument("--check", action="store_true",
                   help="change nothing; exit 1 if any image still carries EXIF, GPS or XMP")
    p.add_argument("--max-px", type=int, default=None, help="longest side after shrinking (default: [photo] max_px)")
    p.set_defaults(func=run)


def inspect(path: Path) -> dict:
    """What a file carries besides the picture. Values are not read out, only counted."""
    from PIL import Image

    with Image.open(path) as img:
        exif = img.getexif()
        try:
            gps = len(exif.get_ifd(GPS_IFD)) > 0
        except Exception:
            gps = False
        info = img.info
        xmp = any(key in info for key in ("xmp", "XML:com.adobe.xmp"))
        # PNG text chunks (any name), and the comment of a JPEG / GIF.
        text = sorted(set(getattr(img, "text", None) or {})
                      | {k for k in info if isinstance(k, str) and k.lower() == "comment"})
        return {"size": img.size, "exif_tags": len(exif), "gps": gps, "xmp": xmp, "text": text}


def is_clean(report: dict) -> bool:
    return report["exif_tags"] == 0 and not report["gps"] and not report["xmp"] and not report["text"]


def describe(report: dict) -> str:
    w, h = report["size"]
    parts = [f"{w}x{h}", f"EXIF {report['exif_tags']} tags", f"GPS {'yes' if report['gps'] else 'no'}",
             f"XMP {'yes' if report['xmp'] else 'no'}"]
    if report["text"]:
        parts.append("text " + ",".join(report["text"]))
    return "  ".join(parts)


def clean(src: Path, dst: Path, max_px: int, quality: int) -> None:
    from PIL import Image, ImageOps

    if dst.resolve() == src.resolve():
        raise TsukueError(f"refusing to overwrite the input: {src.name}")
    with Image.open(src) as img:
        img = ImageOps.exif_transpose(img)  # turn the pixels, so the orientation tag is not needed
        icc = img.info.get("icc_profile")
        jpeg = dst.suffix.lower() in (".jpg", ".jpeg")
        if jpeg and img.mode != "RGB":
            img = img.convert("RGB")
        elif img.mode not in ("RGB", "RGBA", "L", "LA", "P"):
            img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
        if max(img.size) > max_px:
            img.thumbnail((max_px, max_px), Image.LANCZOS)
        # A new image made from the pixels only: nothing of img.info comes along.
        bare = Image.frombytes(img.mode, img.size, img.tobytes())
        if img.mode == "P":
            bare.putpalette(img.getpalette())
        dst.parent.mkdir(parents=True, exist_ok=True)
        options = {"optimize": True}
        if jpeg:
            options["quality"] = quality
        if icc:
            options["icc_profile"] = icc  # colour profile: needed to show the colours right
        bare.save(dst, **options)
    after = inspect(dst)
    if not is_clean(after):
        raise TsukueError(f"{dst.name} still carries metadata: {describe(after)}")


def collect(paths: list[str]) -> list[Path]:
    files: list[Path] = []
    for text in paths:
        p = Path(text)
        if p.is_dir():
            files += sorted(f for f in p.iterdir() if f.is_file() and f.suffix.lower() in EXTENSIONS)
        elif p.is_file():
            if p.suffix.lower() not in EXTENSIONS:
                raise TsukueError(f"not a supported image: {p.name}")
            files.append(p)
        else:
            raise TsukueError(f"not found: {text}")
    if not files:
        raise TsukueError("no images found")
    return files


def run(args, cfg) -> int:
    files = collect(args.paths)
    if args.check:
        dirty = 0
        for f in files:
            report = inspect(f)
            ok = is_clean(report)
            dirty += 0 if ok else 1
            print(f"{'ok  ' if ok else 'DIRTY'}  {f.name}  {describe(report)}")
        print(f"\n{len(files) - dirty} clean, {dirty} with metadata")
        return 1 if dirty else 0
    max_px = args.max_px or cfg["photo"]["max_px"]
    quality = cfg["photo"]["quality"]
    for f in files:
        out_dir = Path(args.out) if args.out else f.parent / "clean"
        dst = out_dir / f.name
        before = inspect(f)
        clean(f, dst, max_px, quality)
        after = inspect(dst)
        print(f"{f.name}: {describe(before)}  ({f.stat().st_size // 1024} kB)")
        print(f"  -> {dst.as_posix() if args.out else 'clean/' + dst.name}: {describe(after)}"
              f"  ({dst.stat().st_size // 1024} kB)")
    return 0
