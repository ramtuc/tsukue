import json
import re
from importlib import resources

import pytest
from PIL import Image

from tsukue import TsukueError
from tsukue.backends import espidf
from tsukue.commands import photo, spice
from tsukue.scope_owon import parse_value

LOG = """LTspice 26.2.1 for Windows
Circuit: C:\\somewhere\\rc.cir
.OP point found by inspection.

vavg: AVG(V(out))=1.65033000316 FROM 0.95 TO 1
ripple: PP(V(out))=0.0824667215347 FROM 0.95 TO 1
Measurement "late" FAIL'ed

Total elapsed time: 0.265 seconds.
"""


def test_meas_lines_are_read():
    values = spice.parse_log(LOG)
    assert values == {"vavg": pytest.approx(1.65033), "ripple": pytest.approx(0.0824667), "late": None}


def test_only_declared_measurements_are_read():
    deck = ".meas TRAN vavg AVG V(out) FROM 0.95 TO 1\n.measure tran Late AVG V(out) FROM 2 TO 3\n.MEAS ripple PP V(out)\n"
    assert spice.meas_names(deck) == {"vavg", "late", "ripple"}
    log = LOG + "Warning: .meas late: FROM=2 is past the end of the saved data (1); the measurement failed.\n"
    assert "Warning" in spice.parse_log(log)                      # looks like a result line
    assert set(spice.parse_log(log, spice.meas_names(deck))) == {"vavg", "ripple", "late"}


def test_params_are_rewritten_and_must_exist():
    deck = ".param R1=10k\n.param C1=1u\nR1 a b {R1}\n"
    assert ".param C1=10u" in spice.set_params(deck, {"C1": "10u"})
    with pytest.raises(TsukueError, match="no line '.param L1"):
        spice.set_params(deck, {"L1": "1m"})
    assert spice.cases({"C1": ["1u", "10u"], "R1": ["1k", "10k"]})[3] == {"C1": "10u", "R1": "10k"}
    assert spice.cases({}) == [{}]


def test_scope_values_with_units():
    assert parse_value("1.000KHz") == pytest.approx(1000.0)
    assert parse_value("500.0us") == pytest.approx(500e-6)
    assert parse_value("3.30V") == pytest.approx(3.3)
    assert parse_value("50.0%") == pytest.approx(0.5)
    assert parse_value("0.5") == 0.5
    assert parse_value("?") is None


def test_photo_loses_its_exif_and_shrinks(tmp_path):
    src = tmp_path / "board.jpg"
    img = Image.new("RGB", (3000, 2000), (10, 120, 60))
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"                      # Make
    exif[0x0112] = 6                                 # Orientation: turn 90 degrees
    exif.get_ifd(0x8825)[1] = "N"                    # GPSLatitudeRef
    exif.get_ifd(0x8825)[2] = (35.0, 40.0, 0.0)      # GPSLatitude
    img.save(src, exif=exif)
    before = photo.inspect(src)
    assert before["gps"] and before["exif_tags"] >= 2 and not photo.is_clean(before)

    dst = tmp_path / "clean" / "board.jpg"
    photo.clean(src, dst, max_px=1600, quality=85)
    after = photo.inspect(dst)
    assert photo.is_clean(after)
    assert after["size"] == (1067, 1600)             # turned upright, longest side 1600
    assert photo.inspect(src) == before              # the input was not touched
    with pytest.raises(TsukueError, match="refusing to overwrite"):
        photo.clean(src, src, 1600, 85)


def test_png_text_is_seen_and_removed(tmp_path):
    from PIL.PngImagePlugin import PngInfo

    src = tmp_path / "shot.png"
    meta = PngInfo()
    meta.add_text("Software", "SomeTool 1.0")
    Image.new("RGB", (640, 480), "white").save(src, pnginfo=meta)
    assert not photo.is_clean(photo.inspect(src))
    dst = tmp_path / "out" / "shot.png"
    photo.clean(src, dst, 1600, 85)
    assert photo.is_clean(photo.inspect(dst)) and photo.inspect(dst)["size"] == (640, 480)


def test_idf_arguments_and_quoting(tmp_path):
    from tsukue.config import load_config

    (tmp_path / "tsukue.toml").write_text('[project]\ndir = "fw"\ntarget = "esp32s3"\n', encoding="utf-8")
    cfg = load_config(cwd=tmp_path)
    args = espidf.idf_args(cfg, ["flash"], port=r"\\.\COM12")
    assert args[:2] == ["-C", (tmp_path / "fw").as_posix()]
    assert args[-5:] == ["-D", "IDF_TARGET=esp32s3", "-p", "//./COM12", "flash"]
    assert espidf._ps_quote("E:/work/fw") == "E:/work/fw"
    assert espidf._ps_quote("C:/my work/it's") == "'C:/my work/it''s'"


