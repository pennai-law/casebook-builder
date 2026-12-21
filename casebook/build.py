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

import dataclasses
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import jsonschema
import yaml

from casebook.assemble import AssembleResult, assemble
from casebook.editorial import EditorialOptions, resolve, validator_for
from casebook.figures import IMAGE_RE
from casebook.specs import validate_spec
from casebook.timing import stage as _stage
from casebook.verify import Finding, verify_case, verify_figures, verify_pdf, verify_unit

RENDERERS = ("typst",)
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
    return _parse_unit(Path(path).read_bytes())


def _parse_unit(source: bytes) -> dict:
    unit = yaml.safe_load(source)
    validator = validator_for(_unit_schema())
    errors = sorted(validator.iter_errors(unit), key=lambda e: list(e.path))
    if errors:
        lines = [
            f"  at {'/'.join(str(p) for p in e.absolute_path) or '(root)'}: {e.message}"
            for e in errors
        ]
        raise UnitError("Unit manifest failed validation:\n" + "\n".join(lines))
    return unit


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_hash(path: Path) -> str:
    return _sha256(path.read_bytes())


def _atomic_json(path: Path, value: dict) -> None:
    data = json.dumps(value, indent=2, ensure_ascii=False) + "\n"
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=".publish-", delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(data)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _staged_copy(source: Path, directory: Path) -> Path:
    fd, name = tempfile.mkstemp(dir=directory, prefix=".publish-")
    os.close(fd)
    temporary = Path(name)
    try:
        shutil.copyfile(source, temporary)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return temporary


@contextmanager
def _publication_lock(path: Path):
    # The teaching repository runs on macOS and Linux. Use an OS-held lock
    # so interruption cannot leave a stale, permanently locked release.
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.write(b"0")
            handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def _engine_identity(renderer: str) -> dict:
    # Also works from a wheel (there may be no Git checkout). Include fonts,
    # schemas and templates, which affect the candidate and its rendering.
    package = Path(__file__).parent
    files = sorted(p for p in package.rglob("*") if p.is_file()
                   and "__pycache__" not in p.parts and p.suffix != ".pyc")
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.relative_to(package).as_posix().encode("utf-8"))
        digest.update(bytes.fromhex(_file_hash(path)))
    identity = {"renderer": renderer, "engine_sha256": digest.hexdigest()}
    if renderer == "typst":
        executable = shutil.which("typst")
        if executable:
            result = subprocess.run([executable, "--version"], capture_output=True,
                                    text=True, check=False)
            identity["renderer_version"] = result.stdout.strip()
    return identity


def _asset_snapshot(markdown: str, base_dir: Path) -> dict[Path, bytes]:
    assets = {}
    for line in markdown.splitlines():
        image = IMAGE_RE.match(line.strip())
        if image:
            path = (base_dir / image.group("src")).resolve()
            if path not in assets:
                assets[path] = path.read_bytes()
    return assets


def _changed_inputs(inputs: list[dict], content_dir: Path) -> list[Finding]:
    findings = []
    for entry in inputs:
        path = content_dir / entry["path"]
        try:
            current = _file_hash(path)
        except OSError:
            current = None
        if current != entry["sha256"]:
            findings.append(Finding("source-changed", "error",
                                    f"input {entry['path']!r} changed during the build; rebuild from a stable snapshot"))
    return findings


_UNIT_ARTIFACTS = ((".pdf", True), (".audit.json", True), (".typ", False))


def _promote_verified(run_dir: Path, out_dir: Path, unit_id: str, pointer: dict,
                      artifacts=None) -> None:
    """Stage all aliases before changing them and commit the pointer last.

    Roll back alias changes if promotion raises. Even if a process is
    killed during promotion the old published manifest points to its
    intact immutable bundle, which is the authority for reading artifacts.
    """
    replacements: dict[Path, Path | None] = {}
    previous: dict[Path, Path | None] = {}
    applied: list[Path] = []
    try:
        # artifacts: (name in the run bundle, published name, required)
        if artifacts is None:
            artifacts = [(unit_id + suffix, unit_id + suffix, required)
                         for suffix, required in _UNIT_ARTIFACTS]
        for name, published, required in artifacts:
            source, target = run_dir / name, out_dir / published
            if not source.is_file() and required:
                raise FileNotFoundError(source)
            replacements[target] = _staged_copy(source, out_dir) if source.is_file() else None
            previous[target] = _staged_copy(target, out_dir) if target.is_file() else None
        for target, staged in replacements.items():
            if staged is not None:
                os.replace(staged, target)
            else:
                target.unlink(missing_ok=True)
            applied.append(target)
        _atomic_json(out_dir / f"{unit_id}.last-attempt.json", pointer)
        _atomic_json(out_dir / f"{unit_id}.current.json", pointer)
    except BaseException:
        for target in reversed(applied):
            old = previous[target]
            if old is None:
                target.unlink(missing_ok=True)
            else:
                os.replace(old, target)
        raise
    finally:
        for path in (*replacements.values(), *previous.values()):
            if path is not None:
                path.unlink(missing_ok=True)


