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


# --- tsukue spice, from the netlist to the files left in runs/ (LTspice itself is replaced) ---

EXPORTED = (                                  # what LTspice writes when it exports a schematic
    "* C:\\Users\\taro\\Documents\\LTspice\\rc.asc\n"
    "V1 in 0 PULSE(0 3.3 0 1u 1u 0.5m 1m)\n"
    "R1 in out 1k\n"
    "C1 out 0 {C1}\n"
    "D1 out 0 1N4148\n"
    ".param C1=1u\n"
    ".lib C:\\Users\\taro\\AppData\\Local\\LTspice\\lib\\cmp\\standard.dio\n"
    ".tran 0 1 0.9\n"
    ".meas TRAN vavg AVG V(out) FROM 0.95 TO 1\n"
    ".end\n"
)


def _spice_project(tmp_path, monkeypatch, after_run):
    """A project with the netlist above, and a stand-in for LTspice.

    The stand-in writes what the real one writes next to the netlist (its full path
    is in each file), then calls `after_run`.
    """
    import argparse

    from tsukue.config import Config, load_config
    from tsukue.redact import Redactor

    (tmp_path / "tsukue.toml").write_text(
        '[spice]\nnetlist = "rc.net"\n[spice.sweep]\nC1 = ["1u"]\n', encoding="utf-8")
    (tmp_path / "rc.net").write_text(EXPORTED, encoding="utf-8")

    def fake_ltspice(exe, deck, timeout):
        assert "C:\\Users\\taro\\AppData" in deck.read_text(encoding="utf-8")   # LTspice needs the real path
        deck.with_suffix(".log").write_text(
            f"LTspice 26.2.1 for Windows\nCircuit: {deck}\n\nFiles loaded:\n{deck}\n"
            "C:\\Users\\taro\\AppData\\Local\\LTspice\\lib\\cmp\\standard.dio\n\n"
            "vavg: AVG(V(out))=1.65 FROM 0.95 TO 1\n", encoding="utf-8")
        for name in (".raw", ".op.raw"):
            deck.with_suffix(name).write_bytes(f"Title: * {deck}\n".encode("utf-16-le"))
        after_run(deck)

    monkeypatch.setattr(spice, "find_ltspice", lambda configured="": tmp_path / "LTspice.exe")
    monkeypatch.setattr(spice, "run_ltspice", fake_ltspice)
    # The same made-up PC on every machine that runs this test.
    monkeypatch.setattr(Config, "redactor", lambda self: Redactor(
        hostname="DESK-PC01", username="taro", home="C:\\Users\\taro"))
    return load_config(cwd=tmp_path), argparse.Namespace(netlist=None, timeout=5)


def _left_in_runs(tmp_path):
    """Every file below runs/, as text: {relative name: content}."""
    out = {}
    for f in sorted((tmp_path / "runs").rglob("*")):
        if f.is_file():
            data = f.read_bytes()
            out[f.relative_to(tmp_path / "runs").as_posix()] = (
                data.decode("utf-8", "replace") + data.decode("utf-16-le", "replace"))
    return out


def test_exported_netlist_leaves_no_user_path_in_runs(tmp_path, monkeypatch, capsys):
    cfg, args = _spice_project(tmp_path, monkeypatch, after_run=lambda deck: None)
    assert spice.run(args, cfg) == 0
    assert "vavg=1.65" in capsys.readouterr().out
    left = _left_in_runs(tmp_path)
    copy = next(text for name, text in left.items() if name.endswith("/rc.net"))
    assert copy.startswith("* <home>") and ".lib <home>" in copy and ".param C1=1u" in copy
    for name, text in left.items():
        assert "taro" not in text and str(tmp_path) not in text, name
    assert not [name for name in left if name.endswith(".raw")]


def test_timeout_leaves_nothing_untidied(tmp_path, monkeypatch):
    def too_slow(deck):
        raise TsukueError("LTspice did not finish within 5 s (01_C1-1u)")

    cfg, args = _spice_project(tmp_path, monkeypatch, after_run=too_slow)
    with pytest.raises(TsukueError, match="did not finish within 5 s"):
        spice.run(args, cfg)
    left = _left_in_runs(tmp_path)
    assert any(name.endswith("/rc.log") for name in left)          # the log is kept, tidied
    for name, text in left.items():
        assert "taro" not in text and str(tmp_path) not in text, name
    assert not [name for name in left if name.endswith(".raw")]


def _jpeg_with_iptc(path):
    """A JPEG with nothing but an IPTC record (the city) in its APP13 block."""
    Image.new("RGB", (64, 48), (10, 120, 60)).save(path)
    data = path.read_bytes()
    record = b"\x1c\x02\x5a" + (5).to_bytes(2, "big") + b"Kyoto"          # IPTC 2:90, City
    block = (b"Photoshop 3.0\x00" + b"8BIM" + b"\x04\x04" + b"\x00\x00"
             + len(record).to_bytes(4, "big") + record)
    segment = b"\xff\xed" + (len(block) + 2).to_bytes(2, "big") + block
    assert data[2:4] == b"\xff\xe0"                                        # JFIF header first
    after_jfif = 4 + int.from_bytes(data[4:6], "big")
    path.write_bytes(data[:after_jfif] + segment + data[after_jfif:])


