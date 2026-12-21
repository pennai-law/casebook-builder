"""Regression fixtures from Codex's fourth-pass engine review (P1-P23).

Each test names the probe it pins. Fault-injection probes (P14, P17, P18)
patch the producer and show that the independent verifier catches it.
"""
import re
from unittest.mock import patch

import pytest

import casebook.assemble as a
import casebook.verify as v


def _spec(raw, cuts=None, record=True):
    s = {"id": "probe", "case_name": "Probe v. Widget", "citation": "1 U.S. 1",
         "source": {"provider": "cap", "retrieved": "2026-12-19", "rights": "judicial-opinion"},
         "status": "draft",
         "blocks": [{"type": "keep", "start": raw[:18], "end": raw[-16:]}]}
    if record:
        s["strip_citations"] = ["record"]
    if cuts:
        s["cut_citations"] = cuts
    return s


def _run(raw, spec=None):
    spec = spec or _spec(raw)
    result = a.assemble(spec, raw)
    return result, v.verify_case(spec, raw, result)


def _errors(findings):
    return [f for f in findings if f.severity == "error"]


def _checks(findings, check):
    return [f for f in findings if f.check == check]


# --- E1: each declared cut executes exactly once --------------------------

_ID_TWICE = "The court held the claim valid. Id. Id. We affirm."
_ID_CUT = [{"after": "The court held the claim valid.", "cite": "Id."}]


def test_p17_declared_cut_applied_twice_is_an_error():
    orig = a.strip_citations

    def twice(md, kinds, cuts=(), **options):
        first, log = orig(md, kinds, cuts, **options)
        second, log2 = orig(first, kinds, cuts, **options)
        log.extend(log2)
        log.batches.extend(log2.batches)
        return second, log

    spec = _spec(_ID_TWICE, _ID_CUT, record=False)
    with patch.object(a, "strip_citations", twice), patch.object(v, "strip_citations", twice):
        _, findings = _run(_ID_TWICE, spec)
    assert _errors(findings)


def test_p18_declared_cut_skipped_is_an_error():
    orig = a.strip_citations

    def skip(md, kinds, cuts=(), **options):
        return orig(md, kinds, (), **options)

    spec = _spec(_ID_TWICE, _ID_CUT, record=False)
    with patch.object(a, "strip_citations", skip), patch.object(v, "strip_citations", skip):
        _, findings = _run(_ID_TWICE, spec)
    assert _errors(findings)


def test_declared_cut_applied_once_is_clean():
    result, findings = _run(_ID_TWICE, _spec(_ID_TWICE, _ID_CUT, record=False))
    assert not _errors(findings)
    assert "valid. *Id.* We affirm." in result.markdown


# --- E2: an Id. left after a removed brief is flagged by occurrence ------

def test_p3_id_after_declared_brief_cut_is_flagged():
    raw = "The court held the claim valid. Brief for Respondents 7 (conceding an issue). Id. at 8. We affirm."
    spec = _spec(raw, [{"after": "The court held the claim valid.",
                        "cite": "Brief for Respondents 7 (conceding an issue)."}])
    _, findings = _run(raw, spec)
    assert not _errors(findings)
    assert _checks(findings, "brief-id")


def test_p4_id_after_brief_survives_spacing_repair_and_is_flagged():
    raw = "The court held the claim valid. Brief for Respondents 7. Id ., at 8. We affirm."
    _, findings = _run(raw)
    assert _checks(findings, "brief-id")


def test_p8_noninitial_id_after_brief_is_flagged():
    raw = "The court held the claim valid. Brief for Respondents 7. The clause concerns Id. at 8. We affirm."
    _, findings = _run(raw)
    assert _checks(findings, "brief-id")


def test_id_after_an_intervening_authority_is_not_flagged():
    raw = ("The court held the claim valid. Brief for Respondents 7. See Smith v. Jones, "
           "1 U.S. 3 (1801). Id. at 8. We affirm.")
    _, findings = _run(raw)
    assert not _checks(findings, "brief-id")


def test_id_at_col_names_a_patent_and_is_not_flagged():
    raw = "The court held the claim valid. Brief for Respondents 7. Id. at col. 5. We affirm."
    _, findings = _run(raw)
    assert not _checks(findings, "brief-id")