def test_task_template_is_json_and_its_matcher_finds_gcc_errors():
    text = (resources.files("tsukue") / "templates" / "tasks.json").read_text(encoding="utf-8")
    tasks = json.loads(re.sub(r"^\s*//.*$", "", text, flags=re.MULTILINE))
    build = next(t for t in tasks["tasks"] if t["group"]["kind"] == "build" and t["group"]["isDefault"])
    assert build["command"] == "tsukue run"
    pattern = re.compile(build["problemMatcher"]["pattern"]["regexp"])
    m = pattern.match("E:/work/fw/main/app_main.c:42:5: error: 'x' undeclared (first use in this function)")
    assert m and m.group(1).endswith("app_main.c") and (m.group(2), m.group(4)) == ("42", "error")


def test_ltspice_outputs_are_tidied(tmp_path):
    from tsukue.config import load_config

    (tmp_path / "tsukue.toml").write_text("[spice]\n", encoding="utf-8")
    cfg = load_config(cwd=tmp_path)
    case = tmp_path / "runs" / "x-spice" / "01_C1-1u"
    case.mkdir(parents=True)
    deck = case / "rc.cir"
    deck.write_text("* deck\n", encoding="utf-8")
    (case / "rc.log").write_text(
        f"LTspice 26.2.1 for Windows\nCircuit: {deck}\n\nFiles loaded:\n{deck}\n\n"
        "vavg: AVG(V(out))=1.65 FROM 0.95 TO 1\n", encoding="utf-8")
    for name in ("rc.raw", "rc.op.raw"):
        (case / name).write_bytes(f"Title: {deck}\n".encode("utf-16-le"))

    text = spice.tidy_outputs(cfg, deck, keep_raw=False)
    saved = (case / "rc.log").read_text(encoding="utf-8")
    assert saved == text and str(tmp_path) not in saved
    assert "Circuit: runs" in saved and spice.parse_log(saved) == {"vavg": pytest.approx(1.65)}
    assert not (case / "rc.raw").exists() and not (case / "rc.op.raw").exists()

    (case / "rc.raw").write_bytes(b"x")
    spice.tidy_outputs(cfg, deck, keep_raw=True)
    assert (case / "rc.raw").exists()


def _photo_with_exif(path):
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"
    Image.new("RGB", (64, 48), (10, 120, 60)).save(path, exif=exif)


def test_check_reports_what_it_could_not_look_into(tmp_path, capsys):
    import argparse

    Image.new("RGB", (64, 48), "white").save(tmp_path / "clean.png")
    (tmp_path / "phone.heic").write_bytes(b"not looked into")
    (tmp_path / "scan.tiff").write_bytes(b"not looked into")
    (tmp_path / "broken.jpg").write_bytes(b"this is not a JPEG")
    (tmp_path / "notes.txt").write_text("not an image", encoding="utf-8")
    args = argparse.Namespace(paths=[str(tmp_path)], check=True, out=None, max_px=None)
    assert photo.run(args, None) == 1                      # one clean image, but three unseen ones
    out = capsys.readouterr().out
    assert "ok    clean.png" in out and "1 clean, 0 with metadata, 3 not checked" in out
    assert "SKIP   phone.heic" in out and "SKIP   scan.tiff" in out and "SKIP   broken.jpg" in out
    assert "notes.txt" not in out


def test_check_walks_subfolders(tmp_path, capsys):
    import argparse

    Image.new("RGB", (64, 48), "white").save(tmp_path / "top.png")
    (tmp_path / "day2").mkdir()
    _photo_with_exif(tmp_path / "day2" / "bench.jpg")
    args = argparse.Namespace(paths=[str(tmp_path)], check=True, out=None, max_px=None)
    assert photo.run(args, None) == 1
    out = capsys.readouterr().out
    assert "DIRTY  day2/bench.jpg" in out and "1 clean, 1 with metadata" in out and "not checked" not in out


def test_cleaning_says_which_folders_it_left_alone(tmp_path, capsys):
    import argparse

    from tsukue.config import load_config

    (tmp_path / "tsukue.toml").write_text("[photo]\n", encoding="utf-8")
    cfg = load_config(cwd=tmp_path)
    photos = tmp_path / "photos"
    (photos / "day2").mkdir(parents=True)
    _photo_with_exif(photos / "a.jpg")
    _photo_with_exif(photos / "day2" / "b.jpg")
    args = argparse.Namespace(paths=[str(photos)], check=False, out=None, max_px=None)
    assert photo.run(args, cfg) == 1                       # a.jpg was cleaned, day2/ was not touched
    out = capsys.readouterr().out
    assert "SKIP   day2/" in out and "1 not processed" in out
    assert photo.is_clean(photo.inspect(photos / "clean" / "a.jpg"))
    (photos / "day2" / "b.jpg").unlink()
    (photos / "day2").rmdir()
    assert photo.run(args, cfg) == 0                       # its own output folder is not a "skip"