def test_iptc_only_photo_is_not_called_clean(tmp_path, capsys):
    import argparse

    src = tmp_path / "caption.jpg"
    _jpeg_with_iptc(src)
    report = photo.inspect(src)
    assert report["iptc"] and report["exif_tags"] == 0 and not photo.is_clean(report)
    args = argparse.Namespace(paths=[str(tmp_path)], check=True, out=None, max_px=None)
    assert photo.run(args, None) == 1
    assert "DIRTY  caption.jpg" in capsys.readouterr().out
    photo.clean(src, tmp_path / "clean" / "caption.jpg", max_px=1600, quality=85)
    assert b"Kyoto" not in (tmp_path / "clean" / "caption.jpg").read_bytes()
    assert photo.is_clean(photo.inspect(tmp_path / "clean" / "caption.jpg"))


def test_other_jpeg_names_and_camera_raw_are_not_passed_over(tmp_path, capsys):
    import argparse

    _photo_with_exif(tmp_path / "phone.jfif")               # a JPEG under another name
    _photo_with_exif(tmp_path / "old.jpe")
    (tmp_path / "IMG_0001.CR2").write_bytes(b"camera raw, not looked into")
    args = argparse.Namespace(paths=[str(tmp_path)], check=True, out=None, max_px=None)
    assert photo.run(args, None) == 1
    out = capsys.readouterr().out
    assert "DIRTY  phone.jfif" in out and "DIRTY  old.jpe" in out and "SKIP   IMG_0001.CR2" in out
    assert "0 clean, 2 with metadata, 1 not checked" in out
    photo.clean(tmp_path / "phone.jfif", tmp_path / "clean" / "phone.jfif", max_px=1600, quality=85)
    with Image.open(tmp_path / "clean" / "phone.jfif") as img:
        assert img.format == "JPEG"


STATE = b"\r\n<Binary File>\r\n\r\n\x1a\xae\x70\xe8\xff"     # the first bytes of a .savestate file


def test_every_text_file_of_a_case_is_tidied(tmp_path, monkeypatch, capsys):
    def savebias(deck):                                    # what ".savebias bias.txt" leaves
        (deck.parent / "bias.txt").write_text(f"* .SAVEBIAS from circuit: {deck}\n.nodeset V(out)=0\n", encoding="utf-8")
        (deck.parent / "rc.db").write_bytes(b"\x00\xff binary")
        (deck.parent / "state.bin").write_bytes(STATE)     # what ".savestate state.bin" leaves

    cfg, args = _spice_project(tmp_path, monkeypatch, after_run=savebias)
    assert spice.run(args, cfg) == 0
    left = _left_in_runs(tmp_path)
    assert any(name.endswith("/bias.txt") and ".nodeset V(out)=0" in text for name, text in left.items())
    assert not [name for name, text in left.items() if str(tmp_path) in text or "taro" in text]
    (db,) = (tmp_path / "runs").rglob("rc.db")
    assert db.read_bytes() == b"\x00\xff binary"            # a binary file is left as it is
    (state,) = (tmp_path / "runs").rglob("state.bin")
    assert state.read_bytes() == STATE                     # whatever its name: .loadstate must read it
    assert "could not tidy" not in capsys.readouterr().err


def test_one_file_that_cannot_be_written_does_not_keep_the_others(tmp_path, monkeypatch, capsys):
    real = type(tmp_path).write_text

    def locked_log(self, *a, **kw):
        if self.suffix == ".log" and "runs" in self.parts and self.exists():
            raise PermissionError("open in another program")
        return real(self, *a, **kw)

    cfg, args = _spice_project(tmp_path, monkeypatch, after_run=lambda deck: monkeypatch.setattr(type(tmp_path), "write_text", locked_log))
    spice.run(args, cfg)
    assert "could not tidy" in capsys.readouterr().err
    left = _left_in_runs(tmp_path)
    assert not [name for name in left if name.endswith(".raw")]      # removed although the .log failed
    assert "taro" not in next(text for name, text in left.items() if name.endswith("/rc.net"))


def test_run_ltspice_ends_the_process_on_timeout_and_ctrl_c(tmp_path, monkeypatch):
    import subprocess
    import sys
    import time

    started = []
    real = subprocess.Popen

    def sleeper(cmd, cwd):                                 # a process that does not end by itself
        started.append(real([sys.executable, "-c", "import time; time.sleep(60)"], cwd=cwd))
        return started[-1]

    monkeypatch.setattr(spice.subprocess, "Popen", sleeper)
    t0 = time.monotonic()
    with pytest.raises(TsukueError, match="did not finish within 0.2 s"):
        spice.run_ltspice(tmp_path / "LTspice.exe", tmp_path / "rc.net", 0.2)

    def ctrl_c(seconds):
        raise KeyboardInterrupt

    monkeypatch.setattr(spice.time, "sleep", ctrl_c)
    with pytest.raises(KeyboardInterrupt):
        spice.run_ltspice(tmp_path / "LTspice.exe", tmp_path / "rc.net", 60)
    assert time.monotonic() - t0 < 10 and len(started) == 2
    assert all(p.poll() is not None for p in started)      # ended before the call came back


def test_more_raw_kinds_and_videos_are_listed(tmp_path, capsys):
    import argparse

    Image.new("RGB", (64, 48), "white").save(tmp_path / "clean.png")
    names = ["a.NRW", "b.srw", "c.pef", "d.3fr", "e.x3f", "f.raw", "g.MP4", "h.mov"]
    for name in names:
        (tmp_path / name).write_bytes(b"not looked into")
    args = argparse.Namespace(paths=[str(tmp_path)], check=True, out=None, max_px=None)
    assert photo.run(args, None) == 1
    out = capsys.readouterr().out
    assert all(f"SKIP   {name}" in out for name in names) and "1 clean, 0 with metadata, 8 not checked" in out
