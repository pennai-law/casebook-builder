"""Record and appendix cites the Volume II opinions use (engine fix pass,
2026-12-20). Each form was rejected by the citation grammar, so the specs
worked around it with a declared fix or an omit. Each must now pass as a
declared cut, silently, and the grammar must still refuse prose and
ordinary reporter cites.
"""
import pytest

import casebook.assemble as a
import casebook.verify as v
from casebook.verify import _cite_grammar_problem


def _spec(raw, cuts, record=True):
    s = {"id": "probe", "case_name": "Probe v. Widget", "citation": "1 U.S. 1",
         "source": {"provider": "cap", "retrieved": "2026-12-20", "rights": "judicial-opinion"},
         "status": "draft",
         "blocks": [{"type": "keep", "start": raw[:18], "end": raw[-16:]}],
         "cut_citations": cuts}
    if record:
        s["strip_citations"] = ["record"]
    return s


def _run(raw, cuts, record=True):
    spec = _spec(raw, cuts, record)
    result = a.assemble(spec, raw)
    return result, v.verify_case(spec, raw, result)


# The forms as the Volume II opinions print them (microsoft-att, merck-integra,
# teva, akamai-2015, global-tech, ecofactor, panduit, halo-pulse).
RECORD_FORMS = [
    "App. to Pet. for Cert. 45a-46a",
    "Id., at 42a",
    "Id., at 1145a",
    "App. 277a, 285a-298a",
    "Id., at 129a",
    "J.A. 587 at 121:22-122:22",
    "App. to Brief for Respondent 49",
    "see id., at 78a-86a",
    "App. in No. 2009-1099 etc. (CA Fed.), pp. A-1904 to A-1906",
    "S.A. 961\u201380",
    "PX 58",
    "(PX 58)",
    "id., at 223a-224a",
    "Supp. App. SA11-SA19",
    "App. to Pet. for Cert. in No. 14-1513, p. 64a",
    "App. in No. 14-1520, pp. 483-484",
]


@pytest.mark.parametrize("cite", RECORD_FORMS)
def test_record_form_is_citation_grammar(cite):
    assert _cite_grammar_problem(cite, False, True) is None
    assert _cite_grammar_problem(cite + ".", False, True) is None


NOT_CITES = [
    "550 U.S. 398",
    "see the record",
    "App. 12 shows the device",
    "App. to Brief for the reasons given",
    "App. in No. 2009-1099 held that",
    "S.A. Smith testified",
    "PX 58 was a memo",
    "Id., at 42 a",
    "Id., at 42ab",
    "J.A. 587 at 121:22-122:22 and more",
    "(PX 58 and PX 59 show it)",
]


@pytest.mark.parametrize("text", NOT_CITES)
def test_grammar_still_refuses_prose(text):
    assert _cite_grammar_problem(text, False, True) is not None


def _quiet(findings):
    return [f for f in findings if f.severity in ("error", "warning")]


def test_microsoft_att_appendix_and_id_cuts_are_silent():
    raw = ("Windows is sold to users abroad. App. to Pet. for Cert. 45a-46a. The court "
           "found induced infringement of the patent. Id., at 42a. We reverse the judgment.")
    result, findings = _run(raw, [
        {"after": "Windows is sold to users abroad.", "cite": "App. to Pet. for Cert. 45a-46a."},
        {"after": "induced infringement of the patent.", "cite": "Id., at 42a."},
    ])
    assert not _quiet(findings), findings
    assert "abroad. The court" in result.markdown
    assert "patent. We reverse" in result.markdown


def test_id_at_an_appendix_page_needs_no_antecedent():
    # "at 42a" names a page of the appendix: the Id. can mean nothing else.
    raw = "The jury so found on the verdict form. Id., at 1145a. We affirm the judgment below."
    _, findings = _run(raw, [{"after": "The jury so found on the verdict form.", "cite": "Id., at 1145a."}])
    assert not _quiet(findings), findings


def test_id_at_a_reporter_page_still_needs_an_antecedent():
    raw = "The jury so found on the verdict form. Id., at 1145. We affirm the judgment below."
    _, findings = _run(raw, [{"after": "The jury so found on the verdict form.", "cite": "Id., at 1145."}])
    assert [f for f in findings if f.check == "declared-id"]


def test_comma_joined_cut_takes_its_comma():
    # ecofactor: "was unreliable, S.A. 961–80." -> "was unreliable."
    raw = "The expert said the method was unreliable, S.A. 961\u201380. The court admitted it anyway."
    result, findings = _run(raw, [{"after": "the method was unreliable", "cite": ", S.A. 961\u201380"}])
    assert not _quiet(findings), findings
    assert "was unreliable. The court" in result.markdown


def test_comma_joined_id_cut_is_still_checked_for_an_antecedent():
    raw = "He was a named inventor on many patents, see id., at 78. He knew the art well."
    _, findings = _run(raw, [{"after": "a named inventor on many patents", "cite": ", see id., at 78"}])
    assert [f for f in findings if f.check == "declared-id"]


def test_comma_joined_appendix_id_cut_is_silent():
    # global-tech
    raw = "He was a named inventor on many patents, see id., at 78a-86a. He knew the art well."
    result, findings = _run(raw, [{"after": "a named inventor on many patents", "cite": ", see id., at 78a-86a"}])
    assert not _quiet(findings), findings
    assert "many patents. He knew" in result.markdown


def test_exhibit_parenthetical_is_a_declared_cut():
    # panduit: "intra-company memo (PX 58), and"
    raw = "Stanley's intra-company memo (PX 58), and its sales data, showed the demand."
    result, findings = _run(raw, [{"after": "Stanley's intra-company memo", "cite": "(PX 58)"}])
    assert not _quiet(findings), findings
    assert "memo, and its" in result.markdown


def test_line_pinned_joint_appendix_cut():
    # akamai-2015
    raw = ("Limelight's service will not be available. J.A. 587 at 121:22-122:22. "
           "The customer must tag the content.")
    result, findings = _run(raw, [{"after": "Limelight's service will not be available.",
                                   "cite": "J.A. 587 at 121:22-122:22."}])
    assert not _quiet(findings), findings
    assert "available. The customer" in result.markdown


def test_docketed_appendix_cut():
    # global-tech
    raw = ("Pentalpha knew that products made for the U. S. market usually do not bear "
           "U. S. patent markings, App. in No. 2009-1099 etc. (CA Fed.), pp. A-1904 to A-1906, "
           "and it copied them anyway.")
    result, findings = _run(raw, [{"after": "usually do not bear U. S. patent markings",
                                   "cite": ", App. in No. 2009-1099 etc. (CA Fed.), pp. A-1904 to A-1906"}])
    assert not _quiet(findings), findings
    assert "patent markings, and it copied" in result.markdown
