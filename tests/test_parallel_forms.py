"""Parallel-citation forms from the Volume II opinions (engine fix pass,
2026-12-20). Each snippet is the opinion's own text; the specs had removed
these parallels by declared fixes because the stripper missed them.
"""
import pytest

import casebook.assemble as a
import casebook.verify as v
from casebook.assemble import strip_citations


@pytest.mark.parametrize("before, after", [
    # U.S.P.Q. after F. Supp. (panduit, rite-hite, grain-processing).
    ("an accounting. 298 F.Supp. 435, 162 USPQ 114 (W.D.Mich.1969). That judgment",
     "an accounting. 298 F.Supp. 435 (W.D.Mich.1969). That judgment"),
    ("Rite-Hite Corp. v. Kelley Co., 774 F.Supp. 1514, 21 USPQ2d 1801 (E.D.Wis.1991). The",
     "Rite-Hite Corp. v. Kelley Co., 774 F.Supp. 1514 (E.D.Wis.1991). The"),
    ("tried to the court. Rite-Hite, 774 F.Supp. at 1514, 21 USPQ2d at 1801. Rite-Hite sought",
     "tried to the court. Rite-Hite, 774 F.Supp. at 1514. Rite-Hite sought"),
    # The older "326 at 335" pin, with a U.S.P.Q. parallel pinned the same way (panduit).
    ("Horvath v. McCord Radiator and Mfg. Co., 100 F.2d 326 at 335, 40 USPQ 394 at 403 (6th Cir. 1938), cert.",
     "Horvath v. McCord Radiator and Mfg. Co., 100 F.2d 326 at 335 (6th Cir. 1938), cert."),
    # Court of Claims parallels after the preferred cite (rite-hite).
    ("see Leesona Corp. v. United States, 599 F.2d 958, 974, 220 Ct.Cl. 234, 202 USPQ 424, 439, cert. denied",
     "see Leesona Corp. v. United States, 599 F.2d 958, 974, cert. denied"),
    # The Claims Court reporter is a preferred cite (madey).
    ("(citing Deuterium Corp. v. United States, 19 Cl.Ct. 624, 631, 14 USPQ2d 1636, 1642 (1990); Whittemore",
     "(citing Deuterium Corp. v. United States, 19 Cl.Ct. 624, 631 (1990); Whittemore"),
    # Nominative reporters after "U.S. (11 Wall.)" (phillips quoting Seymour and Hogg;
    # grain-processing; jazz-photo).
    ("citing Seymour v. Osborne, 78 U.S. (11 Wall.) 516, 546, 20 L.Ed. 33 (1870); see also",
     "citing Seymour v. Osborne, 78 U.S. (11 Wall.) 516, 546 (1870); see also"),
    ("See Hogg v. Emerson, 47 U.S. (6 How.) 437, 482, 12 L.Ed. 505 (1848) (the specification",
     "See Hogg v. Emerson, 47 U.S. (6 How.) 437, 482 (1848) (the specification"),
    ("Mowry v. Whitney, 81 U.S. (14 Wall.) 620, 651, 20 L.Ed. 860 (1871); King",
     "Mowry v. Whitney, 81 U.S. (14 Wall.) 620, 651 (1871); King"),
    # Parallels after a footnote pin (hikma-amarin; halo-pulse; teva).
    ("see Inwood Laboratories, Inc. v. Ives Laboratories, Inc., 456 U.S. 844, 847, n. 4, 102 S.Ct. 2182, 72 L.Ed.2d 606 (1982). They",
     "see Inwood Laboratories, Inc. v. Ives Laboratories, Inc., 456 U.S. 844, 847, n. 4 (1982). They"),
    ("379 U.S. 241, 255, n. 20, 84 S.Ct. 1526 , 12 L.Ed.2d 457 (1964).",
     "379 U.S. 241, 255, n. 20 (1964)."),
    # Parallels after a short-form at-pin, before a colon (hikma-amarin).
    ("an \"obvious alternative explanation,\" Twombly, 550 U.S., at 567, 127 S.Ct. 1955: Hikma was",
     "an \"obvious alternative explanation,\" Twombly, 550 U.S., at 567: Hikma was"),
    # A blank parallel after a real U.S. page (hikma-amarin).
    ("We granted certiorari, 607 U. S. 1147, \u2014 S.Ct. \u2014, 223 L.Ed.2d 553 (2026), to decide",
     "We granted certiorari, 607 U. S. 1147 (2026), to decide"),
])
def test_volume_two_parallels_removed(before, after):
    text, removed = strip_citations(before, ["parallel"])
    assert text == after
    assert removed and all(r["kind"] == "parallel" for r in removed)


