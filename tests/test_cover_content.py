"""The `cover:` manifest block: schema and fallbacks (casebook/cover.py)."""

from pathlib import Path

import pytest
import yaml

from casebook.build import UnitError
from casebook.cover import DEFAULT_COLORS, DEFAULT_MARK_URL, resolve_cover
from casebook.volume import VolumeError

VOLUME = {
    "id": "volume-1", "title": "Patent Law & Policy",
    "volume_label": "Volume I — Patentability", "edition": "Spring 2027 Edition",
    "author": "R. Polk Wagner", "author_title": "Professor",
    "institution": "University of Pennsylvania Carey Law School", "version": "v1",
    "license": "LICENSE.md", "sources_component_suffix": "-sources.md",
    "parts": ["part01.yaml"],
}
UNIT = {"id": "minimal", "title": "Minimal Example", "version": "v1",
        "components": [{"kind": "apparatus", "path": "intro.md",
                        "rights": "original-authored"}]}


def write(tmp_path: Path, data: dict, name="volume-1.yaml") -> Path:
    path = tmp_path / name
    path.write_text(yaml.safe_dump(data, allow_unicode=True))
    return path


def test_volume_fields_fill_an_absent_cover_block(tmp_path):
    c = resolve_cover(write(tmp_path, VOLUME))
    assert c["title_lines"] == ["Patent Law & Policy"]
    assert c["title"] == "Patent Law & Policy"
    assert (c["volume"], c["subtitle"]) == ("Volume I", "Patentability")
    assert c["author"] == "R. Polk Wagner"
    assert c["edition"] == "Spring 2027 Edition"
    assert c["institution"] == "University of Pennsylvania Carey Law School"
    assert c["colors"] == DEFAULT_COLORS
    assert c["trim"] == "7x10"
    assert c["mark"] == {"icon": True, "line": "Created by the Penn Carey Law AI Project",
                         "name": "Casebook Builder", "url": DEFAULT_MARK_URL}
    assert c["front_art"] is None


def test_cover_block_overrides_and_markdown(tmp_path):
    art = tmp_path / "art.svg"
    art.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>')
    data = dict(VOLUME, cover={
        "title": ["Patent Law", "& Policy"], "subtitle": "Enforcement",
        "back_text": "First *para*.\n\nSecond para.",
        "author_bio": "A **professor**.",
        "series": {"label": "Course Companion", "other_volumes": ["Volume I"]},
        "colors": {"background": "#551a29"},
        "front_art": {"path": "art.svg", "caption": "A building"},
        "trim": "6x9", "spine_text_min_pages": 100,
    })
    c = resolve_cover(write(tmp_path, data))
    assert c["title_lines"] == ["Patent Law", "& Policy"]
    assert c["title"] == "Patent Law & Policy"
    assert c["subtitle"] == "Enforcement" and c["volume"] == "Volume I"
    assert c["back_paragraphs"] == ["First #emph[para]\\.", "Second para."]
    assert c["author_bio"] == "A #strong[professor]\\."
    assert c["series"] == {"label": "Course Companion", "other_volumes": ["Volume I"]}
    assert c["colors"]["background"] == "#551a29"
    assert c["colors"]["text"] == DEFAULT_COLORS["text"]
    assert c["front_art"] == {"path": art.resolve(), "caption": "A building"}
    assert c["trim"] == "6x9" and c["spine_text_min_pages"] == 100


def test_credit_false_removes_the_mark(tmp_path):
    c = resolve_cover(write(tmp_path, dict(VOLUME, credit=False)))
    assert c["mark"] is None
    c = resolve_cover(write(tmp_path, dict(VOLUME, cover={"mark": False})))
    assert c["mark"] is None


def test_credit_settings_shape_the_mark(tmp_path):
    data = dict(VOLUME, credit={"icon": False, "text": "Made with Casebook Builder",
                                "url": "https://example.org/casebook/"})
    c = resolve_cover(write(tmp_path, data))
    assert c["mark"] == {"icon": False, "line": "Made with Casebook Builder",
                         "name": None, "url": "example.org/casebook"}


def test_editorial_trim_is_the_default(tmp_path):
    data = dict(VOLUME, editorial={"layout": {"trim": "8x10"}})
    assert resolve_cover(write(tmp_path, data))["trim"] == "8x10"


def test_unit_manifest_with_cover_block(tmp_path):
    data = dict(UNIT, cover={"author": "A. Author"})
    c = resolve_cover(write(tmp_path, data, "minimal.yaml"))
    assert c["title"] == "Minimal Example" and c["author"] == "A. Author"
    assert c["volume"] is None and c["edition"] is None


def test_bad_cover_block_fails_schema(tmp_path):
    with pytest.raises(VolumeError, match="cover"):
        resolve_cover(write(tmp_path, dict(VOLUME, cover={"colour": "red"})))
    with pytest.raises(VolumeError, match="cover"):
        resolve_cover(write(tmp_path, dict(VOLUME, cover={"colors": {"text": "white"}})))
    with pytest.raises(UnitError, match="cover"):
        resolve_cover(write(tmp_path, dict(UNIT, cover={"trim": "5x8"}), "u.yaml"))


def test_missing_front_art_is_an_error(tmp_path):
    from casebook.cover import CoverError
    with pytest.raises(CoverError, match="front_art"):
        resolve_cover(write(tmp_path, dict(VOLUME, cover={"front_art": "nope.svg"})))