def _complete_run(run_dir: Path, out_dir: Path, unit_id: str, record: dict,
                  artifacts=None) -> None:
    """Write the immutable run manifest and publish only verified bundles."""
    _atomic_json(run_dir / "run.json", record)
    pointer = {"run_id": record["run_id"], "status": record["status"],
               "run": (run_dir / "run.json").relative_to(out_dir).as_posix()}
    with _publication_lock(out_dir / f".{unit_id}.publish.lock"):
        if record["status"] == "verified":
            _promote_verified(run_dir, out_dir, unit_id, pointer, artifacts)
        else:
            _atomic_json(out_dir / f"{unit_id}.last-attempt.json", pointer)


def join_pieces(texts) -> str:
    """The unit candidate: each component's text stripped, joined by one
    blank line, empty components dropped."""
    return "\n\n".join(p.strip() for p in texts if p.strip())


class AssembledUnit:
    """One unit's assembled components, in manifest order.

    `pieces` is [(component, text)] for every component that could be read
    (a path listed twice appears twice); `components` maps path to text, as
    `verify_unit` expects. `markdown` is the unit candidate, exactly as
    `build_unit` writes it.
    """

    def __init__(self, unit: dict, options: EditorialOptions | None = None):
        self.unit = unit
        # The resolved book and part options every case was assembled
        # under; verification reads the same object.
        self.options = options if options is not None else resolve(unit.get("editorial"))
        self.pieces: list[tuple[dict, str]] = []
        self.components: dict[str, str] = {}
        self.cases: list[tuple[dict, str, AssembleResult]] = []
        self.audits: list[dict] = []

    @property
    def markdown(self) -> str:
        return join_pieces(text for _component, text in self.pieces)


def assemble_components(unit: dict, content_dir: Path, read_source, findings: list[Finding],
                        options: EditorialOptions | None = None) -> AssembledUnit:
    """Assemble every component of `unit` (paths relative to `content_dir`).

    `read_source(name, kind) -> bytes` reads and records each input. A
    component that cannot be read is reported in `findings` and skipped.
    Shared by `build_unit` and the volume build, so the anchor walk and the
    audit record exist once. `options` are the resolved book and part
    editorial options (default: the unit's own block over the neutral
    preset); each case spec's block applies on top.
    """
    result_unit = AssembledUnit(unit, options)
    for component in unit["components"]:
        path = component["path"]
        try:
            if component["kind"] == "case":
                spec_source = read_source(path, "spec")
                spec = json.loads(spec_source)
                validate_spec(spec)
                raw_source = read_source(component["raw"], "raw")
                raw = raw_source.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
                result = assemble(spec, raw, result_unit.options)
                text = result.markdown
                result_unit.cases.append((spec, raw, result))
                result_unit.audits.append({"component": path, "case_id": spec.get("id"),
                                           **result.audit,
                                           "raw_file_sha256": _sha256(raw_source),
                                           "spec_file_sha256": _sha256(spec_source),
                                           "candidate_sha256": _sha256(text.encode("utf-8"))})
            else:
                text = read_source(path, component["kind"]).decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
        except OSError as exc:
            findings.append(Finding("component-read", "error",
                                    f"component {path!r} could not be read: {exc}"))
            continue
        result_unit.components[path] = text
        result_unit.pieces.append((component, text))
    return result_unit


def verify_components(unit: dict, assembled: AssembledUnit, content_dir: Path) -> list[Finding]:
    """The pre-render checks for one assembled unit: provenance of every
    case, the component inventory and placeholder gate, and figures."""
    findings: list[Finding] = []
    for spec, raw, result in assembled.cases:
        findings.extend(verify_case(spec, raw, candidate=result, options=assembled.options))
    findings.extend(verify_unit(unit, assembled.components, assembled.options))
    findings.extend(verify_figures(assembled.components, content_dir))
    return findings


