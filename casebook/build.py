"""Orchestrate a full unit build: load manifest, assemble, verify, render.

Owns the sequencing decisions `casebook build` depends on:

- Verify before render wherever possible. Rendering a unit whose
  components are missing or broken wastes time and produces a misleading
  PDF, so component inventory / placeholder checks (`verify_unit`) and
  per-case provenance checks (`verify_case`) run first and can abort the
  build before a PDF is ever written. `verify_pdf` is necessarily the
  exception -- it can only run against a rendered PDF.
- Report every finding, not just the first. Someone fixing a unit wants
  the whole list in one pass.
- Every phase is wrapped in `timing.stage(...)` so a build's timing log is
  complete even when the build aborts partway through.
"""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import yaml

from casebook.assemble import assemble
from casebook.render import render_pdf
from casebook.specs import load_spec
from casebook.timing import stage
from casebook.verify import Finding, verify_case, verify_pdf, verify_unit

UNIT_SCHEMA_PATH = Path(__file__).parent / "schemas" / "unit.schema.json"


class UnitError(ValueError):
    """Raised when a unit manifest fails schema validation."""


def _unit_schema() -> dict:
    return json.loads(UNIT_SCHEMA_PATH.read_text())


def load_unit(path: Path) -> dict:
    unit = yaml.safe_load(Path(path).read_text())
    validator = jsonschema.Draft202012Validator(_unit_schema())
    errors = sorted(validator.iter_errors(unit), key=lambda e: list(e.path))
    if errors:
        lines = [
            f"  at {'/'.join(str(p) for p in e.absolute_path) or '(root)'}: {e.message}"
            for e in errors
        ]
        raise UnitError("Unit manifest failed validation:\n" + "\n".join(lines))
    return unit


def build_unit(
    unit_path: Path, out_dir: Path, timing_log: Path | None = None
) -> tuple[int, list[Finding], Path | None]:
    """Build one unit end to end.

    Returns (exit_code, findings, pdf_path). `pdf_path` is None when the
    build stopped before rendering (an error-severity finding surfaced by
    the pre-render verification). `exit_code` is 0 unless at least one
    finding is `error` severity -- warnings never fail a build.
    """
    unit_path = Path(unit_path)
    content_dir = unit_path.parent

    # The unit id -- the identifier every later stage is timed under -- only
    # exists once the manifest has been loaded and validated, so this first
    # stage (load + validate) is timed under the manifest's filename stem
    # instead. Restructuring to learn the id earlier would mean parsing the
    # manifest ahead of validating it, which defeats the point of validating.
    with stage("load", unit_path.stem, log_path=timing_log):
        unit = load_unit(unit_path)
    unit_id = unit["id"]

    findings: list[Finding] = []
    components: dict[str, str] = {}
    pieces: list[str] = []
    cases: list[tuple[dict, str]] = []  # (spec, raw) pairs, verified separately below

    with stage("assemble", unit_id, log_path=timing_log):
        for component in unit["components"]:
            path = component["path"]
            try:
                if component["kind"] == "case":
                    spec = load_spec(content_dir / path)
                    raw = (content_dir / component["raw"]).read_text()
                    result = assemble(spec, raw)
                    text = result.markdown
                    cases.append((spec, raw))
                else:
                    text = (content_dir / path).read_text()
            except OSError as exc:
                # Missing or unreadable component files are the most likely
                # real-world failure (content not yet written) and must not
                # abort the whole build on the first one -- every component
                # is attempted, and each unreadable one becomes a Finding
                # like any other defect. Anything else (a malformed spec, a
                # bad anchor) is still a genuinely unexpected error and
                # propagates.
                findings.append(
                    Finding(
                        "component-read", "error",
                        f"component {path!r} could not be read: {exc}",
                    )
                )
                continue
            components[path] = text
            pieces.append(text)

        markdown = "\n\n".join(p.strip() for p in pieces if p.strip())

    with stage("verify", unit_id, log_path=timing_log):
        for spec, raw in cases:
            findings.extend(verify_case(spec, raw))
        findings.extend(verify_unit(unit, components))

    if any(f.severity == "error" for f in findings):
        return 1, findings, None

    out_path = Path(out_dir) / f"{unit_id}.pdf"
    with stage("render", unit_id, log_path=timing_log):
        render_pdf(markdown, out_path, unit["title"], unit["version"], base_dir=content_dir)

    with stage("verify_pdf", unit_id, log_path=timing_log):
        findings.extend(verify_pdf(out_path, markdown))

    exit_code = 1 if any(f.severity == "error" for f in findings) else 0
    return exit_code, findings, out_path
