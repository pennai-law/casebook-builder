import json

import pytest
import yaml

from casebook.cli import main

RAW = (
    "Justice NELSON delivered the opinion of the court.\n"
    "The suit concerned doorknobs.\n"
)

SPEC = {
    "id": "hotchkiss",
    "case_name": "Hotchkiss v. Greenwood",
    "citation": "52 U.S. 248",
    "source": {"provider": "cap", "retrieved": "2026-08-14"},
    "status": "draft",
    "blocks": [
        {"type": "keep", "start": "Justice NELSON", "end": "doorknobs."},
    ],
}


def test_version_flag_prints_and_exits_zero(capsys):
    rc = main(["--version"])
    captured = capsys.readouterr()
    assert rc == 0
    assert "casebook" in captured.out.lower()


def test_unknown_command_exits_nonzero():
    assert main(["nonesuch"]) != 0


def _write_unit(tmp_path):
    (tmp_path / "spec.json").write_text(json.dumps(SPEC))
    (tmp_path / "raw.txt").write_text(RAW)
    (tmp_path / "intro.md").write_text("## Introductory Note\n\nSome apparatus text.\n")
    unit = {
        "id": "part00",
        "title": "Part 0: Origins",
        "version": "v1",
        "components": [
            {"kind": "apparatus", "path": "intro.md"},
            {"kind": "case", "path": "spec.json", "raw": "raw.txt"},
        ],
    }
    unit_path = tmp_path / "unit.yaml"
    unit_path.write_text(yaml.safe_dump(unit))
    return unit_path


def test_build_command_builds_a_pdf_and_exits_zero(tmp_path, capsys):
    unit_path = _write_unit(tmp_path)
    out_dir = tmp_path / "out"
    rc = main(["build", str(unit_path), "--out", str(out_dir)])
    captured = capsys.readouterr()
    assert rc == 0
    assert (out_dir / "part00.pdf").exists()
    assert "built" in captured.out.lower()


def test_build_command_exits_nonzero_on_error_finding(tmp_path, capsys):
    (tmp_path / "intro.md").write_text("TODO: fill this in\n")
    unit = {
        "id": "part00",
        "title": "Part 0: Origins",
        "version": "v1",
        "components": [{"kind": "apparatus", "path": "intro.md"}],
    }
    unit_path = tmp_path / "unit.yaml"
    unit_path.write_text(yaml.safe_dump(unit))
    out_dir = tmp_path / "out"

    rc = main(["build", str(unit_path), "--out", str(out_dir)])

    assert rc != 0
    assert not (out_dir / "part00.pdf").exists()


def test_build_command_reports_every_missing_component(tmp_path, capsys):
    unit = {
        "id": "part00",
        "title": "Part 0: Origins",
        "version": "v1",
        "components": [
            {"kind": "apparatus", "path": "missing-one.md"},
            {"kind": "apparatus", "path": "missing-two.md"},
        ],
    }
    unit_path = tmp_path / "unit.yaml"
    unit_path.write_text(yaml.safe_dump(unit))
    out_dir = tmp_path / "out"

    rc = main(["build", str(unit_path), "--out", str(out_dir)])
    captured = capsys.readouterr()

    assert rc != 0
    assert "missing-one.md" in captured.out
    assert "missing-two.md" in captured.out


def test_build_command_prints_timing_table_even_on_the_exception_path(tmp_path, capsys):
    # An invalid manifest raises UnitError out of build_unit before any
    # component work happens, but the 'load' stage still ran (and failed)
    # before the raise, so its row belongs in the timing table -- an
    # operator debugging a broken run should see it, not just the error.
    unit_path = tmp_path / "unit.yaml"
    unit_path.write_text(yaml.safe_dump({"id": "x", "title": "X", "components": []}))
    out_dir = tmp_path / "out"

    rc = main(["build", str(unit_path), "--out", str(out_dir)])
    captured = capsys.readouterr()

    assert rc != 0
    assert "build failed" in captured.out
    assert "load:" in captured.out


def test_build_command_defaults_output_to_content_dir_when_run_from_elsewhere(tmp_path, monkeypatch, capsys):
    content_dir = tmp_path / "content"
    content_dir.mkdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    unit_path = _write_unit(content_dir)

    rc = main(["build", str(unit_path)])  # no --out
    captured = capsys.readouterr()

    assert rc == 0
    expected_pdf = content_dir.resolve() / "build" / "part00.pdf"
    assert expected_pdf.exists()
    assert str(expected_pdf) in captured.out
    assert not (elsewhere / "build").exists()
