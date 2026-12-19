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
import uuid
from pathlib import Path

import jsonschema
import yaml

from casebook.assemble import assemble
from casebook.render import render_pdf
from casebook.specs import load_spec
from casebook.timing import stage as _stage
from casebook.verify import Finding, verify_case, verify_figures, verify_pdf, verify_unit

RENDERERS = ("typst", "reportlab")
UNIT_SCHEMA_PATH = Path(__file__).parent / "schemas" / "unit.schema.json"


class UnitError(ValueError):
    """Raised when a unit manifest fails schema validation."""


def _unit_schema() -> dict:
    return json.loads(UNIT_SCHEMA_PATH.read_text())


def default_out_dir(unit_path: Path) -> Path:
    """Default build output directory: alongside the manifest, not wherever
    the process happens to be running from. A build must be self-contained
    relative to its content -- `casebook build` invoked from an unrelated
    cwd must still put the PDF and timing log under the content tree, not
    scattered beside wherever the operator's shell happened to be standing."""
    return Path(unit_path).resolve().parent / "build"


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
    unit_path: Path,
    out_dir: Path | None = None,
    timing_log: Path | None = None,
    run_id: str | None = None,
    renderer: str = "typst",
    kdp: bool = False,
) -> tuple[int, list[Finding], Path | None]:
    """Build one unit end to end.

    `out_dir` defaults to `default_out_dir(unit_path)` (content-relative,
    not cwd-relative) when not given. `timing_log` defaults to
    `out_dir / "timings.jsonl"` -- inside whichever `out_dir` is actually in
    effect, so a build's timing log always lives with its own output.

    `run_id` stamps every stage row this call writes, so rows from one
    invocation are identifiable as a set even though the log is append-only
    and accumulates across every build ever run against it. Defaults to a
    fresh UUID when not given (e.g. by a caller that doesn't need to
    correlate this run's rows against anything else); `cli.py` passes its
    own so it can print a this-run summary alongside the lifetime one.

    `renderer` is "typst" (the default KDP-ready book) or "reportlab" (the
    legacy back end, kept for one release). `kdp` strips the draft line and
    all metadata, links and bookmarks from the Typst PDF; it has no meaning
    for ReportLab. Every timing row records the renderer. A missing or too-old
    Typst raises `TypstMissing`, a failed compile `TypstError`; `cli.py`
    reports both as clean one-line failures.

    Returns (exit_code, findings, pdf_path). `pdf_path` is None when the
    build stopped before rendering (an error-severity finding surfaced by
    the pre-render verification). `exit_code` is 0 unless at least one
    finding is `error` severity -- warnings never fail a build.
    """
    if renderer not in RENDERERS:
        raise ValueError(f"unknown renderer {renderer!r}; choose from {', '.join(RENDERERS)}")
    if kdp and renderer != "typst":
        raise ValueError("--kdp needs the typst renderer")
    unit_path = Path(unit_path).resolve()
    content_dir = unit_path.parent
    out_dir = Path(out_dir) if out_dir is not None else default_out_dir(unit_path)
    timing_log = Path(timing_log) if timing_log is not None else out_dir / "timings.jsonl"
    run_id = run_id or uuid.uuid4().hex

    def stage(name, unit, log_path, run_id):
        return _stage(name, unit, log_path=log_path, run_id=run_id, renderer=renderer)

    # The unit id -- the identifier every later stage is timed under -- only
    # exists once the manifest has been loaded and validated, so this first
    # stage (load + validate) is timed under the manifest's filename stem
    # instead. Restructuring to learn the id earlier would mean parsing the
    # manifest ahead of validating it, which defeats the point of validating.
    with stage("load", unit_path.stem, log_path=timing_log, run_id=run_id):
        unit = load_unit(unit_path)
    unit_id = unit["id"]

    findings: list[Finding] = []
    components: dict[str, str] = {}
    pieces: list[str] = []
    cases: list[tuple[dict, str]] = []  # (spec, raw) pairs, verified separately below
    audits: list[dict] = []

    with stage("assemble", unit_id, log_path=timing_log, run_id=run_id):
        for component in unit["components"]:
            path = component["path"]
            try:
                if component["kind"] == "case":
                    spec = load_spec(content_dir / path)
                    raw = (content_dir / component["raw"]).read_text()
                    result = assemble(spec, raw)
                    text = result.markdown
                    cases.append((spec, raw))
                    audits.append(
                        {"component": path, "case_id": spec.get("id"), **result.audit}
                    )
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

    # Persist the assembly audit beside the PDF. It records what each case
    # kept, omitted, inserted -- and, critically, every `fixes` rewrite
    # applied to the raw text. That record used to be computed and thrown
    # away, which made the one unbounded rewrite channel in a spec leave no
    # trace after the run. Written before the error gate below, so an
    # aborted build still leaves the record an operator needs to debug it.
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    audit_path = out_dir / f"{unit_id}.audit.json"
    audit_path.write_text(
        json.dumps(
            {"unit": unit_id, "run_id": run_id, "cases": audits}, indent=2
        )
    )

    with stage("verify", unit_id, log_path=timing_log, run_id=run_id):
        for spec, raw in cases:
            findings.extend(verify_case(spec, raw))
        findings.extend(verify_unit(unit, components))
        findings.extend(verify_figures(components, content_dir))

    if any(f.severity == "error" for f in findings):
        return 1, findings, None

    out_path = Path(out_dir) / f"{unit_id}.pdf"
    with stage("render", unit_id, log_path=timing_log, run_id=run_id):
        if renderer == "typst":
            from casebook.typst.render import render_typst_pdf
            typst_warnings: list[str] = []
            render_typst_pdf(markdown, out_path, unit["title"], unit["version"],
                             base_dir=content_dir, kdp=kdp, warnings=typst_warnings)
            findings.extend(
                Finding("typst-warning", "warning", w) for w in typst_warnings
            )
        else:
            render_pdf(markdown, out_path, unit["title"], unit["version"],
                       base_dir=content_dir)

    with stage("verify_pdf", unit_id, log_path=timing_log, run_id=run_id):
        findings.extend(verify_pdf(out_path, markdown, renderer=renderer))

    exit_code = 1 if any(f.severity == "error" for f in findings) else 0
    return exit_code, findings, out_path