def _parent_volumes(unit_path: Path) -> tuple[list[tuple[Path, bytes, dict]], list[tuple[Path, str]]]:
    """The volume manifests beside `unit_path` whose `parts:` names it, in
    either entry form (`part.yaml` or `{unit: part.yaml, ...}`, read with
    the volume module's own `part_manifest`).

    Returns (volumes, malformed). A sibling that names the unit is then
    validated with the volume parser on the same bytes: a valid one is in
    `volumes` as (path, bytes, manifest); one that fails validation is in
    `malformed` as (path, reason) and contributes nothing. A sibling that
    does not parse, is not a mapping with a `parts` list, or does not name
    the unit is skipped silently: a unit build must not fail on an
    unrelated file."""
    from casebook.volume import VolumeError, _parse_volume, part_manifest
    unit_path = Path(unit_path).resolve()
    volumes, malformed = [], []
    for candidate in sorted(unit_path.parent.glob("*.yaml")):
        if candidate.resolve() == unit_path:
            continue
        try:
            source = candidate.read_bytes()
            data = yaml.safe_load(source)
        except (OSError, yaml.YAMLError):
            continue
        if not isinstance(data, dict) or not isinstance(data.get("parts"), list):
            continue
        names = [part_manifest(p) for p in data["parts"]]
        if not any(n is not None and (candidate.parent / n).resolve() == unit_path for n in names):
            continue
        try:
            volumes.append((candidate, source, _parse_volume(source)))
        except VolumeError as exc:
            malformed.append((candidate, str(exc)))
    return volumes, malformed


def _volume_editorial(unit_path: Path) -> dict | None:
    """The `editorial:` block of the one valid volume manifest beside
    `unit_path` that lists it among its parts, so a unit built alone gets
    the book's options. None when no valid volume names it, or when more
    than one does (build_unit warns: it cannot tell which book's style is
    meant)."""
    volumes, _ = _parent_volumes(unit_path)
    return volumes[0][2].get("editorial") if len(volumes) == 1 else None


