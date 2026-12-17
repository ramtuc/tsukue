"""The scope commands against a small stand-in for the SCPI server of the OWON software."""
import socketserver
import struct
import threading

import pytest

from tsukue import cli
from tsukue.commands import test as test_command
from tsukue.config import load_config

SAMPLES = [-78, -77, 87, 86, -78]


class Vds(socketserver.BaseRequestHandler):
    def handle(self):
        while data := self.request.recv(4096):
            command = data.decode("ascii")
            if command == "*ADC? CH1":
                self.request.sendall(struct.pack(">I", len(SAMPLES)) + struct.pack(f"{len(SAMPLES)}b", *SAMPLES))
                continue
            reply = {"*RUNStop?": self.server.state, ":MEASure1:FREQuency?": self.server.frequency}
            self.request.sendall((reply.get(command, "success") + "\n").encode("ascii"))


@pytest.fixture
def vds(tmp_path, monkeypatch):
    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Vds) as server:
        server.daemon_threads = True
        server.state, server.frequency = "RUN", "998.890088253378"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        (tmp_path / "tsukue.toml").write_text(
            f"[scope]\nport = {server.server_address[1]}\n[[scope.check]]\nmeasure = \"frequency\"\n"
            "min = 990.0\nmax = 1010.0\n", encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        yield server
        server.shutdown()


def test_measured_value_decides_the_check(vds, tmp_path):
    (check,) = test_command.scope_checks(load_config(cwd=tmp_path))
    assert check["ok"] and check["value"] == pytest.approx(998.89, abs=0.01)
    vds.frequency = "?"                                   # no signal: the software answers "?"
    (check,) = test_command.scope_checks(load_config(cwd=tmp_path))
    assert not check["ok"]


def test_stopped_scope_cannot_pass(vds, tmp_path, capsys):
    vds.state = "STOP"                                    # it still answers with the old, good value
    (check,) = test_command.scope_checks(load_config(cwd=tmp_path))
    assert check["name"] == "scope: running" and not check["ok"]
    assert cli.main(["scope", "measure", "frequency"]) == 0
    out = capsys.readouterr()
    assert "CH1 frequency: 998.890088253378" in out.out and "the scope is stopped" in out.err


def test_waveform_is_saved(vds, tmp_path, capsys):
    assert cli.main(["scope", "wave"]) == 0
    assert "5 samples" in capsys.readouterr().out
    (csv_file,) = (tmp_path / "runs").rglob("scope_ch1.csv")
    assert [int(line.split(",")[1]) for line in csv_file.read_text().splitlines()[1:]] == SAMPLES
    assert csv_file.with_suffix(".png").is_file()
