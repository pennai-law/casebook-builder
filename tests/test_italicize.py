"""Case-name and Id. italics (the italicize_citations assemble stage)."""

import pytest

from casebook.assemble import assemble
from casebook.italics import italicize_citations
from casebook.specs import SpecError


def spec_with(blocks=None, **extra):
    spec = {
        "id": "t", "case_name": "T v. U", "citation": "1 U.S. 1",
        "source": {"provider": "cap", "retrieved": "2026-08-14", "rights": "judicial-opinion"},
        "status": "draft",
        "blocks": blocks or [{"type": "keep", "start": "a", "end": "b"}],
    }
    spec.update(extra)
    return spec


def ital(text, **extra):
    out, _ = italicize_citations(text, spec_with(**extra))
    return out


# --- always on: Id., id., Ibid., supra ------------------------------------------

def test_id_forms_and_supra_are_always_italic():
    assert ital("Id., at 17-18.") == "*Id.*, at 17-18."
    assert ital("See id. at 4.") == "See *id.* at 4."
    assert ital("Ibid.") == "*Ibid.*"
    assert ital("Hotchkiss, supra, at 267.") == "Hotchkiss, *supra*, at 267."


def test_id_forms_stay_italic_when_case_names_are_off():
    assert ital("Id. at 4.", italicize_case_names=False) == "*Id.* at 4."


def test_id_inside_a_word_is_not_touched():
    assert ital("He paid. Idaho is far. ideas.") == "He paid. Idaho is far. ideas."


# --- default on: full case names --------------------------------------------------

@pytest.mark.parametrize("before, after", [
    ("In Graham v. John Deere Co. of Kansas City, 383 U.S. 1 (1966), the Court",
     "In *Graham v. John Deere Co. of Kansas City*, 383 U.S. 1 (1966), the Court"),
    ("the earlier decision in Hotchkiss v. Greenwood, 11 How. 248 (1851), and",
     "the earlier decision in *Hotchkiss v. Greenwood*, 11 How. 248 (1851), and"),
    ("Great Atlantic & Pacific Tea Co. v. Supermarket Equipment Corp., 340 U.S. 147",
     "*Great Atlantic & Pacific Tea Co. v. Supermarket Equipment Corp.*, 340 U.S. 147"),
    ("In re Kotzab, 217 F.3d 1365 (CA Fed. 2000)",
     "*In re Kotzab*, 217 F.3d 1365 (CA Fed. 2000)"),
    ("Ex parte Bakelite Corp., 279 U.S. 438",
     "*Ex parte Bakelite Corp.*, 279 U.S. 438"),
    ("Application of Bergel, 48 C.C.P.A. 1102",
     "*Application of Bergel*, 48 C.C.P.A. 1102"),
    ("No. 11, Graham v. John Deere Co., an infringement suit",
     "No. 11, *Graham v. John Deere Co.*, an infringement suit"),
])
def test_full_case_names_are_italic_by_default(before, after):
    assert ital(before) == after


def test_abbreviation_period_at_sentence_end_goes_inside():
    assert ital("Calmar, Inc. v. Cook Chemical Co. The issue") == \
        "*Calmar, Inc. v. Cook Chemical Co.* The issue"


def test_signals_stay_roman():
    assert ital("See Hotchkiss v. Greenwood, 11 How. 248.") == \
        "See *Hotchkiss v. Greenwood*, 11 How. 248."
    assert ital("Cf. United States v. Adams, 383 U.S. 39.") == \
        "Cf. *United States v. Adams*, 383 U.S. 39."
    assert ital("the PTO. See Jacuzzi, Inc. v. Harrison, 1 F.3d 1.") == \
        "the PTO. See *Jacuzzi, Inc. v. Harrison*, 1 F.3d 1."


def test_a_lowercase_lead_word_is_not_part_of_the_name():
    assert ital("the reasoning of Corona Cord Tire Co. v. Dovan Chemical Corp., 276 U.S. 358") \
        == "the reasoning of *Corona Cord Tire Co. v. Dovan Chemical Corp.*, 276 U.S. 358"


def test_application_of_in_prose_is_not_a_case_name():
    text = "Application of the bar would be improper here."
    assert ital(text) == text


def test_case_names_can_be_switched_off():
    text = "In Graham v. John Deere Co., 383 U.S. 1, the Court"
    assert ital(text, italicize_case_names=False) == text


# --- opt-in short forms and suppression ------------------------------------------

def test_short_forms_are_roman_unless_listed():
    text = "what Graham did in Graham's patent"
    assert ital(text) == text
    assert ital(text, italicize=["Graham"]) == "what *Graham* did in *Graham*'s patent"


