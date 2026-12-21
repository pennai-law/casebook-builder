"""A small two-part volume for the volume-build and preflight tests.

Part 0 has no "# Part 0 — ..." heading of its own (as the real Part 0), so
the volume manifest declares `opener: from-title` for it. Part 1 opens with
its own part heading and places one figure. Each part ends with a
`*-sources-and-reuse.md` component, which a volume gathers into back matter.

`part0_paragraphs` sets the length of Part 0: 1 paragraph leaves it on its
opener page (folio 1, odd), so a blank page precedes Part 1; 5 paragraphs
run it on to folio 2, so Part 1 follows with no blank.
"""
from __future__ import annotations

from pathlib import Path

import yaml

WORDS = ("The court considered whether a person of ordinary skill in the "
         "art would have combined the references to reach the claimed "
         "invention at the relevant time")


def filler(k: int, sentences: int = 6) -> str:
    return " ".join(f"Filler {k}.{j}: {WORDS}." for j in range(sentences))


def _png(path: Path, size=(1600, 1200)) -> None:
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("L", size, color=90).save(path, dpi=(300, 300))


APPARATUS_TEXT = [
    "## In re Zebra Widget, 421 F.3d 1365 (Fed. Cir. 2005)", "",
    "The court in *In re Zebra Widget* held that the claimed knob was obvious "
    "over the prior art, and it relied on Alpha Corp. v. Beta Inc. for that rule "
    "(Kappa Ltd. v. Lambda Co. agreed).", "",
    "| Case | Year |", "|---|---|", "| Alpha Corp. v. Beta Inc. (table) | 2001 |", "",
]


def ledgers() -> tuple[list, list]:
    """A small table of cases and index whose anchors sit in the fixture's
    two parts (with `apparatus=True`): a principal case with its caption,
    an "In re" name, an anchor inside emphasis, one inside a table cell,
    one on a numbered section heading, and a run of consecutive pages."""
    run = [{"part": "p1", "anchor": f"Filler {k}.0: The court", "form": "short"}
           for k in range(10, 18)]
    toc = [
        {"name": "In re Zebra Widget", "citation": "421 F.3d 1365 (Fed. Cir. 2005)",
         "principal": True, "components": [], "occurrences": [
             {"part": "p1", "anchor": "In re Zebra Widget, 421 F.3d", "form": "heading"},
             {"part": "p1", "anchor": "*In re Zebra Widget* held", "form": "short"},
             {"part": "p0", "anchor": "Filler 0.2: The court", "form": "short"}]},
        {"name": "Alpha Corp. v. Beta Inc.", "citation": "1 F.4th 1 (Fed. Cir. 2001)",
         "principal": False, "components": [], "occurrences": [
             {"part": "p1", "anchor": "Alpha Corp. v. Beta Inc. for", "form": "full"},
             {"part": "p1", "anchor": "Alpha Corp. v. Beta Inc. (table)", "form": "full"}]},
        {"name": "Mu Industries v. Nu Co.", "citation": "2 F.4th 2 (Fed. Cir. 2002)",
         "principal": False, "components": [], "occurrences": run},
        {"name": "Kappa Ltd. v. Lambda Co.", "citation": None, "principal": False,
         "components": [], "occurrences": [
             {"part": "p0", "anchor": "Filler 0.4: The court", "form": "short"},
             {"part": "p1", "anchor": "Kappa Ltd. v. Lambda Co. agreed", "form": "full"}]},
    ]
    index = [
        {"heading": "Obviousness", "locators": [
            {"part": "p1", "anchor": "The First Section", "kind": "defined"},
            {"part": "p1", "anchor": "Filler 30.1: The court", "kind": "discussed"}],
         "subentries": [{"text": "motivation to combine", "locators": [
             {"part": "p1", "anchor": "Filler 31.1: The court", "kind": "discussed"}]}],
         "see": [], "see_also": ["Prior art"]},
        {"heading": "Prior art", "locators": [
            {"part": "p0", "anchor": "Filler 0.1: The court", "kind": "discussed"}],
         "subentries": [], "see": [], "see_also": []},
        {"heading": "References", "locators": [], "subentries": [],
         "see": ["Prior art"], "see_also": []},
    ]
    return toc, index


