"""tsukue photo: take the EXIF (location, device, time) out of photos and shrink them.

The input files are never changed. After writing each output file, it is opened
again to make sure nothing is left in it.

Handled: JPEG, PNG, WebP. Other image files (HEIC, TIFF, camera RAW, ...) and, when
cleaning, subfolders are listed as SKIP and make the exit code 1: the command never
says "all clean" about something it did not look at.
"""
from __future__ import annotations

from pathlib import Path

from .. import TsukueError

JPEG_EXTENSIONS = {".jpg", ".jpeg", ".jpe", ".jfif"}
EXTENSIONS = JPEG_EXTENSIONS | {".png", ".webp"}
# Image files this command does not look into. They are reported, never passed over.
OTHER_IMAGES = {".heic", ".heif", ".avif", ".tif", ".tiff", ".gif", ".bmp", ".jxl",
                # camera RAW files
                ".dng", ".cr2", ".cr3", ".nef", ".nrw", ".arw", ".raf", ".orf", ".rw2",
                ".srw", ".pef", ".3fr", ".x3f", ".raw",
                # videos: a phone writes the location into them too
                ".mp4", ".mov"}
GPS_IFD = 0x8825


def register(sub) -> None:
    p = sub.add_parser("photo", help="strip EXIF (location etc.) from photos and shrink them")
    p.add_argument("paths", nargs="+", help="image files (.jpg .png .webp) or folders")
    p.add_argument("--out", help="output folder (default: a 'clean' folder next to each input)")
    p.add_argument("--check", action="store_true",
                   help="change nothing; look into the folders and everything below them; exit 1 if an "
                        "image still carries EXIF, GPS, XMP or IPTC, or if an image could not be checked")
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
        # The APP13 ("Photoshop") block of a JPEG: IPTC captions, place names and the
        # author's name are kept there.
        iptc = "photoshop" in info
        return {"size": img.size, "exif_tags": len(exif), "gps": gps, "xmp": xmp, "iptc": iptc, "text": text}


def is_clean(report: dict) -> bool:
    return (report["exif_tags"] == 0 and not report["gps"] and not report["xmp"]
            and not report["iptc"] and not report["text"])


def describe(report: dict) -> str:
    w, h = report["size"]
    parts = [f"{w}x{h}", f"EXIF {report['exif_tags']} tags", f"GPS {'yes' if report['gps'] else 'no'}",
             f"XMP {'yes' if report['xmp'] else 'no'}"]
    if report["iptc"]:
        parts.append("IPTC yes")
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
        jpeg = dst.suffix.lower() in JPEG_EXTENSIONS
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


def collect(paths: list[str], recursive: bool, out: str | None = None) -> tuple[list[tuple[Path, str]], list[str]]:
    """Return (files to handle, each with the name to show) and (what was left out, with the reason).

    Nothing is passed over in silence: an image of a kind this command cannot look
    into, and a subfolder that is not walked, both end up in the second list.
    """
    files: list[tuple[Path, str]] = []
    skipped: list[str] = []
    for text in paths:
        p = Path(text)
        if p.is_dir():
            out_dir = (Path(out) if out else p / "clean").resolve()
            entries = sorted(p.rglob("*")) if recursive else sorted(p.iterdir())
            for f in entries:
                shown = f.relative_to(p).as_posix()
                if f.is_dir():
                    if not recursive and f.resolve() != out_dir:
                        skipped.append(f"{shown}/  (folder: not processed, pass it as its own argument)")
                elif f.suffix.lower() in EXTENSIONS:
                    files.append((f, shown))
                elif f.suffix.lower() in OTHER_IMAGES:
                    skipped.append(f"{shown}  ({f.suffix.lower()} files cannot be read by this command)")
        elif p.is_file():
            if p.suffix.lower() not in EXTENSIONS:
                raise TsukueError(f"not a supported image: {p.name} (supported: {', '.join(sorted(EXTENSIONS))})")
            files.append((p, p.name))
        else:
            raise TsukueError(f"not found: {text}")
    if not files and not skipped:
        raise TsukueError("no images found")
    return files, skipped


def run(args, cfg) -> int:
    files, skipped = collect(args.paths, recursive=args.check, out=args.out)
    if args.check:
        clean_count = dirty = 0
        for f, shown in files:
            try:
                report = inspect(f)
            except OSError as e:  # includes PIL.UnidentifiedImageError: a broken or mislabelled file
                skipped.append(f"{shown}  (cannot be read: {type(e).__name__})")
                continue
            ok = is_clean(report)
            clean_count += 1 if ok else 0
            dirty += 0 if ok else 1
            print(f"{'ok  ' if ok else 'DIRTY'}  {shown}  {describe(report)}")
        for line in skipped:
            print(f"SKIP   {line}")
        print(f"\n{clean_count} clean, {dirty} with metadata"
              + (f", {len(skipped)} not checked" if skipped else ""))
        # "Not checked" is not "clean": the command only says 0 when it saw everything.
        return 1 if dirty or skipped else 0
    max_px = args.max_px or cfg["photo"]["max_px"]
    quality = cfg["photo"]["quality"]
    for f, shown in files:
        out_dir = Path(args.out) if args.out else f.parent / "clean"
        dst = out_dir / f.name
        try:
            before = inspect(f)
        except OSError as e:
            skipped.append(f"{shown}  (cannot be read: {type(e).__name__})")
            continue
        clean(f, dst, max_px, quality)
        after = inspect(dst)
        print(f"{f.name}: {describe(before)}  ({f.stat().st_size // 1024} kB)")
        print(f"  -> {dst.as_posix() if args.out else 'clean/' + dst.name}: {describe(after)}"
              f"  ({dst.stat().st_size // 1024} kB)")
    for line in skipped:
        print(f"SKIP   {line}")
    if skipped:
        print(f"\n{len(skipped)} not processed")
    return 1 if skipped else 0
