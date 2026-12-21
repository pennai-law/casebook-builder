"""Build a real wheel, install it into a real venv, and run a real build.

Every other test in this suite runs from the repo tree, where the schemas
and the fonts are on disk whether or not the packaging declares them. That
is how a wheel came to ship an engine that died on `validate_spec`'s first
call (no `casebook/schemas/*.json`) and could not register a font (FONT_DIR
pointed outside the package). Only an install can catch that, so this test
does the install.

The venv is created with --system-site-packages and the wheel installed
with --no-deps, so no dependency is downloaded. If the test interpreter
is itself in a venv, the package directories of the existing dependencies
are exposed explicitly to the child. The engine must still import from
the child venv, and the wheel must contain the required resources.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent

# With PYTHONPATH pointing at the repo (as README.md instructs, since the
# package isn't installed), the repo's own *.egg-info/ makes
# importlib.metadata.version("casebook-builder") resolve even though
# nothing is installed in the subprocess's environment. pip then judges the
# requirement already satisfied and skips the install, so venv/bin/casebook
# never gets written. Every subprocess this test spawns must run without
# PYTHONPATH so the install actually happens regardless of the caller's
# environment.
CLEAN_ENV = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}

RAW = (
    "Justice NELSON delivered the opinion of the court.\n\n"
    "The suit concerned doorknobs.\n"
)

SPEC = {
    "id": "hotchkiss",
    "case_name": "Hotchkiss v. Greenwood",
    "citation": "52 U.S. 248",
    "source": {"provider": "cap", "retrieved": "2026-08-14",
               "rights": "judicial-opinion"},
    "status": "draft",
    "blocks": [{"type": "keep", "start": "Justice NELSON", "end": "doorknobs."}],
}

UNIT = {
    "id": "part00",
    "title": "Part 0: Origins",
    "version": "v1",
    "components": [
        {"kind": "apparatus", "path": "intro.md", "rights": "original-authored"},
        {"kind": "case", "path": "spec.json", "raw": "raw.txt",
         "rights": "judicial-opinion"},
    ],
}


def _build_wheel(dest: Path) -> Path:
    # Build from a clean copy, not the repo tree: setuptools reuses a stale
    # `build/lib` when it finds one, which can smuggle files into the wheel
    # that the current layout would not put there -- exactly the false pass
    # this test exists to prevent. It also keeps the repo free of build
    # droppings. --no-cache-dir for the same reason: pip will otherwise
    # hand back a previously built wheel for the same source.
    src = dest / "src"
    shutil.copytree(
        REPO_ROOT, src,
        ignore=shutil.ignore_patterns(
            ".git", "__pycache__", ".pytest_cache", "*.egg-info", "build",
            ".superpowers",
        ),
    )
    subprocess.run(
        [sys.executable, "-m", "pip", "wheel", "--no-deps",
         "--no-build-isolation", "--no-cache-dir", "-w", str(dest), str(src)],
        check=True, capture_output=True, text=True, env=CLEAN_ENV,
    )
    wheels = list(dest.glob("casebook_builder-*.whl"))
    assert len(wheels) == 1, f"expected one wheel, got {wheels}"
    return wheels[0]


@pytest.fixture(scope="module")
def wheel(tmp_path_factory):
    return _build_wheel(tmp_path_factory.mktemp("wheelhouse"))


def test_wheel_contains_the_schemas_and_the_fonts_and_their_licence(wheel):
    names = set(zipfile.ZipFile(wheel).namelist())
    assert "casebook/schemas/case-spec.schema.json" in names
    assert "casebook/schemas/unit.schema.json" in names
    assert "casebook/typst/book.typ" in names
    # `casebook cover`: its template and the cover: block schema
    assert "casebook/typst/cover.typ" in names
    assert "casebook/schemas/cover.schema.json" in names
    # the copyright-page credit icon
    assert "casebook/assets/casebook-builder-icon-mono.svg" in names
    # the Typst book's OFL fonts and their licence travel together
    assert "casebook/fonts/Baskervville[wght].ttf" in names
    assert "casebook/fonts/OFL.txt" in names
    # the legacy ReportLab renderer and its TeX Gyre fonts are gone
    assert not any("texgyre" in n or "GUST" in n for n in names)
    assert "casebook/render.py" not in names
    # PEP 639: LICENSE and NOTICE travel in the wheel's dist-info
    assert any(n.endswith(".dist-info/licenses/LICENSE") for n in names)
    assert any(n.endswith(".dist-info/licenses/NOTICE") for n in names)
    meta = next(zipfile.ZipFile(wheel).read(n).decode() for n in names
                if n.endswith(".dist-info/METADATA"))
    assert "License-Expression: MIT" in meta


@pytest.mark.requires_typst
def test_a_build_runs_from_an_installed_wheel(wheel, tmp_path):
    venv = tmp_path / "venv"
    subprocess.run(
        [sys.executable, "-m", "venv", "--system-site-packages", str(venv)],
        check=True, capture_output=True, text=True, env=CLEAN_ENV,
    )
    bin_dir = venv / ("Scripts" if sys.platform == "win32" else "bin")
    interpreter = bin_dir / ("python.exe" if sys.platform == "win32" else "python")
    # A child venv does not inherit its parent's venv site-packages, even
    # with --system-site-packages. Expose the already installed dependency
    # directories without passing the repo/PYTHONPATH or contacting pip's index.
    purelib = subprocess.check_output(
        [str(interpreter), "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        env=CLEAN_ENV, text=True,
    ).strip()
    dependency_paths = []
    for name in ("requests", "jsonschema", "referencing", "yaml", "pymupdf"):
        dependency = importlib.util.find_spec(name)
        assert dependency is not None and dependency.origin
        directory = str(Path(dependency.origin).resolve().parent.parent)
        if directory not in dependency_paths:
            dependency_paths.append(directory)
    # Preserve the test interpreter's module search order (for example,
    # native modules available in system site-packages must precede a
    # pure-Python compatibility directory for another interpreter).
    ordered_paths = list(dict.fromkeys(str(Path(path).resolve()) for path in sys.path
                                      if path and str(Path(path).resolve()) in dependency_paths))
    (Path(purelib) / "test-dependencies.pth").write_text("\n".join(ordered_paths) + "\n")
    subprocess.run(
        [str(interpreter), "-m", "pip", "install", "--force-reinstall", "--no-deps",
         "--no-index", str(wheel)],
        check=True, capture_output=True, text=True, env=CLEAN_ENV,
    )
    installed = subprocess.check_output(
        [str(interpreter), "-c", "import casebook; print(casebook.__file__)"],
        env=CLEAN_ENV, cwd=tmp_path, text=True,
    ).strip()
    assert Path(installed).resolve().is_relative_to(venv.resolve())

    content = tmp_path / "content"
    content.mkdir()
    (content / "spec.json").write_text(json.dumps(SPEC))
    (content / "raw.txt").write_text(RAW)
    (content / "intro.md").write_text("## Introductory Note\n\nSome apparatus text.\n")
    (content / "unit.yaml").write_text(yaml.safe_dump(UNIT))

    # Run from a directory that is neither the repo nor the content dir, so
    # nothing can be found by accident.
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    proc = subprocess.run(
        [str(bin_dir / "casebook"), "build", str(content / "unit.yaml")],
        cwd=elsewhere, capture_output=True, text=True, env=CLEAN_ENV,
    )

    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    pdf = content / "build" / "part00.pdf"
    assert pdf.exists() and pdf.stat().st_size > 1000
    assert (content / "build" / "part00.audit.json").exists()
    assert (content / "build" / "part00.current.json").exists()


def test_project_metadata_for_public_release():
    import tomllib
    meta = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())["project"]
    assert meta["readme"] == "README.md"
    assert meta["license"] == "MIT"
    assert meta["license-files"] == ["LICENSE", "NOTICE"]
    assert {"name": "Penn Carey Law AI Project"} in meta["authors"]
    assert meta["urls"]["Homepage"] == "https://pennai.law/casebook"
    assert meta["urls"]["Repository"] == "https://github.com/pennai-law/casebook-builder"


def test_distribution_name_and_version_match_the_release():
    import tomllib
    from casebook import __version__
    meta = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())["project"]
    assert meta["name"] == "casebook-builder"
    assert meta["version"] == __version__ == "1.1.0"
    assert "## 1.1.0\n" in (REPO_ROOT / "CHANGELOG.md").read_text()
    assert (REPO_ROOT / "README.md").read_text().startswith("# Casebook Builder")
    deps = meta["dependencies"]
    assert not any(d.startswith("reportlab") for d in deps)
    assert any(d.startswith("referencing") for d in deps)
    assert "pymupdf>=1.24.3" in deps
    build = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())["build-system"]
    assert build["requires"] == ["setuptools>=77"]
