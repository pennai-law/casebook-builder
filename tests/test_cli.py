import pytest
from casebook.cli import main


def test_version_flag_prints_and_exits_zero(capsys):
    rc = main(["--version"])
    captured = capsys.readouterr()
    assert rc == 0
    assert "casebook" in captured.out.lower()


def test_unknown_command_exits_nonzero():
    assert main(["nonesuch"]) != 0