def build_unit(
    unit_path: Path,
    out_dir: Path | None = None,
    timing_log: Path | None = None,
    run_id: str | None = None,
    renderer: str = "typst",
    kdp: bool = False,
    preset: str | None = None,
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

    `renderer` is "typst", the only back end (the legacy ReportLab one has
    been removed; the parameter stays so callers that pass it keep working).
    `kdp` strips the draft line and all metadata, links and bookmarks from
    the PDF and runs KDP print preflight. Every timing row records the
    renderer. A missing or too-old
    Typst raises `TypstMissing`, a failed compile `TypstError`; `cli.py`
    reports both as clean one-line failures.

    The unit's `editorial:` block applies over its preset (neutral when it
    names none); `preset` replaces the preset for this run (the CLI's
    `--preset`), the block's explicit keys still applying on top.

    Returns (exit_code, findings, pdf_path). `pdf_path` is None when the
    build fails verification. For a successful build it points to the
    immutable run bundle; `<unit>.pdf` remains a convenience copy, and
    `<unit>.current.json` identifies the authoritative bundle. A failed
    build retains its diagnostic bundle without replacing a successful one.
    """
    if renderer not in RENDERERS:
        raise ValueError(f"unknown renderer {renderer!r}; choose from {', '.join(RENDERERS)}")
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
        unit_source = unit_path.read_bytes()
        unit = _parse_unit(unit_source)
    unit_id = unit["id"]
    # A part built alone takes its book's editorial block from the one
    # volume manifest beside it that lists it; with two or more it takes
    # none and warns, rather than guess which book's style is meant.
    volumes, malformed = _parent_volumes(unit_path)
    volume_notes: list[Finding] = [
        Finding("volume-invalid", "warning",
                f"{path.name} lists this unit in parts: but is not a valid volume manifest, "
                f"so its editorial block is ignored: {reason}")
        for path, reason in malformed]
    volume_editorial = None
    if len(volumes) == 1:
        volume_editorial = volumes[0][2].get("editorial")
    elif len(volumes) > 1:
        names = ", ".join(v[0].name for v in volumes)
        volume_notes.append(Finding(
            "volume-ambiguous", "warning",
            f"{len(volumes)} volume manifests list this unit ({names}); using none of their "
            f"editorial blocks -- pass --preset or set the unit's own editorial block"))
    options = resolve(volume_editorial, unit.get("editorial"), preset_override=preset)

    out_dir.mkdir(parents=True, exist_ok=True)
    # run_id is caller metadata; generate our own safe, collision-resistant
    # directory name even when two invocations deliberately reuse run_id.
    run_dir = out_dir / "runs" / unit_id / uuid.uuid4().hex
    run_dir.mkdir(parents=True)
    record = {
        "unit": unit_id, "title": unit["title"], "version": unit["version"],
        "run_id": run_id, "status": "started",
        "started": datetime.now(timezone.utc).isoformat(), "kdp": kdp,
        "editorial": dataclasses.asdict(options),
        "engine": _engine_identity(renderer),
        "inputs": [{"path": unit_path.name, "kind": "manifest",
                    "sha256": _sha256(unit_source)}],
    }
    if len(volumes) == 1:
        record["inputs"].append({"path": volumes[0][0].name, "kind": "volume-manifest",
                                 "sha256": _sha256(volumes[0][1])})
    _atomic_json(run_dir / "run.json", record)
    findings: list[Finding] = list(volume_notes)
    assets: dict[Path, bytes] = {}
    markdown_path = run_dir / f"{unit_id}.md"
    audit_path = run_dir / f"{unit_id}.audit.json"
    out_path = run_dir / f"{unit_id}.pdf"

    def finish(status: str) -> None:
        record["status"] = status
        record["finished"] = datetime.now(timezone.utc).isoformat()
        record["findings"] = [f._asdict() for f in findings]
        record["artifacts"] = {
            path.name: {"sha256": _file_hash(path), "bytes": path.stat().st_size}
            for path in run_dir.iterdir() if path.is_file() and path.name != "run.json"
        }
        _complete_run(run_dir, out_dir, unit_id, record)

    def read_source(name: str, kind: str) -> bytes:
        data = (content_dir / name).read_bytes()
        record["inputs"].append({"path": name, "kind": kind,
                                 "sha256": _sha256(data)})
        return data

    try:
        with stage("assemble", unit_id, log_path=timing_log, run_id=run_id):
            assembled = assemble_components(unit, content_dir, read_source, findings, options)
            audits = assembled.audits
            markdown = assembled.markdown
            markdown_path.write_text(markdown, encoding="utf-8")
            record["candidate_sha256"] = _sha256(markdown.encode("utf-8"))
            _atomic_json(audit_path, {"unit": unit_id, "run_id": run_id,
                                      "candidate_sha256": record["candidate_sha256"],
                                      "cases": audits})

        with stage("verify", unit_id, log_path=timing_log, run_id=run_id):
            findings.extend(verify_components(unit, assembled, content_dir))
            if not any(f.severity == "error" for f in findings):
                assets = _asset_snapshot(markdown, content_dir)
                for path, data in assets.items():
                    record["inputs"].append({"path": os.path.relpath(path, content_dir),
                                             "kind": "figure", "sha256": _sha256(data)})

        if any(f.severity == "error" for f in findings):
            finish("failed")
            return 1, findings, None

        with stage("render", unit_id, log_path=timing_log, run_id=run_id):
            from casebook.typst.render import render_typst_pdf
            typst_warnings: list[str] = []
            render_typst_pdf(markdown, out_path, unit["title"], unit["version"],
                             base_dir=content_dir, kdp=kdp, warnings=typst_warnings,
                             asset_bytes=assets, strip_kdp=False, options=options)
            findings.extend(Finding("typst-warning", "warning", warning)
                            for warning in typst_warnings)

        with stage("verify_pdf", unit_id, log_path=timing_log, run_id=run_id):
            findings.extend(verify_pdf(out_path, markdown, renderer=renderer,
                                       base_dir=content_dir, asset_bytes=assets,
                                       require_footnote_links=True,
                                       options=options))
            if kdp and not any(f.severity == "error" for f in findings):
                # Verify live note links before removing them for print, then
                # recheck the actual stripped artifact that will be delivered.
                from casebook.typst.render import strip_for_kdp
                strip_for_kdp(out_path)
                findings.extend(verify_pdf(out_path, markdown, renderer=renderer,
                                           base_dir=content_dir, asset_bytes=assets,
                                           options=options))

        if kdp and not any(f.severity == "error" for f in findings):
            # The same KDP print preflight build-volume runs: its findings are
            # warnings on the build and its verdict is preflight.json's
            # `passed` and the run record's `preflight_passed`.
            from casebook.preflight import kdp_preflight
            with stage("preflight", unit_id, log_path=timing_log, run_id=run_id):
                pre = kdp_preflight(out_path, {}, trim=options.trim)
            passed = not any(f.severity == "error" for f in pre)
            _atomic_json(run_dir / "preflight.json",
                         {"pdf": out_path.name, "passed": passed,
                          "findings": [f._asdict() for f in pre]})
            record["preflight_passed"] = passed
            findings.extend(Finding(f.check, "warning", f"preflight: {f.message}") for f in pre)

        findings.extend(_changed_inputs(record["inputs"], content_dir))
        if _engine_identity(renderer) != record["engine"]:
            findings.append(Finding("engine-changed", "error",
                                    "engine or renderer changed during the build; rebuild from a stable revision"))
        if any(f.severity == "error" for f in findings):
            finish("failed")
            return 1, findings, None
        finish("verified")
        return 0, findings, out_path
    except Exception as exc:
        record["exception"] = f"{type(exc).__name__}: {exc}"
        finish("failed")
        raise