@pytest.mark.parametrize("text", [
    # A district-court cite with no parallel is the citation itself.
    "Rite-Hite Corp. v. Kelley Co., 774 F.Supp. 1514 (E.D.Wis.1991).",
    # A Court of Claims cite standing alone is the only cite.
    "Pitcairn v. United States, 212 Ct.Cl. 168 (1976).",
    # "at" followed by prose is not a pin.
    "100 F.2d 326 at the time, 40 USPQ 394 was not decided.",
    # A dash in prose is not a blank page.
    "The rule \u2014 U.S. law since 1790 \u2014 is settled.",
    # A blank U.S. cite with no S. Ct. cite to keep stays as it is.
    "Cox Communications, Inc. v. Sony, 607 U.S. \u2014 (2026).",
    # A U.S.P.Q. cite with no official cite before it is the citation itself.
    "In re Hibberd, 227 U.S.P.Q. 443 (1985).",
])
def test_volume_two_non_parallels_left_alone(text):
    assert strip_citations(text, ["parallel"]) == (text, [])


def _spec(raw):
    return {"id": "probe", "case_name": "Probe v. Widget", "citation": "1 U.S. 1",
            "source": {"provider": "cap", "retrieved": "2026-12-20", "rights": "judicial-opinion"},
            "status": "draft", "strip_citations": ["parallel"],
            "blocks": [{"type": "keep", "start": raw[:18], "end": raw[-16:]}]}


@pytest.mark.parametrize("raw", [
    "The court so held. Madey relied on Pitcairn v. United States, 212 Ct.Cl. 168, 547 F.2d 1106, 192 USPQ 612 (1976), where it erred.",
    "The court so held. Horvath v. McCord Radiator, 100 F.2d 326 at 335, 40 USPQ 394 at 403 (6th Cir. 1938), cert. denied.",
    "The court so held. See Inwood Laboratories, 456 U.S. 844, 847, n. 4, 102 S.Ct. 2182, 72 L.Ed.2d 606 (1982). They agree.",
    "The court so held. We granted certiorari, 607 U. S. 1147, \u2014 S.Ct. \u2014, 223 L.Ed.2d 553 (2026), to decide it now.",
])
def test_new_parallel_removals_verify_clean(raw):
    spec = _spec(raw)
    result = a.assemble(spec, raw)
    findings = v.verify_case(spec, raw, result)
    assert not [f for f in findings if f.severity == "error"], findings
    assert result.audit["citations_removed"]



def test_verifier_rejects_a_blank_official_cut_with_no_s_ct_cite_after_it():
    # Fault injection: a producer that drops a blank U.S. cite with no S. Ct.
    # cite to take its place.
    from unittest.mock import patch
    raw = "The court so held. Cox Communications, Inc. v. Sony, 607 U.S. \u2014, (2026), and so do we."
    orig = a.strip_citations
    old = "607 U.S. \u2014, "

    def drop_blank(md, kinds, cuts=(), **options):
        log = a.RemovalLog()
        log.begin("parallel")
        at = md.index(old)
        log.edit(md, at, at + len(old))
        log.append({"kind": "parallel", "text": old.strip(" ,"), "removed": old})
        text, rest = orig(md[:at] + md[at + len(old):], kinds, cuts, **options)
        log.extend(rest)
        log.batches.extend(rest.batches)
        return text, log

    spec = _spec(raw)
    with patch.object(a, "strip_citations", drop_blank), patch.object(v, "strip_citations", drop_blank):
        result = a.assemble(spec, raw)
        findings = v.verify_case(spec, raw, result)
    assert "607 U.S." not in result.markdown
    assert [f for f in findings if f.severity == "error" and "S. Ct." in f.message], findings
