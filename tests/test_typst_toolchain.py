"""Typst toolchain wrapper: version, font isolation, glyph and bold checks."""
import re
import subprocess

import fitz
import pytest

from casebook.typst.toolchain import (
    FONT_DIR, TYPST_MIN_VERSION, TypstError, TypstMissing, compile_typst,
    find_typst,
)


def _compile(tmp_path, body):
    src = tmp_path / "doc.typ"
    src.write_text(body, encoding="utf-8")
    out = tmp_path / "doc.pdf"
    compile_typst(src, out, tmp_path)
    return out


@pytest.mark.requires_typst
def test_find_typst_version():
    exe = find_typst()
    text = subprocess.run([str(exe), "--version"], capture_output=True,
                          text=True).stdout
    ver = tuple(int(x) for x in text.split()[1].split(".")[:3])
    assert ver >= TYPST_MIN_VERSION


def test_missing_typst_hint(monkeypatch):
    monkeypatch.setenv("PATH", "/nonexistent")
    with pytest.raises(TypstMissing, match="brew install typst"):
        find_typst()


def test_font_dir_has_vendored_fonts():
    assert (FONT_DIR / "Baskervville[wght].ttf").is_file()
    assert (FONT_DIR / "OFL.txt").is_file()


@pytest.mark.requires_typst
def test_compile_embeds_only_vendored_fonts(tmp_path):
    out = _compile(tmp_path,
                   '#set text(font: "Baskervville", fallback: false)\nHello world')
    fonts = fitz.open(out).get_page_fonts(0, full=True)
    assert fonts
    for _xref, ext, _typ, name, *_ in fonts:
        assert ext in ("ttf", "otf", "cff"), (name, ext)
        assert "Baskerville-" not in name  # the system face, single v
    assert any("Baskervville" in f[3] for f in fonts)


@pytest.mark.requires_typst
def test_em_dash_uses_embedded_libertinus(tmp_path):
    out = _compile(tmp_path,
                   '#set text(font: "Libertinus Serif", fallback: false)\na\u2014b')
    names = [f[3] for f in fitz.open(out).get_page_fonts(0, full=True)]
    assert any("Libertinus" in n for n in names), names


@pytest.mark.requires_typst
def test_missing_glyph_fails(tmp_path):
    # Baskervville has no kappa (verified with fontTools).
    with pytest.raises(TypstError) as ei:
        _compile(tmp_path,
                 '#set text(font: "Baskervville", fallback: false)\nNF-\u03baB')
    msg = str(ei.value)
    assert "\u03ba" in msg or "glyph" in msg


@pytest.mark.requires_typst
def test_bold_is_real_face(tmp_path):
    out = _compile(tmp_path,
                   '#set text(font: "Baskervville", fallback: false)\n*bold*')
    page = fitz.open(out)[0]
    # No stroke (render mode 2) on any text: bold is a real face, not faux.
    assert not re.search(rb"\b[1-7] Tr\b", page.read_contents())
    names = [f[3] for f in page.get_fonts(full=True)]
    assert any("Baskervville" in n for n in names), names


@pytest.mark.requires_typst
def test_compile_returns_typst_warnings(tmp_path):
    src = tmp_path / "doc.typ"
    # an unknown font family is a warning, not an error, in Typst
    src.write_text('#set text(font: "NoSuchFontAnywhere")\nHello.\n', encoding="utf-8")
    warnings = compile_typst(src, tmp_path / "doc.pdf", tmp_path)
    assert warnings and any("NoSuchFontAnywhere" in w or "font" in w for w in warnings)


def test_toolchain_missing_skips(monkeypatch):
    """Without Typst on PATH, toolchain tests skip with one shared reason
    instead of erroring, so the suite runs on a fresh machine."""
    import shutil

    import conftest

    real_which = shutil.which
    monkeypatch.setattr(shutil, "which",
                        lambda name, *a, **k: None if name == "typst" else real_which(name, *a, **k))
    assert conftest.typst_skip_reason() == "typst not installed"
    with pytest.raises(pytest.skip.Exception, match="typst not installed"):
        conftest.require_typst()
    monkeypatch.setattr(shutil, "which", real_which)
    if real_which("typst"):
        assert conftest.typst_skip_reason() is None
