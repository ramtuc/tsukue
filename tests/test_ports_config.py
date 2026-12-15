import pytest

from tsukue import TsukueError
from tsukue.config import deep_merge, load_config
from tsukue.ports import PortInfo, resolve

PORTS = [
    PortInfo("COM3", 0x303A, 0x1001, "AA:BB", "USB JTAG/serial debug unit"),
    PortInfo("COM5", 0x0403, 0x6015, "D30ABCDE", "USB Serial Port"),
    PortInfo("COM7", 0x0403, 0x6015, "D30FGHIJ", "USB Serial Port"),
]


def test_one_match_gives_its_port():
    assert resolve({"vid": 0x303A, "pid": 0x1001}, PORTS) == "COM3"


def test_two_matches_need_a_serial_number():
    with pytest.raises(TsukueError, match="2 ports match"):
        resolve({"vid": 0x0403, "pid": 0x6015}, PORTS)
    assert resolve({"vid": 0x0403, "pid": 0x6015, "serial": "d30fghij"}, PORTS) == "COM7"


def test_no_match_and_fixed_port():
    with pytest.raises(TsukueError, match="no serial port matches"):
        resolve({"vid": 0x10C4, "pid": 0xEA60}, PORTS)
    assert resolve({"port": "COM9", "vid": 0x10C4}, PORTS) == "COM9"


def test_local_file_overrides_and_paths_follow_the_config(tmp_path):
    (tmp_path / "tsukue.toml").write_text(
        '[project]\ndir = "fw"\n[board]\nvid = 0x0403\npid = 0x6015\n[test]\nexpect = ["ok"]\n', encoding="utf-8")
    (tmp_path / "tsukue.local.toml").write_text(
        '[board]\nserial = "D30FGHIJ"\n[redact]\nwords = ["my-ap"]\n', encoding="utf-8")
    sub = tmp_path / "fw" / "main"
    sub.mkdir(parents=True)
    cfg = load_config(cwd=sub)  # found by walking up
    assert cfg["board"]["serial"] == "D30FGHIJ" and cfg["board"]["baud"] == 115200
    assert cfg.project_dir == tmp_path / "fw"
    assert cfg.redactor().apply("join my-ap") == "join <redacted>"
    assert cfg.show(tmp_path / "runs" / "x" / "serial.log") == "runs/x/serial.log"


def test_deep_merge_keeps_the_other_keys():
    assert deep_merge({"a": {"x": 1, "y": 2}, "b": 1}, {"a": {"y": 3}}) == {"a": {"x": 1, "y": 3}, "b": 1}


def test_build_output_paths_become_relative(tmp_path):
    (tmp_path / "tsukue.toml").write_text('[project]\ndir = "fw"\n', encoding="utf-8")
    cfg = load_config(cwd=tmp_path)
    full = (tmp_path / "fw" / "main" / "app_main.c")
    for shown in (full.as_posix(), str(full)):
        line = cfg.shorten(f"{shown}:42:5: error: 'x' undeclared")
        assert line.replace("\\", "/") == "fw/main/app_main.c:42:5: error: 'x' undeclared"
    assert cfg.shorten("C:/elsewhere/file.c:1:1: error: y") == "C:/elsewhere/file.c:1:1: error: y"
