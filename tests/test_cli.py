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
    "source": {"provider": "cap", "retrieved": "2026-08-14", "rights": "judicial-opinion"},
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
            {"kind": "apparatus", "path": "intro.md", "rights": "original-authored"},
            {"kind": "case", "path": "spec.json", "raw": "raw.txt", "rights": "judicial-opinion"},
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
        "components": [{"kind": "apparatus", "path": "intro.md", "rights": "original-authored"}],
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
            {"kind": "apparatus", "path": "missing-one.md", "rights": "original-authored"},
            {"kind": "apparatus", "path": "missing-two.md", "rights": "original-authored"},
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


def _section_lines(output: str, start_marker: str, stop_marker: str | None) -> list[str]:
    lines = output.splitlines()
    start = next(i for i, l in enumerate(lines) if l.startswith(start_marker))
    end = len(lines)
    if stop_marker:
        for i in range(start + 1, len(lines)):
            if lines[i].startswith(stop_marker):
                end = i
                break
    return lines[start + 1:end]


def test_build_command_run_summary_is_this_run_only_and_surfaces_a_prior_failure(tmp_path, capsys):
    # Three consecutive builds of the same unit/output directory, the
    # second of which fails -- exactly the shape a pilot re-run takes (a
    # manifest gets fixed and the build is retried). The append-only log
    # accumulates across all three, so:
    #  - each build's own "this run" section must reflect only its own
    #    stage rows (not a blend with the other two), and
    #  - the failure from build 2 must still be visible in build 3's
    #    "lifetime" section, since the operator reading a rate needs to
    #    know it isn't a clean mean.
    unit_path = _write_unit(tmp_path)
    invalid_manifest = yaml.safe_dump({"id": "x", "title": "X", "components": []})
    valid_manifest = unit_path.read_text()
    out_dir = tmp_path / "out"

    # Build 1: clean.
    rc1 = main(["build", str(unit_path), "--out", str(out_dir)])
    capsys.readouterr()
    assert rc1 == 0

    # Build 2: same manifest path, temporarily invalid -- reuses the same
    # failure-path fixture as test_build_command_prints_timing_table_even_on_the_exception_path.
    unit_path.write_text(invalid_manifest)
    rc2 = main(["build", str(unit_path), "--out", str(out_dir)])
    out2 = capsys.readouterr().out
    assert rc2 != 0
    this_run_2 = _section_lines(out2, "this run (", "lifetime")
    assert any("load:" in l and "FAILED" in l for l in this_run_2)

    # Build 3: manifest restored, clean again.
    unit_path.write_text(valid_manifest)
    rc3 = main(["build", str(unit_path), "--out", str(out_dir)])
    out3 = capsys.readouterr().out
    assert rc3 == 0

    this_run_3 = _section_lines(out3, "this run (", "lifetime")
    # build 3's own run touched every stage exactly once and failed none of
    # them -- its own section must not show 2 or 3 runs, nor any failure,
    # even though the log now holds rows from all three builds.
    assert any("load: 1 run(s)" in l for l in this_run_3)
    assert not any("FAILED" in l for l in this_run_3)

    lifetime_3 = _section_lines(out3, "lifetime", None)
    # the lifetime view is the one place build 3 (itself clean) still shows
    # build 2's failure -- 3 total 'load' runs (one per build), one failed.
    assert any("load: 3 run(s)" in l and "1 FAILED" in l for l in lifetime_3)