def test_short_form_inside_a_full_name_is_not_italicized_twice():
    out = ital("Graham v. John Deere Co., 383 U.S. 1. Graham requires", italicize=["Graham"])
    assert out == "*Graham v. John Deere Co.*, 383 U.S. 1. *Graham* requires"


def test_short_form_is_matched_as_a_whole_word():
    assert ital("Grahamstown and KSRs", italicize=["Graham", "KSR"]) == "Grahamstown and KSRs"


def test_no_italicize_suppresses_a_hit():
    text = "Exs. J, K, Contour v. Bar, 1 F.3d 1"
    assert ital(text, no_italicize=["Contour v. Bar"]) == text
    assert ital("Id. at 3", no_italicize=["Id."]) == "Id. at 3"


# --- guards ---------------------------------------------------------------------

def test_existing_emphasis_is_left_alone():
    text = "the Court in *Darby v. Betton*, 1 U.S. 1, said"
    assert ital(text) == text


def test_bold_spans_are_left_alone():
    text = "**Graham v. John Deere Co., 383 U.S. 1**"
    assert ital(text) == text


def test_a_line_with_an_unpaired_asterisk_is_skipped():
    text = "stare *decisis applies. See Graham v. John Deere Co., 383 U.S. 1. Id. at 3."
    out, entries = italicize_citations(text, spec_with())
    assert out == text
    assert any(e["kind"] == "skipped" for e in entries)


def test_an_unpaired_asterisk_on_another_line_does_not_block_this_one():
    text = "stare *decisis applies.\n\nId. at 3."
    assert ital(text) == "stare *decisis applies.\n\n*Id.* at 3."


def test_star_page_markers_do_not_count_as_emphasis():
    assert ital("at *4 and Id. at 5") == "at *4 and *Id.* at 5"


def test_digit_initial_case_name_is_skipped_with_a_warning():
    text = "3M Co. v. Brady, 1 F.3d 1"
    out, entries = italicize_citations(text, spec_with())
    assert out == text
    assert any(e["kind"] == "skipped" and "digit" in e["reason"] for e in entries)
    out, _ = italicize_citations("the 3M case", spec_with(italicize=["3M"]))
    assert out == "the 3M case"


def test_headings_are_never_italicized():
    text = "## KSR International Co. v. Teleflex Inc., 550 U.S. 398 (2007)"
    assert ital(text) == text


def test_claim_and_statute_fences_are_never_italicized():
    text = "::: claim\nA pedal as in Id. and Smith v. Jones, 1 U.S. 1.\n:::"
    assert ital(text) == text
    text = ":::statute 35 U.S.C. 103\nSee Id. and Smith v. Jones, 1 U.S. 1.\n:::"
    assert ital(text) == text


def test_subdivision_and_disposition_fences_are_skipped():
    text = "::: subdivision\nII\n:::\n\n::: disposition\nReversed. Id.\n:::"
    assert ital(text) == text


def test_block_quotes_are_italicized():
    text = "::: quote\nAs held in Hotchkiss v. Greenwood, 11 How. 248, the test\n:::"
    assert ital(text) == (
        "::: quote\nAs held in *Hotchkiss v. Greenwood*, 11 How. 248, the test\n:::"
    )


def test_footnote_definition_labels_and_refs_are_untouched():
    assert ital("[^3]: Id. at 4.[^4]") == "[^3]: *Id.* at 4.[^4]"


def test_links_are_untouched():
    text = "[Smith v. Jones, 1 U.S. 1](https://example.com/Id.)"
    assert ital(text) == text


# --- the stage in assemble, the audit, verify and the schema ------------------------

RAW = (
    "Justice KENNEDY delivered the opinion of the Court.\n\n"
    "In Graham v. John Deere Co. of Kansas City, 383 U.S. 1 (1966), the Court "
    "set out a framework. Id., at 17-18.\n"
)


def _keep_all():
    return [{"type": "keep", "start": "Justice KENNEDY", "end": "at 17-18."}]


def test_assemble_italicizes_and_audits():
    out = assemble(spec_with(_keep_all()), RAW)
    assert "In *Graham v. John Deere Co. of Kansas City*, 383 U.S. 1" in out.markdown
    assert "*Id.*, at 17-18." in out.markdown
    assert out.audit["italicized"] == [
        {"kind": "case-name", "text": "Graham v. John Deere Co. of Kansas City"},
        {"kind": "id", "text": "Id."},
    ]


def test_assemble_does_not_bold_an_editor_insert():
    spec = spec_with([
        {"type": "keep", "start": "Justice KENNEDY", "end": "of the Court."},
        {"type": "insert", "class": "editorial", "text": "Citing *Darby v. Betton*, 1 U.S. 1"},
    ])
    out = assemble(spec, RAW)
    assert "*Darby v. Betton*" in out.markdown
    assert "**" not in out.markdown