def make_volume(root: Path, *, part0_paragraphs: int = 1, todo: bool = False, colophon: bool = False,
                part1_paragraphs: int = 4, apparatus: bool | tuple = False,
                statutes: bool = False) -> Path:
    """Write the fixture content tree under `root`; return the volume
    manifest path. `apparatus=True` adds a case caption, a table and the
    ledgers from `ledgers()`; pass a (toc, index) pair to use other
    ledgers."""
    with_apparatus = apparatus
    apparatus = root / "apparatus"
    units = root / "units"
    apparatus.mkdir(parents=True)
    units.mkdir()
    _png(root / "figures" / "knob.png")

    part0 = "# 0.1 How This Works\n\n" + "\n\n".join(
        filler(k) for k in range(part0_paragraphs))
    (apparatus / "p0-intro.md").write_text(part0 + "\n")
    (apparatus / "p0-sources-and-reuse.md").write_text(
        "# Sources and reuse\n\nZero sources paragraph for the first part.\n\n"
        "## Principal source\n\n- A source listed for part zero.\n")
    part1 = ["# Part 1 — Beta Things", "", "# Introduction", "",
             *(p for k in range(10, 10 + part1_paragraphs) for p in (filler(k), "")),
             *(APPARATUS_TEXT if with_apparatus else []),
             "# 1.1 The First Section", "", filler(30), "",
             '![A door knob drawing](../figures/knob.png "Figure 1.1 The knob")'
             '{width=0.5 credit="U.S. Patent No. 2,197 (1841)"}', "",
             filler(31), ""]
    (apparatus / "p1-intro.md").write_text("\n".join(part1))
    (apparatus / "p1-sources-and-reuse.md").write_text(
        "\\newpage\n\n# Sources and reuse\n\nOne sources paragraph for the second part.\n\n"
        "## Principal opinion sources\n\n- A source listed for part one.\n")
    (root / "LICENSE.md").write_text(
        "# Reuse and attribution\n\nThe original editorial material is "
        "licensed under a test license.\n")

    for uid, title, comps in (
        ("p0", "Part 0 — Zero Things", ["p0-intro.md", "p0-sources-and-reuse.md"]),
        ("p1", "Part 1 — Beta Things", ["p1-intro.md", "p1-sources-and-reuse.md"]),
    ):
        (units / f"{uid}.yaml").write_text(yaml.safe_dump({
            "id": uid, "title": title, "version": "v1",
            "components": [{"kind": "apparatus", "path": f"../apparatus/{c}",
                            "rights": "original-authored"} for c in comps],
        }, allow_unicode=True))

    volume = {
        "id": "vol-test", "title": "Patent Law", "volume_label": "Volume I: Patentability",
        "edition": "TODO-METADATA" if todo else "Test Edition",
        "author": "Polk Wagner",
        "author_title": "Professor of Law" if not todo else "TODO-METADATA",
        "institution": "Test Law School", "version": "v1",
        "isbn": "TODO-METADATA" if todo else "000-0-00-000000-0",
        "license": "../LICENSE.md",
        "sources_component_suffix": "-sources-and-reuse.md",
        "parts": [{"unit": "p0.yaml", "opener": "from-title"}, "p1.yaml"],
    }
    if colophon:
        (root / "COLOPHON.md").write_text(
            "# Colophon\n\nThis test book was set in Typst from Markdown. "
            "See [the project](https://example.org/casebook).\n")
        volume["colophon"] = "../COLOPHON.md"
    if with_apparatus:
        import json
        toc, index = ledgers() if with_apparatus is True else with_apparatus
        (root / "apparatus-data").mkdir()
        (root / "apparatus-data" / "toc.json").write_text(json.dumps(toc, indent=1))
        (root / "apparatus-data" / "index.json").write_text(json.dumps(index, indent=1))
        volume["apparatus"] = {"table_of_cases": "../apparatus-data/toc.json",
                               "index": "../apparatus-data/index.json"}
    if statutes:
        (root / "STATUTES.md").write_text(
            "# Selected Patent Statutes\n\nThe provisions this test volume applies.\n\n"
            ":::statute 35 U.S.C. § 999 — Test provision\n"
            "Whoever invents a new and useful knob may obtain a patent therefor.\n:::\n\n"
            ":::statute 35 U.S.C. § 998 — Nested test provision\n"
            "(a) In General.— A person shall be entitled to a knob unless—\n\n"
            "(1) the knob was known before the invention thereof, or the knob was described "
            "in a printed publication anywhere in the world; or\n\n"
            "(A) the knob was sold.\n:::\n\n"
            "Also printed in Part 1.\n")
        volume["statutes"] = "../STATUTES.md"
    path = units / "volume.yaml"
    path.write_text(yaml.safe_dump(volume, allow_unicode=True, sort_keys=False))
    return path