def test_p12_declared_id_with_no_brief_before_it_is_flagged():
    raw = "The court held the claim valid. Id. at 5. We affirm."
    spec = _spec(raw, [{"after": "The court held the claim valid.", "cite": "Id. at 5."}])
    _, findings = _run(raw, spec)
    assert not _errors(findings)
    assert _checks(findings, "declared-id")


def test_declared_id_after_a_removed_brief_is_not_flagged():
    raw = "The court held the claim valid. Brief for Respondents 7. Id. at 5. We affirm."
    spec = _spec(raw, [{"after": "The court held the claim valid.", "cite": "Id. at 5."}])
    _, findings = _run(raw, spec)
    assert not _errors(findings)
    assert not _checks(findings, "declared-id")


# --- E3: spacing repairs only typographical stray spaces ------------------

@pytest.mark.parametrize("raw,kept", [
    ("The court held the claim valid .   . . We affirm.", "valid .   . . We"),       # P21
    ("The court held the claim valid .  . . We affirm.", "valid .  . . We"),         # P13
    ("The scalar product is x . y. Multiplication must use the dot operator.", "x . y."),  # P22
    ("The court wrote x , y in inline code `a , b`. We affirm.", "`a , b`"),         # P23
])
def test_spacing_leaves_ellipses_math_and_code_alone(raw, kept):
    result, findings = _run(raw)
    assert not _errors(findings)
    assert kept in result.markdown


def test_spacing_still_repairs_citation_spacing():
    raw = "The court cited Helsinn Healthcare S . A . v. Dr . Reddy's Labs . Ltd ., 855 F.3d 1356 , 1371. We affirm."
    result, findings = _run(raw)
    assert not _errors(findings)
    assert "S. A. v. Dr. Reddy's Labs. Ltd., 855 F.3d 1356, 1371." in result.markdown.replace("*", "")


def test_p14_verifier_rejects_a_producer_that_joins_an_ellipsis():
    raw = "The court held the claim valid .  . . We affirm."
    with patch.object(a, "_STRAY_SPACE_RE", re.compile(r"(?<=\w) (?=\.)")):
        _, findings = _run(raw)
    assert _errors(findings)


# --- E4: brief removal keeps signals and periods well formed -------------

def test_p1_brief_before_a_signalled_cite_is_left_for_the_editor():
    raw = "The court held the claim valid. See Brief for Respondents 7; See also Smith v. Jones, 1 U.S. 3. We affirm."
    result, findings = _run(raw)
    assert "See See" not in result.markdown
    assert not _errors(findings)


def test_p19_brief_before_court_prose_is_left_for_the_editor():
    raw = "The court held the claim valid. See Brief for Respondents 7; We hold the opposite on rehearing. We affirm."
    result, findings = _run(raw)
    assert "See We hold" not in result.markdown
    assert not _errors(findings)


def test_brief_head_before_a_real_authority_still_goes():
    raw = ("The court said so. See Brief for Petitioners 8; M. Lemley & J. Sherkow, The Antibody "
           "Patent Paradox, 132 Yale L. J. 994, 1003 (2023). We affirm.")
    result, findings = _run(raw)
    assert not _errors(findings)
    assert "See M. Lemley" in result.markdown


def test_p2_brief_tail_after_id_leaves_one_period():
    raw = "The court cited the same record. Id.; Brief for Respondents 7. The claim is valid."
    result, findings = _run(raw)
    assert not _errors(findings)
    assert ".." not in result.markdown.replace("*", "")
    assert "record. *Id.* The claim" in result.markdown


# --- E5: a semicolon-led keep keeps its separator -------------------------

def test_p20_semicolon_keep_keeps_the_semicolon():
    raw = "The court relied on this decision (2003); Brief for Respondents 7 (quoting Mayo, 566 U.S., at 71). We affirm."
    spec = _spec(raw, [{"after": "this decision (2003)",
                        "cite": "; Brief for Respondents 7 (quoting Mayo, 566 U.S., at 71)",
                        "keep": "Mayo, 566 U.S., at 71"}])
    result, findings = _run(raw, spec)
    assert not _errors(findings)
    assert "(2003); Mayo, 566 U.S., at 71." in result.markdown.replace("*", "")