def test_verify_mirrors_the_stage():
    from casebook.verify import verify_case

    for extra in ({}, {"italicize": ["Graham"]}, {"italicize_case_names": False}):
        findings = verify_case(spec_with(_keep_all(), **extra), RAW)
        assert not [f for f in findings if f.severity == "error"], findings


def test_schema_accepts_the_keys():
    from casebook.specs import validate_spec

    validate_spec(spec_with(italicize=["Graham", "KSR"], no_italicize=["Id."],
                            italicize_case_names=False))


@pytest.mark.parametrize("key, value", [
    ("italicize", "Graham"),
    ("italicize", [""]),
    ("no_italicize", [3]),
    ("italicize_case_names", "no"),
])
def test_schema_rejects_bad_values(key, value):
    from casebook.specs import validate_spec

    with pytest.raises(SpecError):
        validate_spec(spec_with(**{key: value}))


def test_a_sentence_or_court_clause_before_the_name_is_cut():
    assert ital("was decided in England. Lewis v. Marling, 10 B. & C. 22") == \
        "was decided in England. *Lewis v. Marling*, 10 B. & C. 22"
    assert ital("the District Court for the Eastern District of North Carolina, "
                "Burroughs Wellcome Co. v. Barr Lab., Inc., 828 F. Supp. 1208") == (
        "the District Court for the Eastern District of North Carolina, "
        "*Burroughs Wellcome Co. v. Barr Lab., Inc.*, 828 F. Supp. 1208")


def test_comma_names_keep_their_parts():
    assert ital("Sears, Roebuck & Co. v. Stiffel Co., 376 U.S. 225") == \
        "*Sears, Roebuck & Co. v. Stiffel Co.*, 376 U.S. 225"
    assert ital("Director, Office of Workers' Compensation Programs v. Greenwich "
                "Collieries, 512 U.S. 267") == (
        "*Director, Office of Workers' Compensation Programs v. Greenwich "
        "Collieries*, 512 U.S. 267")
    assert ital("Regents of the Univ. of Cal. v. Eli Lilly & Co., 119 F.3d 1559") == \
        "*Regents of the Univ. of Cal. v. Eli Lilly & Co.*, 119 F.3d 1559"


# --- fix H: sentence-spill boundaries and the self-check ---------------------

def test_bare_name_stops_at_an_interior_sentence_end():
    assert ital("Smith v. Jones. Next, Doe v. Roe. Done") == (
        "*Smith v. Jones*. Next, *Doe v. Roe*. Done"
    )
    assert ital("See Graham v. John Deere. Hotchkiss, however, held.") == (
        "See *Graham v. John Deere*. Hotchkiss, however, held."
    )


def test_sentence_final_name_leaves_its_period_roman():
    assert ital("The Court decided Parker v. Flook.") == "The Court decided *Parker v. Flook*."


def test_abbreviation_period_stays_inside_the_name():
    assert ital("The Court cited Smith v. Acme Co. Later it held.") == (
        "The Court cited *Smith v. Acme Co.* Later it held."
    )


def test_bare_name_takes_an_inc_tail():
    assert ital("as in Alice v. CLS Bank, Inc., the claims") == (
        "as in *Alice v. CLS Bank, Inc.*, the claims"
    )


def test_bare_name_ends_before_a_verb():
    assert ital("The court in Smith v. Jones held that it was") == (
        "The court in *Smith v. Jones* held that it was"
    )


def test_italics_self_check_raises_when_a_word_is_lost(monkeypatch):
    import casebook.italics as it
    real = it._italicize_line

    def buggy(line, spec, entries):
        return real(line, spec, entries).replace(" held", "")

    monkeypatch.setattr(it, "_italicize_line", buggy)
    with pytest.raises(RuntimeError):
        italicize_citations("See Id. at 4. The court held.", spec_with())


def test_exhibit_list_before_a_name_is_not_part_of_it():
    # Part 6, Contour
    text = ("see also GoPro's Responsive Claim Construction Br. at Exs. J, K, "
            "Contour IP Holding, LLC v. GoPro, Inc., No. 3:17-cv-04738-WHO (N.D. Cal. 2018).")
    assert "Exs. J, K, *Contour IP Holding, LLC v. GoPro, Inc.*, No." in ital(text)

def test_case_name_before_a_slip_placeholder_cite_is_whole():
    from casebook.italics import italicize_citations
    text = "the public. Helsinn Healthcare S. A. v. Dr. Reddy's Labs. Ltd., ---F.Supp.3d ----, ----, 2016 WL 832089.\n"
    out, _ = italicize_citations(text, {"id": "t"})
    assert "*Helsinn Healthcare S. A. v. Dr. Reddy's Labs. Ltd.*, ---F.Supp.3d" in out
