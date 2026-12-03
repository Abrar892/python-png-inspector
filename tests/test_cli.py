"""Tests for the pnginspector CLI (inspect / chunks / text / check)."""

import json
import os
import subprocess
import sys

import pytest

from pnginspector.cli import main
from test_png import chunk, ihdr, minimal_png
from pnginspector.png import PNG_SIGNATURE

SRC = os.path.join(os.path.dirname(__file__), "..", "src")
ENV = {**os.environ, "PYTHONPATH": os.path.abspath(SRC)}


def run_cli(*args, input_bytes=None):
    return subprocess.run(
        [sys.executable, "-m", "pnginspector.cli", *args],
        input=input_bytes,
        capture_output=True,
        env=ENV,
    )


@pytest.fixture
def good_png(tmp_path):
    path = tmp_path / "good.png"
    path.write_bytes(minimal_png())
    return str(path)


@pytest.fixture
def bad_crc_png(tmp_path):
    path = tmp_path / "bad.png"
    path.write_bytes(
        PNG_SIGNATURE + ihdr() + chunk("IDAT", b"junk", crc=0xDEADBEEF) + chunk("IEND")
    )
    return str(path)


def test_inspect_text_output(good_png):
    proc = run_cli("inspect", good_png)
    assert proc.returncode == 0
    assert "2x3" in proc.stdout.decode()
    assert "Truecolour with alpha" in proc.stdout.decode()
    assert "Chunks: 3" in proc.stdout.decode()


def test_inspect_json_output(good_png):
    proc = run_cli("inspect", good_png, "--json")
    assert proc.returncode == 0
    data = json.loads(proc.stdout.decode())
    assert data["width"] == 2 and data["height"] == 3
    assert data["problems"] == []


def test_inspect_bad_signature_exits_1(tmp_path):
    path = tmp_path / "nope.png"
    path.write_bytes(b"definitely not a png")
    proc = run_cli("inspect", str(path))
    assert proc.returncode == 1
    assert b"signature" in proc.stderr


def test_inspect_missing_file_exits_1():
    proc = run_cli("inspect", "/no/such/file.png")
    assert proc.returncode == 1
    assert b"cannot read" in proc.stderr


def test_chunks_lists_all(good_png):
    proc = run_cli("chunks", good_png)
    assert proc.returncode == 0
    out = proc.stdout.decode()
    for name in ("IHDR", "IDAT", "IEND"):
        assert name in out
    assert "ok" in out


def test_chunks_json(good_png):
    proc = run_cli("chunks", good_png, "--json")
    data = json.loads(proc.stdout.decode())
    assert [c["type"] for c in data] == ["IHDR", "IDAT", "IEND"]
    assert all(c["crc_ok"] for c in data)
    assert data[0]["critical"] is True


def test_text_reports_none(good_png):
    proc = run_cli("text", good_png)
    assert proc.returncode == 0
    assert "No text metadata" in proc.stdout.decode()


def test_text_prints_entries(tmp_path):
    path = tmp_path / "meta.png"
    path.write_bytes(
        PNG_SIGNATURE
        + ihdr()
        + chunk("tEXt", b"Author\x00Ada")
        + chunk("IEND")
    )
    proc = run_cli("text", str(path))
    assert proc.returncode == 0
    assert "Author [tEXt]: Ada" in proc.stdout.decode()


def test_text_json(tmp_path):
    path = tmp_path / "meta.png"
    path.write_bytes(
        PNG_SIGNATURE
        + ihdr()
        + chunk("tEXt", b"Author\x00Ada")
        + chunk("IEND")
    )
    proc = run_cli("text", str(path), "--json")
    data = json.loads(proc.stdout.decode())
    assert data[0]["keyword"] == "Author"


def test_check_passes_on_good_file(good_png):
    proc = run_cli("check", good_png)
    assert proc.returncode == 0
    assert "OK" in proc.stdout.decode()


def test_check_fails_on_bad_crc(bad_crc_png):
    proc = run_cli("check", bad_crc_png)
    assert proc.returncode == 2
    assert "FAIL" in proc.stdout.decode()
    assert "CRC mismatch" in proc.stdout.decode()


def test_check_multiple_files_mixed(good_png, bad_crc_png):
    proc = run_cli("check", good_png, bad_crc_png)
    assert proc.returncode == 2
    out = proc.stdout.decode()
    assert "OK" in out and "FAIL" in out


def test_check_json(bad_crc_png):
    proc = run_cli("check", bad_crc_png, "--json")
    assert proc.returncode == 2
    data = json.loads(proc.stdout.decode())
    assert data[0]["ok"] is False
    assert "CRC mismatch" in data[0]["problems"][0]


def test_check_unreadable_file_exits_2():
    proc = run_cli("check", "/no/such/file.png")
    assert proc.returncode == 2
    assert "FAIL" in proc.stdout.decode()


def test_stdin_via_dash():
    proc = run_cli("inspect", "-", input_bytes=minimal_png())
    assert proc.returncode == 0
    assert "2x3" in proc.stdout.decode()


def test_main_returns_int_directly(good_png, capsys):
    assert main(["inspect", good_png]) == 0
    assert main(["check", good_png]) == 0
    assert main(["check", "/no/such/file.png"]) == 2


def test_no_args_exits_2():
    proc = run_cli()
    assert proc.returncode == 2
