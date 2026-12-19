

def test_case_name_before_a_slip_placeholder_cite_is_whole():
    from casebook.italics import italicize_citations
    text = "the public. Helsinn Healthcare S. A. v. Dr. Reddy's Labs. Ltd., ---F.Supp.3d ----, ----, 2016 WL 832089.\n"
    out, _ = italicize_citations(text, {"id": "t"})
    assert "*Helsinn Healthcare S. A. v. Dr. Reddy's Labs. Ltd.*, ---F.Supp.3d" in out
