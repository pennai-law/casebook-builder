"""Component ranges: a mark due before an explicit page break goes after
it, and a component ends on the page before a successor that opens its
page (Codex final review D5)."""
from pathlib import Path

from casebook.typst.convert import markdown_to_typst
from casebook.volume import _Part, build_page_map


def test_mark_due_at_page_break_follows_it():
    typ = markdown_to_typst("Para.\n\n\\newpage\n\n## Head\n\nText.", Path("."), marks={2: "c1"})
    assert typ.index("#pagebreak()") < typ.index('#cb-mark("c1")') < typ.index("Head")


def test_successor_at_page_top_ends_predecessor_a_page_early():
    part = _Part("u.yaml", Path("."))
    part.unit = {"id": "u1", "title": "Part 1 — Things"}
    ids = {c: {"id": c, "path": f"{c}.md", "placement": "body", "unit": "u1", "kind": "x"}
           for c in ("a", "b", "c")}
    raw = {"body": [1], "top": 66.0, "blanks": [], "hooks": [],
           "openers": [{"kind": "back", "label": None, "page": 7, "folio": 7}],
           "comps": [{"id": "a", "page": 1, "folio": 1, "y": 66.0},
                     {"id": "b", "page": 3, "folio": 3, "y": 66.0},     # opens page 3
                     {"id": "c", "page": 4, "folio": 4, "y": 300.0}]}   # mid-page 4
    page_map, _ = build_page_map(raw, 8, [part], ids, "v", "v.pdf")
    got = {c["id"]: (c["page"], c["last_page"]) for c in page_map["components"]}
    assert got == {"a": (1, 2), "b": (3, 4), "c": (4, 6)}
