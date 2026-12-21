"""examples/minimal builds, verified, with the network blocked: every
opinion's raw text ships beside its spec, so a fresh checkout can run it."""

import json
import socket
from pathlib import Path

import pytest

from casebook.cli import main

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "minimal" / "minimal.yaml"


@pytest.mark.requires_typst
def test_minimal_example_builds_offline(tmp_path, monkeypatch):
    def no_network(*args, **kwargs):
        raise OSError("network access is blocked in this test")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)

    out = tmp_path / "out"
    assert main(["build", str(EXAMPLE), "--out", str(out)]) == 0
    current = json.loads((out / "minimal.current.json").read_text())
    assert current["status"] == "verified"
    pdf = out / "minimal.pdf"
    assert pdf.exists() and pdf.stat().st_size > 1000
