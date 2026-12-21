"""Locate and run the Typst CLI against the vendored fonts only."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

TYPST_MIN_VERSION = (0, 15, 1)
FONT_DIR = Path(__file__).resolve().parent.parent / "fonts"


class TypstMissing(RuntimeError):
    """The typst executable is absent or older than TYPST_MIN_VERSION."""


class TypstError(RuntimeError):
    """typst compile exited non-zero; the message is its stderr."""


def _version(exe: str) -> tuple[int, ...]:
    out = subprocess.run([exe, "--version"], check=False,
                         capture_output=True, text=True).stdout
    try:
        return tuple(int(p) for p in out.split()[1].split(".")[:3])
    except (IndexError, ValueError):
        return ()


def find_typst() -> Path:
    exe = shutil.which("typst")
    if exe is None:
        raise TypstMissing("typst not found on PATH; install it with: "
                           "brew install typst")
    ver = _version(exe)
    if ver < TYPST_MIN_VERSION:
        want = ".".join(map(str, TYPST_MIN_VERSION))
        raise TypstMissing(f"typst {want} or newer is required (found "
                           f"{'.'.join(map(str, ver)) or 'unknown'}); "
                           "upgrade with: brew upgrade typst")
    return Path(exe)


def _input_args(inputs: dict[str, str] | None) -> list[str]:
    """`--input key=value` pairs (the editorial options the template reads
    through `sys.inputs`)."""
    return [arg for key, value in sorted((inputs or {}).items())
            for arg in ("--input", f"{key}={value}")]


def compile_typst(source: Path, out_pdf: Path, root: Path,
                  inputs: dict[str, str] | None = None) -> list[str]:
    """Compile source to out_pdf. Fonts come only from FONT_DIR plus the
    faces embedded in Typst itself (Libertinus Serif); system fonts are
    ignored, so the macOS "Baskerville" can never be picked up.

    Returns Typst's warnings (each "warning: ..." block of its stderr,
    which a successful compile used to discard)."""
    cmd = [str(find_typst()), "compile", "--root", str(root),
           "--font-path", str(FONT_DIR), "--ignore-system-fonts",
           *_input_args(inputs), str(source), str(out_pdf)]
    proc = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if proc.returncode != 0:
        raise TypstError(proc.stderr)
    _reject_missing_glyphs(source, out_pdf)
    return _warnings(proc.stderr)


def eval_typst(source: Path, root: Path, expression: str,
               inputs: dict[str, str] | None = None):
    """Evaluate `expression` in the context of the compiled document
    `source` (`typst eval --in`, same fonts and root as compile_typst) and
    return the JSON-decoded value. Used to read labels' pages back."""
    import json
    cmd = [str(find_typst()), "eval", "--in", str(source), "--root", str(root),
           "--font-path", str(FONT_DIR), "--ignore-system-fonts",
           *_input_args(inputs), "--format", "json", expression]
    proc = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if proc.returncode != 0:
        raise TypstError(proc.stderr)
    return json.loads(proc.stdout)


def _warnings(stderr: str) -> list[str]:
    """Split Typst's stderr into one string per "warning:" block."""
    blocks: list[list[str]] = []
    for line in stderr.splitlines():
        if line.startswith("warning:"):
            blocks.append([line])
        elif blocks and line.strip():
            blocks[-1].append(line)
    return ["\n".join(b) for b in blocks]


def _reject_missing_glyphs(source: Path, pdf: Path) -> None:
    """Typst 0.15 does not fail on a character its font lacks, even with
    text(fallback: false): it draws .notdef and exits 0. That glyph reaches
    the PDF text layer as U+0000, so a NUL in any page means a missing
    glyph. Raise TypstError, naming page and context plus the suspect
    characters in the source (non-ASCII, absent from Baskervville)."""
    import pymupdf
    hits = []
    with pymupdf.open(pdf) as doc:
        for pno, page in enumerate(doc, 1):
            text = page.get_text()
            i = text.find("\x00")
            if i >= 0:
                ctx = text[max(0, i - 25):i + 25].replace("\x00", "<?>")
                hits.append(f"page {pno}: ...{ctx.strip()}...")
    if not hits:
        return
    suspects = ""
    try:
        base = pymupdf.Font(fontfile=str(FONT_DIR / "Baskervville[wght].ttf"))
        chars = sorted({c for c in source.read_text(encoding="utf-8")
                        if ord(c) > 127 and not base.has_glyph(ord(c))})
        suspects = " Suspect characters in source: " + ", ".join(
            f"{c} (U+{ord(c):04X})" for c in chars) if chars else ""
    except Exception:
        pass
    raise TypstError("missing glyph in output (the font lacks a character "
                     "used in the text)." + suspects + " "
                     + "; ".join(hits[:5]))
