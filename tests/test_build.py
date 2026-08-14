import json

import pytest
import yaml

from casebook.build import UnitError, build_unit, default_out_dir, load_unit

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


def _write_unit(tmp_path, components):
    unit = {
        "id": "part00",
        "title": "Part 0: Origins",
        "version": "v1",
        "components": components,
    }
    unit_path = tmp_path / "unit.yaml"
    unit_path.write_text(yaml.safe_dump(unit))
    return unit_path


def _write_case_component(tmp_path):
    (tmp_path / "spec.json").write_text(json.dumps(SPEC))
    (tmp_path / "raw.txt").write_text(RAW)
    return {"kind": "case", "path": "spec.json", "raw": "raw.txt"}


def test_build_unit_end_to_end_produces_pdf_clean_findings_and_timings(tmp_path):
    case = _write_case_component(tmp_path)
    (tmp_path / "intro.md").write_text("## Introductory Note\n\nSome apparatus text.\n")
    unit_path = _write_unit(tmp_path, [
        {"kind": "apparatus", "path": "intro.md"},
        case,
    ])
    out_dir = tmp_path / "out"
    timing_log = tmp_path / "timings.jsonl"

    exit_code, findings, pdf_path = build_unit(unit_path, out_dir, timing_log=timing_log)

    assert exit_code == 0
    assert not [f for f in findings if f.severity == "error"]
    assert pdf_path is not None and pdf_path.exists()

    rows = [json.loads(l) for l in timing_log.read_text().splitlines()]
    stages = {r["stage"] for r in rows}
    assert stages == {"load", "assemble", "verify", "render", "verify_pdf"}
    assert all(not r["failed"] for r in rows)
    # unit id is only known after 'load' -- that row is billed to the
    # manifest's filename stem instead, every later row to the unit id.
    load_rows = [r for r in rows if r["stage"] == "load"]
    assert load_rows and all(r["unit"] == "unit" for r in load_rows)
    assert all(r["unit"] == "part00" for r in rows if r["stage"] != "load")


def test_build_unit_reports_every_missing_component_not_just_the_first(tmp_path):
    unit_path = _write_unit(tmp_path, [
        {"kind": "apparatus", "path": "missing-one.md"},
        {"kind": "apparatus", "path": "missing-two.md"},
    ])
    out_dir = tmp_path / "out"
    timing_log = tmp_path / "timings.jsonl"

    exit_code, findings, pdf_path = build_unit(unit_path, out_dir, timing_log=timing_log)

    assert exit_code == 1
    assert pdf_path is None
    read_findings = [f for f in findings if f.check == "component-read"]
    messages = " ".join(f.message for f in read_findings)
    assert "missing-one.md" in messages
    assert "missing-two.md" in messages

    # the assemble stage still completed (and was timed) rather than
    # aborting on the first missing file
    rows = [json.loads(l) for l in timing_log.read_text().splitlines()]
    assemble_rows = [r for r in rows if r["stage"] == "assemble"]
    assert assemble_rows and not assemble_rows[0]["failed"]


def test_build_unit_stops_before_render_on_error_finding(tmp_path):
    (tmp_path / "intro.md").write_text("TODO: fill this in\n")
    unit_path = _write_unit(tmp_path, [
        {"kind": "apparatus", "path": "intro.md"},
    ])
    out_dir = tmp_path / "out"
    timing_log = tmp_path / "timings.jsonl"

    exit_code, findings, pdf_path = build_unit(unit_path, out_dir, timing_log=timing_log)

    assert exit_code == 1
    assert pdf_path is None
    assert not out_dir.exists() or not list(out_dir.iterdir())
    assert any(f.check == "placeholder" for f in findings)


def test_load_unit_rejects_manifest_missing_required_field(tmp_path):
    unit_path = tmp_path / "unit.yaml"
    unit_path.write_text(yaml.safe_dump({"id": "x", "title": "X", "components": []}))
    with pytest.raises(UnitError):
        load_unit(unit_path)


def test_build_unit_defaults_output_and_timing_log_to_content_dir_not_cwd(tmp_path, monkeypatch):
    content_dir = tmp_path / "content"
    content_dir.mkdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    case = _write_case_component(content_dir)
    unit_path = _write_unit(content_dir, [case])

    exit_code, findings, pdf_path = build_unit(unit_path)  # no out_dir, no timing_log

    assert exit_code == 0
    assert pdf_path == content_dir / "build" / "part00.pdf"
    assert pdf_path.exists()
    assert (content_dir / "build" / "timings.jsonl").exists()
    # nothing was written beside the process's cwd
    assert not (elsewhere / "build").exists()
    assert default_out_dir(unit_path) == content_dir.resolve() / "build"


def test_build_unit_stamps_every_row_with_the_invocations_run_id(tmp_path):
    case = _write_case_component(tmp_path)
    unit_path = _write_unit(tmp_path, [case])
    out_dir = tmp_path / "out"
    timing_log = tmp_path / "timings.jsonl"

    build_unit(unit_path, out_dir, timing_log=timing_log)
    build_unit(unit_path, out_dir, timing_log=timing_log)

    rows = [json.loads(l) for l in timing_log.read_text().splitlines()]
    assert len(rows) == 10  # 5 stages x 2 invocations
    first_run, second_run = rows[:5], rows[5:]
    first_ids = {r["run_id"] for r in first_run}
    second_ids = {r["run_id"] for r in second_run}
    # every row within one invocation shares one run_id...
    assert len(first_ids) == 1
    assert len(second_ids) == 1
    # ...and the two invocations are distinguishable from each other
    assert first_ids != second_ids
