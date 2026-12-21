"""Editorial options: one resolved, frozen set per build, read by assembly,
verification, conversion and the Typst template alike.

An `editorial:` block may sit in a volume manifest (book level), a unit
manifest (part level) and a case spec (case level). `resolve` applies
them in that order over the defaults of a named preset:

    preset defaults  <  book  <  part  <  case

The preset is the one the most specific level names (`preset:` is allowed
at book and part level), else `neutral`; the CLI's `--preset` replaces it
for one run. Keys a level does not name are left as they stand.

Integrity is not an option. Verification, declared cuts, rights and
no-fabrication hold under every preset. Every option that changes a case's
text (`text_options`) is recorded in the assembly audit, and verification
re-derives the text under the same options and fails on any difference;
the two text transforms the options switch on (string-cite trimming and
citation-only footnote removal) are declared ledger stages that verify
replays and checks edit by edit.
"""
from __future__ import annotations

import dataclasses
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

import jsonschema
from referencing import Registry, Resource

SCHEMA_DIR = Path(__file__).parent / "schemas"
EDITORIAL_SCHEMA_PATH = SCHEMA_DIR / "editorial.schema.json"
DEFAULT_PRESET = "neutral"
DEFAULT_DELETION_NOTICE = "[{title} {author}'s {kind} opinion is omitted.]"


class EditorialError(ValueError):
    """An `editorial:` block failed validation."""


class Geometry(NamedTuple):
    """Trim and mirrored margins in points."""
    width: int
    height: int
    inside: int
    outside: int
    top: int
    bottom: int


# The 7 x 10 design (504 x 720 pt; inside 76, outside 70, top and bottom
# 66). Other trims scale the side margins with the width and the top and
# bottom margins with the height.
_BASE = Geometry(504, 720, 76, 70, 66, 66)
TRIMS = {"7x10": (504, 720), "8x10": (576, 720), "8.5x11": (612, 792)}


def trim_geometry(trim: str) -> Geometry:
    width, height = TRIMS[trim]
    sx, sy = width / _BASE.width, height / _BASE.height
    return Geometry(width, height, round(_BASE.inside * sx), round(_BASE.outside * sx),
                    round(_BASE.top * sy), round(_BASE.bottom * sy))


# Judge title from the case citation. A Supreme Court reporter (U.S. with
# its nominative reports, S. Ct., L. Ed.) means Justices; a federal court of
# appeals, district court or claims court means Judges. Anything else (a
# state court, a database cite) cannot be placed from the citation alone.
_JUSTICE_RE = re.compile(
    r"\b\d{1,4} U\.\s?S\.\s+(?:\(\d{1,3} [A-Z][a-z]+\.?\)\s+)?(?:\d|_|-|\u2014)"
    r"|\b\d{1,4} (?:S\.\s?Ct\.|L\.\s?Ed\.)"
    r"|\b\d{1,3} (?:Wall|How|Pet|Wheat|Dall|Black)\.\s+\d|\b\d{1,2} Cranch\s+\d")
_JUDGE_RE = re.compile(
    r"\b\d{1,4} F\.(?:\s?(?:2d|3d|4th))?\s+\d|\b\d{1,4} Fed\.\s?\(\d?d\)"
    r"|\bF\.\s?Supp\.|\bFed\.\s?Cl\.|\bCl\.\s?Ct\.|\bCt\.\s?Cl\.|\bF\.\s?App'x|\bFed\.\s?Appx"
    r"|\((?:[^()]*\s)?(?:Fed\.|\d+(?:st|nd|rd|th)|D\.C\.) Cir\.|\(C\.C\.P\.A\.|\(D\.\s?[A-Z]")


def judge_title_for(spec: dict) -> str | None:
    """'Justice' or 'Judge' from the spec's citation, or None if the
    citation does not say."""
    citation = spec.get("citation", "")
    # The earliest match places the court: subsequent history ("cert.
    # denied, 516 U.S. 1070") follows the case's own cite.
    justice, judge = _JUSTICE_RE.search(citation), _JUDGE_RE.search(citation)
    if justice and (not judge or justice.start() < judge.start()):
        return "Justice"
    if judge:
        return "Judge"
    return None


_TEXT_KEYS = ("omission_mark", "deletion_notice", "judge_title",
              "string_cite_keep_first", "drop_citation_only_footnotes")
# Nested YAML keys -> dataclass field.
_NESTED = {("citations", "string_cite_keep_first"): "string_cite_keep_first",
           ("citations", "drop_citation_only_footnotes"): "drop_citation_only_footnotes",
           ("notes", "banner"): "notes_banner",
           ("case_heading", "style"): "case_heading_style",
           ("case_heading", "court_line"): "case_heading_court_line",
           ("layout", "trim"): "trim"}


