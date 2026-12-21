"""The AI-ready text edition (`casebook export-ai`, casebook/ai_edition.py):
Markdown that is word for word the build's, with printed page markers."""
import json
import re
import shutil
from pathlib import Path

import pytest
import yaml

from _volume_fixture import make_volume
from casebook.ai_edition import (AIEditionError, export_ai_edition, insert_marks,
                                 markdown_tokens, strip_marks)
from casebook.cli import main
from casebook.volume import build_volume

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "minimal"
MILBURN_URL = "https://www.courtlistener.com/opinion/100/alexander-milburn/"


def _run_dir(build_dir: Path, vid: str) -> Path:
    cur = json.loads((build_dir / f"{vid}.current.json").read_text())
    return (build_dir / cur["run"]).parent


def _body(path: Path) -> str:
    return path.read_text(encoding="utf-8").split("\n---\n\n", 1)[1]


def _front(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8").split("---\n")[1])


# ---------- markers ----------

def test_markers_round_trip_on_own_line_inline_and_in_a_table():
    md = ("# Heading\n\nFirst paragraph runs on and on.\n\n"
          "| A | B |\n|---|---|\n| cell one | cell two |\n\n> Quoted words here.")
    marks = {md.index("# Heading"): "1", md.index("on and"): "2",
             md.index("cell two"): "3", md.index("> Quoted"): "4"}
    marked = insert_marks(md, marks)
    assert "{{p. 1}}\n\n# Heading" in marked             # a heading keeps its line
    assert "runs {{p. 2}} on and" in marked              # mid-line: inline
    assert "| cell one | {{p. 3}} cell two |" in marked  # a table row stays one row
    assert "{{p. 4}}\n\n> Quoted" in marked
    assert strip_marks(marked) == md


def test_tokens_skip_figure_lines_link_targets_and_page_breaks():
    md = ("Alpha [beta](https://example.com/gamma).\n\n\\newpage\n\n"
          '![delta epsilon](fig.png "Zeta")\n\nEta.')
    assert [t for t, _ in markdown_tokens(md)] == ["alpha", "beta", "eta"]


# ---------- export of a built volume ----------

@pytest.fixture(scope="module")
def exported(tmp_path_factory):
    root = tmp_path_factory.mktemp("ai")
    manifest = make_volume(root, part0_paragraphs=5, part1_paragraphs=14)
    code, findings, pdf = build_volume(manifest, root / "build", digital=True)
    assert code == 0, [f.message for f in findings if f.severity == "error"]
    out = root / "bundle"
    code, findings, summary = export_ai_edition([(manifest, root / "build")], out)
    assert code == 0, [f.message for f in findings]
    return manifest, root / "build", out, summary


@pytest.mark.requires_typst
def test_full_volume_is_word_for_word_the_build(exported):
    manifest, build, out, summary = exported
    run_dir = _run_dir(build, "vol-test")
    run_md = (run_dir / "vol-test.md").read_text(encoding="utf-8")
    full = out / "vol-test-full.md"
    assert strip_marks(_body(full)) == run_md
    assert "test license" in full.read_text()               # the reuse notice travels
    assert (out / "LICENSE-vol-test.md").is_file()


@pytest.mark.requires_typst
def test_one_marker_per_printed_body_page(exported):
    manifest, build, out, summary = exported
    page_map = json.loads((_run_dir(build, "vol-test") / "page-map.json").read_text())
    blank = set(page_map["blank_pages"])
    last = page_map["sources"]["first_page"] - 1
    body_pages = [page_map["page_labels"][p - 1] for p in range(page_map["body_start"], last + 1)
                  if p not in blank]
    markers = re.findall(r"\{\{p\. ([^}]+)\}\}", _body(out / "vol-test-full.md"))
    assert markers == body_pages and len(body_pages) > 2
    assert summary["volumes"][0]["pages_marked"] == len(body_pages)


@pytest.mark.requires_typst
def test_component_files_rejoin_to_each_part(exported):
    manifest, build, out, summary = exported
    run_dir = _run_dir(build, "vol-test")
    for part_dir in sorted((out / "vol-test").iterdir()):
        files = sorted(part_dir.glob("*.md"))
        rejoined = "\n\n".join(strip_marks(_body(f)[:-1]) for f in files)
        uid = "p0" if part_dir.name.startswith("part-00") else "p1"
        assert rejoined == (run_dir / "parts" / f"{uid}.md").read_text(encoding="utf-8")
    meta = _front(next((out / "vol-test").glob("part-01-*/01-*.md")))
    assert meta["part"] == "Part 1 — Beta Things"
    assert meta["kind"] == "commentary" and meta["print_pages"]
    assert meta["reuse"] == "LICENSE-vol-test.md"


@pytest.mark.requires_typst
def test_llms_txt_and_chunks_cover_the_text(exported):
    manifest, build, out, summary = exported
    llms = (out / "llms.txt").read_text()
    for f in (out / "vol-test").rglob("*.md"):
        assert str(f.relative_to(out)) in llms
    chunks = [json.loads(line) for line in (out / "chunks.jsonl").open()]
    assert chunks and all(c["page_start"] and c["text"] for c in chunks)
    for f in (out / "vol-test").rglob("*.md"):
        seg = strip_marks(_body(f)[:-1])
        mine = [c["text"] for c in chunks if c["file"] == str(f.relative_to(out))]
        assert all(t in seg for t in mine)
        assert "".join("".join(mine).split()) == "".join(seg.split())
    assert "AI-ready text edition" in (out / "README.md").read_text()


@pytest.mark.requires_typst
def test_export_refuses_a_non_empty_out_dir_and_changed_content(exported, tmp_path):
    manifest, build, out, summary = exported
    with pytest.raises(AIEditionError, match="not empty"):
        export_ai_edition([(manifest, build)], out)
    intro = manifest.parent.parent / "apparatus" / "p1-intro.md"
    original = intro.read_text()
    try:
        intro.write_text(original.replace("The First Section", "The Changed Section"))
        with pytest.raises(AIEditionError, match="rebuild"):
            export_ai_edition([(manifest, build)], tmp_path / "again")
    finally:
        intro.write_text(original)


def test_export_needs_a_current_build(tmp_path):
    manifest = make_volume(tmp_path)
    with pytest.raises(AIEditionError, match="build the volume first"):
        export_ai_edition([(manifest, tmp_path / "nowhere")], tmp_path / "out")


@pytest.mark.requires_typst
def test_case_files_carry_citation_and_source_url(tmp_path):
    shutil.copytree(EXAMPLE, tmp_path / "minimal")
    (tmp_path / "minimal" / "cases" / "raw" / "milburn.meta.json").write_text(
        json.dumps({"id": "milburn", "url": MILBURN_URL}))
    (tmp_path / "LICENSE.md").write_text("# Reuse\n\nTest license.\n")
    manifest = tmp_path / "minimal" / "volume.yaml"
    manifest.write_text(yaml.safe_dump({
        "id": "vol-cases", "title": "Cases", "volume_label": "Volume I",
        "edition": "Test Edition", "author": "A. Author", "author_title": "Professor",
        "institution": "Test School", "version": "v1", "isbn": "000",
        "license": "../LICENSE.md", "sources_component_suffix": "-sources-and-reuse.md",
        "parts": ["minimal.yaml"]}))
    code, findings, _pdf = build_volume(manifest, tmp_path / "build", digital=True)
    assert code == 0, [f.message for f in findings if f.severity == "error"]
    assert main(["export-ai", str(manifest), "--out", str(tmp_path / "bundle"),
                 "--build-root", str(tmp_path / "x")]) == 1      # wrong build root
    assert main(["export-ai", str(manifest), "--out", str(tmp_path / "bundle2")]) == 1  # default root: none
    # build_volume wrote into tmp_path/build, which holds vol-cases' build files
    root = tmp_path / "root"
    root.mkdir()
    (root / "vol-cases").symlink_to(tmp_path / "build", target_is_directory=True)
    assert main(["export-ai", str(manifest), "--out", str(tmp_path / "bundle3"),
                 "--build-root", str(root)]) == 0
    cases = [_front(f) for f in (tmp_path / "bundle3" / "vol-cases").rglob("*.md")
             if _front(f)["kind"] == "case"]
    milburn = next(c for c in cases if "Milburn" in c["title"])
    assert milburn["citation"] and milburn["source_url"] == MILBURN_URL


@pytest.mark.requires_typst
def test_page_check_flags_a_misplaced_marker(exported):
    import pymupdf
    from casebook.ai_edition import check_marks
    manifest, build, out, summary = exported
    run_dir = _run_dir(build, "vol-test")
    page_map = json.loads((run_dir / "page-map.json").read_text())
    marked = _body(out / "vol-test-full.md")
    with pymupdf.open(run_dir / "vol-test.pdf") as doc:
        assert check_marks(marked, doc, page_map) == []
        # move the p. 4 marker back one paragraph: its words now end page 3
        m = re.search(r"\{\{p\. 4\}\} ?(\n\n)?", marked)
        moved = marked[:m.start()] + marked[m.end():]
        para = moved.rfind("\n\nFiller", 0, m.start())
        moved = moved[:para + 2] + "{{p. 4}}\n\n" + moved[para + 2:]
        assert check_marks(moved, doc, page_map) == ["4"]