# --- E6: declared-cut grammar stays narrow ---------------------------------

def test_p10_url_admitted_only_after_an_oral_argument_cite():
    raw = "The court held the claim valid. Brief for Respondents 7 https://court.invalid/doc We/reverse/all/claims. We affirm."
    spec = _spec(raw, [{"after": "The court held the claim valid.",
                        "cite": "Brief for Respondents 7 https://court.invalid/doc We/reverse/all/claims."}])
    _, findings = _run(raw, spec)
    assert _checks(findings, "invalid-removal")


def test_oral_argument_recording_link_is_admitted():
    raw = ("The court held the claim valid. See Oral Argument at 1:00-2:15 "
           "http://oralarguments.cafc.ucsourts.gov/ default.aspx?fl=2015-1244.mp3; see also "
           "'604 patent, col. 7. We affirm.")
    spec = _spec(raw, [{"after": "The court held the claim valid. See",
                        "cite": "Oral Argument at 1:00-2:15 http://oralarguments.cafc.ucsourts.gov/ default.aspx?fl=2015-1244.mp3; see also"}])
    _, findings = _run(raw, spec)
    assert not _checks(findings, "invalid-removal")


def test_p11_keep_must_name_an_authority():
    raw = "The court held the claim valid. Brief for Respondents 7 (quoting the circuit reversed all claims). We affirm."
    spec = _spec(raw, [{"after": "The court held the claim valid.",
                        "cite": "Brief for Respondents 7 (quoting the circuit reversed all claims)",
                        "keep": "the circuit reversed all claims"}])
    with pytest.raises(a.AnchorError):
        a.assemble(spec, raw)


@pytest.mark.parametrize("keep", [
    "Mayo, 566 U.S., at ----, 132 S.Ct., at 1297",
    "Flook, supra, at 593, n. 15",
])
def test_keep_accepts_the_alice_authorities(keep):
    assert a._KEEP_AUTHORITY_RE.match(keep)


def test_docketed_district_court_brief_with_exhibits_is_a_declared_cut():
    raw = ("The camera converts the stream. Id.; see also GoPro's Responsive Claim Construction Br. "
           "at Exs. J, K, Contour IP Holding, LLC v. GoPro, Inc., No. 3:17-cv-04738-WHO "
           "(N.D. Cal. May 18, 2018), ECF No. 235. In 2021, the court ruled.")
    spec = _spec(raw, [{"after": "converts the stream. Id.",
                        "cite": "; see also GoPro's Responsive Claim Construction Br. at Exs. J, K, "
                                "Contour IP Holding, LLC v. GoPro, Inc., No. 3:17-cv-04738-WHO "
                                "(N.D. Cal. May 18, 2018), ECF No. 235."}])
    result, findings = _run(raw, spec)
    assert not _errors(findings)
    assert "the stream. *Id.* In 2021" in result.markdown


def test_declared_id_with_a_bare_record_page_is_a_citation():
    raw = "He listed available addresses. Id. 1909. The court disagreed."
    spec = _spec(raw, [{"after": "He listed available addresses.", "cite": "Id. 1909."}])
    result, findings = _run(raw, spec)
    assert not _errors(findings)
    assert "addresses. The court" in result.markdown


def test_spacing_joins_a_period_before_a_paragraph_ellipsis():
    raw = "The Act says so. Act of Apr. 10, 1790, 1 Stat. 110 .\n\n. . .\n\nThe patent in dispute is here."
    spec = _spec(raw)
    spec["blocks"] = [{"type": "keep", "start": "The Act says so.", "end": "dispute is here."}]
    result, findings = _run(raw, spec)
    assert not _errors(findings)
    assert "1 Stat. 110.\n" in result.markdown


def test_declared_id_after_a_removed_record_cite_is_not_flagged():
    raw = "The device is shown. J. A. 41. The claim recites a bar. Id. at 62. We affirm."
    spec = _spec(raw, [{"after": "The claim recites a bar.", "cite": "Id. at 62."}])
    _, findings = _run(raw, spec)
    assert not _errors(findings)
    assert not _checks(findings, "declared-id")