@dataclass(frozen=True)
class EditorialOptions:
    preset: str
    omission_mark: str
    deletion_notice: str
    judge_title: str                 # "Justice" | "Judge" | "auto"
    block_quote_min_words: int | None
    string_cite_keep_first: bool
    drop_citation_only_footnotes: bool
    notes_banner: str
    case_heading_style: str          # "ruled-sans" | "centered-bold"
    case_heading_court_line: bool
    trim: str                        # a key of TRIMS

    def text_options(self) -> dict:
        """The options that change a case's text. Assembly records them in
        its audit; verification requires the same values."""
        return {key: getattr(self, key) for key in _TEXT_KEYS}

    def overlay(self, block: dict | None) -> "EditorialOptions":
        """These options with `block` (one level's `editorial:`) applied;
        `preset` in the block is ignored here (see `resolve`)."""
        return dataclasses.replace(self, **_flatten(block or {}))

    def for_case(self, spec: dict) -> "EditorialOptions":
        """The options for one case: these, with the spec's own block on top."""
        block = spec.get("editorial")
        return self.overlay(block) if block else self

    def judge_title_resolved(self, spec: dict) -> tuple[str, str | None]:
        """(title, warning). 'auto' reads the citation; a citation that
        does not place the court falls back to 'Justice' with a warning."""
        if self.judge_title != "auto":
            return self.judge_title, None
        title = judge_title_for(spec)
        if title is not None:
            return title, None
        return "Justice", (
            f"{spec.get('id', '?')}: judge_title auto cannot place the court from the "
            f"citation {spec.get('citation', '')!r}; deletion notices say 'Justice'. "
            f"Set editorial.judge_title in the case spec to settle it")

    def deletion_notice_text(self, spec: dict, block: dict) -> str:
        """The notice printed for an omitted separate opinion (`block` is the
        spec's omit block with `author` and `opinion_type`)."""
        title, _ = self.judge_title_resolved(spec)
        kind = "dissenting" if block["opinion_type"] == "dissent" else "concurring"
        return self.deletion_notice.format(title=title, author=block["author"], kind=kind)

    def geometry(self) -> Geometry:
        return trim_geometry(self.trim)

    def typst_inputs(self) -> dict[str, str]:
        """`typst compile --input` values the template reads (book.typ)."""
        g = self.geometry()
        return {"cb-trim-width": str(g.width), "cb-trim-height": str(g.height),
                "cb-margin-inside": str(g.inside), "cb-margin-outside": str(g.outside),
                "cb-margin-top": str(g.top), "cb-margin-bottom": str(g.bottom),
                "cb-notes-banner": self.notes_banner,
                "cb-case-heading": self.case_heading_style,
                "cb-court-line": "true" if self.case_heading_court_line else "false"}


PRESETS: dict[str, EditorialOptions] = {
    # Today's Patent Law & Policy house style, exactly.
    "wagner-patent": EditorialOptions(
        preset="wagner-patent", omission_mark=". . .", deletion_notice=DEFAULT_DELETION_NOTICE,
        judge_title="Justice", block_quote_min_words=50, string_cite_keep_first=False,
        drop_citation_only_footnotes=False, notes_banner="Notes",
        case_heading_style="ruled-sans", case_heading_court_line=False, trim="7x10"),
    # The plain default for a new book.
    "neutral": EditorialOptions(
        preset="neutral", omission_mark=". . .", deletion_notice=DEFAULT_DELETION_NOTICE,
        judge_title="auto", block_quote_min_words=50, string_cite_keep_first=True,
        drop_citation_only_footnotes=True, notes_banner="Notes",
        case_heading_style="ruled-sans", case_heading_court_line=False, trim="7x10"),
    # Tom Baker's Torts style.
    "baker-torts": EditorialOptions(
        preset="baker-torts", omission_mark="\u2026", deletion_notice=DEFAULT_DELETION_NOTICE,
        judge_title="auto", block_quote_min_words=None, string_cite_keep_first=True,
        drop_citation_only_footnotes=True, notes_banner="Notes and Questions",
        case_heading_style="centered-bold", case_heading_court_line=True, trim="8x10"),
}


def preset(name: str) -> EditorialOptions:
    try:
        return PRESETS[name]
    except KeyError:
        raise EditorialError(f"unknown editorial preset {name!r}; "
                             f"choose from {', '.join(sorted(PRESETS))}") from None


def _flatten(block: dict) -> dict:
    out = {}
    for key, value in block.items():
        if key == "preset":
            continue
        if isinstance(value, dict):
            for sub, sub_value in value.items():
                out[_NESTED[(key, sub)]] = sub_value
        else:
            out[key] = value
    return out


def resolve(*levels: dict | None, preset_override: str | None = None) -> EditorialOptions:
    """Resolve `levels` (book, part, case `editorial:` blocks, least
    specific first; None or {} for a level with none) into options."""
    name = DEFAULT_PRESET
    for level in levels:
        if level and level.get("preset"):
            name = level["preset"]
    if preset_override:
        name = preset_override
    options = preset(name)
    for level in levels:
        options = options.overlay(level)
    return options


@lru_cache(maxsize=1)
def editorial_schema() -> dict:
    return json.loads(EDITORIAL_SCHEMA_PATH.read_text())


@lru_cache(maxsize=1)
def schema_registry() -> Registry:
    """Resolves `editorial.schema.json` (and `cover.schema.json`) refs in
    the manifest and spec schemas."""
    cover = json.loads((SCHEMA_DIR / "cover.schema.json").read_text())
    return Registry().with_resources([
        ("editorial.schema.json", Resource.from_contents(editorial_schema())),
        ("cover.schema.json", Resource.from_contents(cover)),
    ])


def validator_for(schema: dict) -> jsonschema.Draft202012Validator:
    """A validator for a schema that refers to editorial.schema.json."""
    return jsonschema.Draft202012Validator(schema, registry=schema_registry())


def validate_editorial(block: dict, level: str) -> None:
    """Raise EditorialError unless `block` is a valid `editorial:` block at
    `level` ("book" and "part" share a schema; "case" is narrower)."""
    name = "case" if level == "case" else "book"
    schema = {"$ref": f"editorial.schema.json#/$defs/{name}"}
    errors = sorted(validator_for(schema).iter_errors(block), key=lambda e: list(e.path))
    if errors:
        raise EditorialError("editorial block failed validation:\n" + "\n".join(
            f"  at {'/'.join(str(p) for p in e.absolute_path) or '(root)'}: {e.message}"
            for e in errors))
