import json
from pathlib import Path

import pytest

from casebook import fetch as fetchmod


@pytest.fixture
def cap_payload():
    return json.loads(
        (Path(__file__).parent / "fixtures" / "cap_graham.json").read_text()
    )


def test_cap_fetch_writes_raw_and_meta(tmp_path, monkeypatch, cap_payload):
    monkeypatch.setattr(
        fetchmod, "_cap_get",
        lambda cite, session, requested: (cap_payload, 1, ["383 U.S. 1"]),
    )
    result = fetchmod.fetch_case(
        "383 U.S. 1", "graham", tmp_path, provider="cap"
    )
    assert result.raw_path.exists()
    assert result.meta_path.exists()
    assert result.provider == "cap"
    assert result.chars > 1000
    meta = json.loads(result.meta_path.read_text())
    assert meta["citation"] == "383 U.S. 1"
    assert meta["provider"] == "cap"
    assert "retrieved" in meta


def test_cap_miss_falls_back_to_courtlistener(tmp_path, monkeypatch):
    monkeypatch.setattr(
        fetchmod, "_cap_get", lambda cite, session, requested: (_ for _ in ()).throw(
            fetchmod.SourceMiss("no CAP coverage")
        )
    )
    monkeypatch.setattr(
        fetchmod, "_courtlistener_search",
        lambda cite, token, session: {"text": "OPINION TEXT " * 200,
                                      "id": 999, "url": "https://cl/999"},
    )
    result = fetchmod.fetch_case("32 F.4th 1161", "recent", tmp_path, provider="auto")
    assert result.provider == "courtlistener"
    assert "OPINION TEXT" in result.raw_path.read_text()


def test_both_sources_miss_raises(tmp_path, monkeypatch):
    def miss(*a, **k):
        raise fetchmod.SourceMiss("nope")

    monkeypatch.setattr(fetchmod, "_cap_get", miss)
    monkeypatch.setattr(fetchmod, "_courtlistener_search", miss)
    with pytest.raises(fetchmod.SourceMiss):
        fetchmod.fetch_case("1 Q.Z. 1", "ghost", tmp_path, provider="auto")


def test_empty_plain_text_does_not_win_over_html(monkeypatch):
    """Verified live 2026-08-14: Graham's plain_text is empty, html_lawbox is not."""
    calls = {}

    class FakeResp:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            pass

        def json(self):
            return self._payload

    class FakeSession:
        def get(self, url, params=None, headers=None, timeout=None):
            if "search" in url:
                return FakeResp(
                    {
                        "results": [
                            {
                                "citation": ["383 U.S. 1"],
                                "opinions": [{"id": 107160}],
                            }
                        ]
                    }
                )
            calls["detail"] = url
            return FakeResp(
                {
                    "plain_text": "",
                    "html_lawbox": "<p>383 U.S. 1 (1966)</p><p>*2 Real body text.</p>",
                    "xml_harvard": "<p>Mr. Justice Clark delivered.</p>",
                }
            )

    got = fetchmod._courtlistener_search("383 U.S. 1", "tok", FakeSession())
    assert got["field"] == "html_lawbox"
    assert "Real body text." in got["text"]
    assert "<p>" not in got["text"]
    assert "*2" in got["text"]           # star pagination survives
    assert "107160" in calls["detail"]


def test_cluster_without_nested_opinion_raises():
    class FakeResp:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            pass

        def json(self):
            return self._payload

    class FakeSession:
        def get(self, url, params=None, headers=None, timeout=None):
            return FakeResp(
                {
                    "results": [
                        {"caseName": "X v. Y", "citation": ["1 U.S. 1"], "opinions": []}
                    ]
                }
            )

    with pytest.raises(fetchmod.SourceMiss) as exc:
        fetchmod._courtlistener_search("1 U.S. 1", "tok", FakeSession())
    assert "opinion id" in str(exc.value)


def test_courtlistener_em_dash_mojibake_is_repaired():
    """Recorded byte sequence from opinion 107160 (Graham v. John Deere,
    383 U.S. 1), verified live against the CourtListener v4 API on
    2026-08-14: the raw HTTP response bytes at this offset are
    `\\xc2\\x97` -- valid UTF-8 for U+0097 -- exactly where the source
    opinion has an em dash. `requests` selects UTF-8 correctly for this
    response (JSON with no charset param defaults to UTF-8 per RFC 4627),
    so decoding the recorded bytes as UTF-8 reproduces exactly what
    `resp.json()` handed to `_courtlistener_search` -- the mojibake is
    baked into CourtListener's stored html_lawbox text itself, not
    introduced by our HTTP/JSON decoding."""
    raw_bytes = b"against the backdrop of the practices\xc2\x97eventually curtailed"
    decoded = raw_bytes.decode("utf-8")
    assert "\x97" in decoded  # confirms the recorded bytes reproduce the defect

    out = fetchmod._html_to_text(f"<p>{decoded}</p>")
    assert "\x97" not in out
    assert "practices—eventually curtailed" in out  # em dash, U+2014


def test_html_to_text_leaves_ordinary_text_untouched():
    out = fetchmod._html_to_text("<p>Ordinary opinion text, no mojibake.</p>")
    assert out.strip() == "Ordinary opinion text, no mojibake."


def test_token_prefers_env_then_credential_file(tmp_path, monkeypatch):
    monkeypatch.setenv("COURTLISTENER_TOKEN", "from-env")
    assert fetchmod.courtlistener_token() == "from-env"

    monkeypatch.delenv("COURTLISTENER_TOKEN", raising=False)
    keyfile = tmp_path / "api-key"
    keyfile.write_text("from-file\n")
    monkeypatch.setattr(fetchmod, "TOKEN_FILE", keyfile)
    assert fetchmod.courtlistener_token() == "from-file"

    keyfile.unlink()
    assert fetchmod.courtlistener_token() is None


def test_missing_token_produces_a_clear_source_miss(tmp_path, monkeypatch):
    monkeypatch.delenv("COURTLISTENER_TOKEN", raising=False)
    monkeypatch.setattr(fetchmod, "TOKEN_FILE", tmp_path / "absent")
    with pytest.raises(fetchmod.SourceMiss) as exc:
        fetchmod._courtlistener_search("1 U.S. 1", None, None)
    assert "TOKEN" in str(exc.value).upper()


@pytest.fixture
def cl_search_payload():
    return json.loads(
        (Path(__file__).parent / "fixtures" / "cl_graham.json").read_text()
    )


class _FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


def test_search_query_is_citation_field_scoped(cl_search_payload):
    """Regression pin for the live-verified fix: a bare-phrase query

    (q='"383 U.S. 1"') matches any opinion that merely cites the case, not
    the case itself — confirmed live 2026-08-14 against a Federal Circuit
    dissent that quotes Graham. The query must stay scoped to the citation
    field. A future refactor reverting this must fail here, not silently.
    """
    calls = {}

    class FakeSession:
        def get(self, url, params=None, headers=None, timeout=None):
            if "search" in url:
                calls["params"] = params
                return _FakeResp(cl_search_payload)
            return _FakeResp({"plain_text": "", "html_lawbox": "<p>text</p>"})

    fetchmod._courtlistener_search("383 U.S. 1", "tok", FakeSession())
    assert calls["params"]["q"] == 'citation:"383 U.S. 1"'


def test_real_cluster_fixture_matches_and_reports_metadata(cl_search_payload):
    """Exercises the recorded cl_graham.json search shape end-to-end: the
    citation-match guard against the real cluster, and the metadata the
    guard is supposed to surface.

    Note: this fixture was recorded with the pre-fix case-name query
    (q="Graham v. John Deere Co."), so it legitimately carries 20 results —
    Graham is still result[0], but this exercises the multi-result /
    ambiguity-recording path rather than the single-result path.
    """

    class FakeSession:
        def get(self, url, params=None, headers=None, timeout=None):
            if "search" in url:
                return _FakeResp(cl_search_payload)
            assert "107160" in url
            return _FakeResp(
                {"plain_text": "", "html_lawbox": "<p>Real Graham body text.</p>"}
            )

    got = fetchmod._courtlistener_search("383 U.S. 1", "tok", FakeSession())
    assert got["id"] == 107160
    assert "383 U.S. 1" in got["citation_match"]
    assert got["result_count"] == len(cl_search_payload["results"])
    assert got["competing_citations"] is not None
    assert len(got["competing_citations"]) == got["result_count"]
    assert "Real Graham body text." in got["text"]


def test_citation_mismatch_raises_source_miss():
    """If the top cluster's citation list doesn't contain the requested
    citation, refuse it instead of silently using the wrong case."""

    class FakeSession:
        def get(self, url, params=None, headers=None, timeout=None):
            return _FakeResp(
                {
                    "results": [
                        {
                            "caseName": "Wrong Case",
                            "citation": ["999 F.3d 1"],
                            "opinions": [{"id": 1}],
                        }
                    ]
                }
            )

    with pytest.raises(fetchmod.SourceMiss) as exc:
        fetchmod._courtlistener_search("383 U.S. 1", "tok", FakeSession())
    msg = str(exc.value)
    assert "383 U.S. 1" in msg
    assert "999 F.3d 1" in msg


def test_citation_match_tolerates_whitespace_differences():
    class FakeSession:
        def get(self, url, params=None, headers=None, timeout=None):
            if "search" in url:
                return _FakeResp(
                    {
                        "results": [
                            {
                                "caseName": "X",
                                "citation": ["383  U.S.   1"],
                                "opinions": [{"id": 1}],
                            }
                        ]
                    }
                )
            return _FakeResp({"plain_text": "", "html_lawbox": "<p>text</p>"})

    got = fetchmod._courtlistener_search("383 U.S. 1", "tok", FakeSession())
    assert got["id"] == 1


def test_ambiguous_results_are_recorded_not_silently_resolved():
    class FakeSession:
        def get(self, url, params=None, headers=None, timeout=None):
            if "search" in url:
                return _FakeResp(
                    {
                        "results": [
                            {
                                "caseName": "A",
                                "citation": ["383 U.S. 1"],
                                "opinions": [{"id": 1}],
                            },
                            {
                                "caseName": "B",
                                "citation": ["383 U.S. 1", "other cite"],
                                "opinions": [{"id": 2}],
                            },
                        ]
                    }
                )
            return _FakeResp({"plain_text": "", "html_lawbox": "<p>text</p>"})

    got = fetchmod._courtlistener_search("383 U.S. 1", "tok", FakeSession())
    assert got["result_count"] == 2
    assert len(got["competing_citations"]) == 2


def test_fetch_case_records_courtlistener_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(
        fetchmod,
        "_courtlistener_search",
        lambda cite, token, session: {
            "text": "OPINION TEXT " * 200,
            "id": 999,
            "url": "https://cl/999",
            "opinion_type": "majority",
            "citation_match": ["1 U.S. 1"],
            "result_count": 1,
            "competing_citations": None,
        },
    )
    result = fetchmod.fetch_case("1 U.S. 1", "x", tmp_path, provider="courtlistener")
    meta = json.loads(result.meta_path.read_text())
    assert meta["courtlistener_opinion_id"] == 999
    assert meta["courtlistener_opinion_type"] == "majority"
    assert meta["courtlistener_matched_citation"] == ["1 U.S. 1"]
    assert meta["courtlistener_result_count"] == 1
    assert "courtlistener_competing_citations" not in meta


def test_dissent_not_chosen_over_lead_opinion():
    """Federal Circuit clusters routinely carry sibling dissents/concurrences
    alongside the majority — pick the non-dissent, non-concurrence opinion."""

    class FakeSession:
        def get(self, url, params=None, headers=None, timeout=None):
            if "search" in url:
                return _FakeResp(
                    {
                        "results": [
                            {
                                "caseName": "X",
                                "citation": ["1 F.4th 1"],
                                "opinions": [
                                    {"id": 10, "type": "dissent"},
                                    {"id": 11, "type": "majority"},
                                ],
                            }
                        ]
                    }
                )
            assert "11" in url
            return _FakeResp({"plain_text": "", "html_lawbox": "<p>Majority text.</p>"})

    got = fetchmod._courtlistener_search("1 F.4th 1", "tok", FakeSession())
    assert got["id"] == 11
    assert got["opinion_type"] == "majority"


def test_partial_dissent_not_chosen_over_combined_opinion():
    """Ariad's en banc cluster, verbatim from CourtListener on 2026-08-14.
    "in-part-opinion" is Rader's dissent-in-part; it contains neither
    "dissent" nor "concur", so an exclusion filter admits it and, being
    first, it wins. The whole reason Ariad is in a casebook -- the
    majority's written-description holding -- is not in that opinion."""

    class FakeSession:
        def get(self, url, params=None, headers=None, timeout=None):
            if "search" in url:
                return _FakeResp(
                    {
                        "results": [
                            {
                                "caseName": "Ariad Pharmaceuticals, Inc. v. Eli Lilly and Co.",
                                "citation": ["598 F.3d 1336"],
                                "opinions": [
                                    {"id": 9413000, "type": "in-part-opinion"},
                                    {"id": 9413001, "type": "in-part-opinion"},
                                    {"id": 599, "type": "combined-opinion"},
                                    {"id": 9412998, "type": "lead-opinion"},
                                    {"id": 9412999, "type": "concurrence-opinion"},
                                ],
                            }
                        ]
                    }
                )
            assert "/599/" in url, f"fetched the wrong opinion: {url}"
            return _FakeResp({"plain_text": "", "html_lawbox": "<p>Full case.</p>"})

    got = fetchmod._courtlistener_search("598 F.3d 1336", "tok", FakeSession())
    assert got["id"] == 599
    assert got["opinion_type"] == "combined-opinion"


def test_lead_opinion_used_when_no_combined_opinion_exists():
    class FakeSession:
        def get(self, url, params=None, headers=None, timeout=None):
            if "search" in url:
                return _FakeResp(
                    {
                        "results": [
                            {
                                "caseName": "X",
                                "citation": ["1 F.4th 1"],
                                "opinions": [
                                    {"id": 10, "type": "in-part-opinion"},
                                    {"id": 11, "type": "lead-opinion"},
                                ],
                            }
                        ]
                    }
                )
            assert "/11/" in url
            return _FakeResp({"plain_text": "", "html_lawbox": "<p>Lead.</p>"})

    got = fetchmod._courtlistener_search("1 F.4th 1", "tok", FakeSession())
    assert got["id"] == 11


def test_refuses_to_guess_when_no_opinion_carries_the_holding():
    """A cluster of nothing but separate opinions is a sourcing problem a
    human has to look at -- guessing produces a well-formed wrong casebook."""

    class FakeSession:
        def get(self, url, params=None, headers=None, timeout=None):
            return _FakeResp(
                {
                    "results": [
                        {
                            "caseName": "X",
                            "citation": ["1 F.4th 1"],
                            "opinions": [
                                {"id": 10, "type": "in-part-opinion"},
                                {"id": 12, "type": "dissent"},
                            ],
                        }
                    ]
                }
            )

    with pytest.raises(fetchmod.SourceMiss) as excinfo:
        fetchmod._courtlistener_search("1 F.4th 1", "tok", FakeSession())
    assert "in-part-opinion" in str(excinfo.value)


@pytest.mark.parametrize(
    "src,want",
    [
        # Real damage, verbatim from amgen.md (CourtListener slip opinion).
        ("the blood- stream", "the bloodstream"),
        ("an- tibodies", "antibodies"),
        ("Fed- eral Circuit", "Federal Circuit"),
        # The phrase this defect made unquotable.
        ('a hunting li- cense.', "a hunting license."),
        # Broken words whose tail is itself a function word. Verbatim from
        # rosaire.md; a follows-only guard leaves these broken.
        ("the pri- or art", "the prior art"),
        ("a fact- or in the analysis", "a factor in the analysis"),
        ("with- in the statutory bar", "within the statutory bar"),
        # A suspended compound must not suppress a real break nearby.
        ("pre- and post-trial fact- ors", "pre- and post-trial factors"),
        # Suspended compounds: the hyphen is the author's, the space is real.
        ("pre- and post-trial motions", "pre- and post-trial motions"),
        ("co- or counter-claim", "co- or counter-claim"),
        ("the pre- to post-war era", "the pre- to post-war era"),
        # Not a lowercase-to-lowercase break: left alone.
        ("Section 112- A applies", "Section 112- A applies"),
        ("the 5- year term", "the 5- year term"),
    ],
)
def test_line_break_hyphenation_rejoined(src, want):
    assert fetchmod._rejoin_hyphenation(src) == want


def test_hyphenation_repair_is_wired_into_clean():
    assert "bloodstream" in fetchmod._clean("into the blood- stream today")


PRETTY_PRINTED_EM = '''<p id="b1371-15">
  Where no facts are in dispute, the question is one of law.
  <em>
   In
  </em>
  re
  <em>
   Cronyn,
  </em>
  890 F.2d 1158, 1159 (Fed.Cir.1989). Reviewed de novo.
 </p>
<p id="b1371-16">
  Next paragraph here.
 </p>'''


def test_pretty_printed_inline_tag_does_not_split_a_paragraph():
    # Regression: xml_harvard puts each <em> on its own indented line. Removing
    # the tag left the bracketing newlines adjacent, so every italicised case
    # name became a standalone paragraph and citations fractured mid-sentence.
    out = fetchmod._html_to_text(PRETTY_PRINTED_EM)
    paragraphs = [p for p in out.split("\n\n") if p.strip()]
    assert len(paragraphs) == 2
    assert "In re Cronyn, 890 F.2d 1158" in paragraphs[0]
    assert paragraphs[1] == "Next paragraph here."


def test_block_tags_still_separate_paragraphs():
    out = fetchmod._html_to_text("<p>First.</p><p>Second.</p>")
    assert [p for p in out.split("\n\n") if p.strip()] == ["First.", "Second."]


def test_block_sentinel_never_survives_into_output():
    assert "\x00" not in fetchmod._html_to_text(PRETTY_PRINTED_EM)


def test_control_characters_stripped(tmp_path, monkeypatch):
    monkeypatch.setattr(
        fetchmod, "_courtlistener_search",
        lambda cite, token, session: {"text": "clean■ text\r\nhere", "id": 1, "url": "u"},
    )
    result = fetchmod.fetch_case("1 U.S. 1", "x", tmp_path, provider="courtlistener")
    body = result.raw_path.read_text()
    assert "■" not in body
    assert "\r" not in body


# --- CAP wrong-case guard (Blocker 2) ---------------------------------------


class _CapResp:
    def __init__(self, status, payload=None):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload


class _CapSession:
    """Serves a reporter page whose ordinals hold different cases."""

    def __init__(self, by_ordinal):
        self.by_ordinal = by_ordinal
        self.requested = []

    def get(self, url, timeout=None):
        ordinal = int(url.rsplit("-", 1)[1].split(".")[0])
        self.requested.append(ordinal)
        payload = self.by_ordinal.get(ordinal)
        if payload is None:
            return _CapResp(404)
        return _CapResp(200, payload)


def _cap_case(cite, name):
    return {"name_abbreviation": name, "citations": [{"type": "official", "cite": cite}]}


def test_cap_walks_past_a_wrong_case_sharing_the_reporter_page(cap_payload):
    """Two cases can begin on one reporter page -- that is what the ordinal
    is for. Returning the first HTTP 200 answers "is there a case here", not
    "is this the case"."""
    from casebook.reporters import parse_citation

    session = _CapSession({
        1: _cap_case("383 U.S. 5", "Some Other Case"),  # same page, wrong case
        2: cap_payload,                                 # Graham
    })
    payload, ordinal, citations = fetchmod._cap_get(
        parse_citation("383 U.S. 1"), session, "383 U.S. 1"
    )
    assert ordinal == 2
    assert "383 U.S. 1" in citations
    assert payload["name_abbreviation"] == cap_payload["name_abbreviation"]


def test_cap_raises_source_miss_when_no_ordinal_carries_the_citation():
    from casebook.reporters import parse_citation

    session = _CapSession({
        1: _cap_case("383 U.S. 5", "Wrong One"),
        2: _cap_case("383 U.S. 9", "Wrong Two"),
    })
    with pytest.raises(fetchmod.SourceMiss) as exc:
        fetchmod._cap_get(parse_citation("383 U.S. 1"), session, "383 U.S. 1")
    message = str(exc.value)
    assert "383 U.S. 1" in message
    assert "Wrong One" in message
    assert "mismatch" in message
    assert session.requested == [1, 2, 3]  # the whole walk was tried


def test_cap_absent_page_still_reports_no_coverage():
    from casebook.reporters import parse_citation

    session = _CapSession({})
    with pytest.raises(fetchmod.SourceMiss) as exc:
        fetchmod._cap_get(parse_citation("383 U.S. 1"), session, "383 U.S. 1")
    assert "no case at" in str(exc.value)


def test_cap_matches_a_parallel_citation_and_tolerates_a_trailing_year(cap_payload):
    """`_citation_matches` is shared with the CourtListener path, so both
    providers accept and reject the same things."""
    from casebook.reporters import parse_citation

    session = _CapSession({1: cap_payload})
    _, ordinal, cites = fetchmod._cap_get(
        parse_citation("383 U.S. 1 (1966)"), session, "383 U.S. 1 (1966)"
    )
    assert ordinal == 1
    # the fixture also carries parallel cites, which match on their own
    session2 = _CapSession({1: cap_payload})
    _, _, _ = fetchmod._cap_get(
        parse_citation("86 S. Ct. 684"), session2, "86 S. Ct. 684"
    )


def test_cap_fetch_records_what_it_matched_in_the_metadata(tmp_path, monkeypatch, cap_payload):
    monkeypatch.setattr(
        fetchmod, "_cap_get",
        lambda cite, session, requested: (cap_payload, 2, ["383 U.S. 1"]),
    )
    result = fetchmod.fetch_case("383 U.S. 1", "graham", tmp_path, provider="cap")
    meta = json.loads(result.meta_path.read_text())
    assert meta["cap_ordinal"] == 2
    assert meta["cap_matched_citation"] == ["383 U.S. 1"]
    assert "Graham" in meta["cap_case_name"]


# --- the paragraph invariant (Major 1) --------------------------------------


def _violates_invariant(text):
    """Paragraphs must be blank-line separated with no internal newline."""
    return [p for p in text.split("\n\n") if "\n" in p]


def test_cap_raw_file_has_blank_line_delimited_paragraphs(tmp_path, monkeypatch, cap_payload):
    """The committed CAP fixture has 132 lines and ZERO blank lines, so
    `assemble._crosses_paragraph` had no signal at all on this provider."""
    from casebook.assemble import _crosses_paragraph

    source_text = cap_payload["casebody"]["opinions"][0]["text"]
    assert "\n\n" not in source_text
    assert source_text.count("\n") > 100

    monkeypatch.setattr(
        fetchmod, "_cap_get",
        lambda cite, session, requested: (cap_payload, 1, ["383 U.S. 1"]),
    )
    raw = fetchmod.fetch_case(
        "383 U.S. 1", "graham", tmp_path, provider="cap"
    ).raw_path.read_text()

    assert "\n\n" in raw
    assert not _violates_invariant(raw)
    paragraphs = raw.split("\n\n")
    assert len(paragraphs) > 100
    # a span covering two paragraphs is now correctly seen as crossing one
    assert _crosses_paragraph("\n\n".join(paragraphs[:2]))
    assert not _crosses_paragraph(paragraphs[0])


def test_courtlistener_raw_file_has_blank_line_delimited_paragraphs(tmp_path, monkeypatch):
    """Same invariant, established deliberately rather than as a side effect
    of `<p>` and `</p>` both mapping to a newline. Source-formatting
    newlines inside a paragraph are folded back to spaces."""
    html = (
        "<p>First paragraph, whose HTML source\nhappens to wrap across\n"
        "three lines.</p>\n<p>Second paragraph.</p>"
    )
    monkeypatch.setattr(
        fetchmod, "_courtlistener_search",
        lambda cite, token, session: {"text": fetchmod._html_to_text(html),
                                      "id": 1, "url": "https://cl/1"},
    )
    raw = fetchmod.fetch_case(
        "1 U.S. 1", "x", tmp_path, provider="courtlistener"
    ).raw_path.read_text()

    assert not _violates_invariant(raw)
    assert raw.split("\n\n") == [
        "First paragraph, whose HTML source happens to wrap across three lines.",
        "Second paragraph.",
    ]


def test_hard_wrapped_plain_text_is_unwrapped_not_shattered():
    """CourtListener's `plain_text` is hard-wrapped with blank lines between
    paragraphs -- the opposite convention from CAP's, where every newline is
    a paragraph break."""
    got = fetchmod._unwrap_paragraphs(
        "A paragraph hard-wrapped\nat eighty columns.\n\nAnd the next one.\n"
    )
    assert got == "A paragraph hard-wrapped at eighty columns.\n\nAnd the next one."


def test_paragraph_normalisation_is_idempotent(cap_payload):
    once = fetchmod._split_paragraphs(cap_payload["casebody"]["opinions"][0]["text"])
    assert fetchmod._unwrap_paragraphs(once) == once
    assert fetchmod._split_paragraphs(once) == once


def test_cp1252_repair_covers_plain_text_too():
    """The repair used to live only in `_html_to_text`, so the one text
    field that bypasses HTML also bypassed the repair."""

    class FakeResp:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            pass

        def json(self):
            return self._payload

    class FakeSession:
        def get(self, url, params=None, headers=None, timeout=None):
            if "search" in url:
                return FakeResp(
                    {"results": [{"citation": ["1 U.S. 1"], "opinions": [{"id": 5}]}]}
                )
            return FakeResp({"plain_text": "the patent\x97an old one"})

    got = fetchmod._courtlistener_search("1 U.S. 1", "tok", FakeSession())
    assert got["field"] == "plain_text"
    assert "\x97" not in got["text"]
    assert "patent—an old one" in got["text"]


# ---------------------------------------- auto mode survives CourtListener failure

class _StatusResp:
    def __init__(self, status, payload=None):
        self.status_code = status
        self._payload = payload or {}

    def raise_for_status(self):
        import requests
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Client Error", response=self)

    def json(self):
        return self._payload


class _StubSession:
    """CourtListener answers with `cl` (a status or an exception); CAP
    answers from the fixture."""

    def __init__(self, cl, cap_payload):
        self.cl, self.cap_payload, self.urls = cl, cap_payload, []

    def get(self, url, params=None, headers=None, timeout=None):
        self.urls.append(url)
        if "courtlistener" in url:
            if isinstance(self.cl, Exception):
                raise self.cl
            return _StatusResp(self.cl)
        return _StatusResp(200, self.cap_payload)


@pytest.fixture
def with_token(monkeypatch):
    monkeypatch.setenv("COURTLISTENER_TOKEN", "test-token")


def _cap_ok(monkeypatch, cap_payload):
    monkeypatch.setattr(fetchmod, "_cap_get",
                        lambda cite, session, requested: (cap_payload, 1, ["383 U.S. 1"]))


@pytest.mark.parametrize("failure", [401, 429, "timeout", "connection"])
def test_auto_falls_back_to_cap_on_courtlistener_failure(
        tmp_path, monkeypatch, cap_payload, with_token, failure):
    import requests
    cl = {"timeout": requests.Timeout("read timed out"),
          "connection": requests.ConnectionError("no route")}.get(failure, failure)
    session = _StubSession(cl, cap_payload)
    _cap_ok(monkeypatch, cap_payload)
    with pytest.warns(fetchmod.ProviderFallbackWarning, match="falling back to CAP"):
        result = fetchmod.fetch_case("383 U.S. 1", "graham", tmp_path,
                                     provider="auto", session=session)
    assert result.provider == "cap"
    assert any("courtlistener" in u for u in session.urls)
    meta = json.loads(result.meta_path.read_text())
    assert meta["misses"] and "falling back to CAP" in meta["misses"][0]
    assert "test-token" not in result.meta_path.read_text()


def test_explicit_courtlistener_still_raises_on_http_error(
        tmp_path, monkeypatch, cap_payload, with_token):
    import requests
    session = _StubSession(401, cap_payload)
    with pytest.raises(requests.HTTPError):
        fetchmod.fetch_case("383 U.S. 1", "graham", tmp_path,
                            provider="courtlistener", session=session)


def test_auto_without_token_uses_cap_and_never_calls_courtlistener(
        tmp_path, monkeypatch, cap_payload):
    monkeypatch.delenv("COURTLISTENER_TOKEN", raising=False)
    monkeypatch.setattr(fetchmod, "TOKEN_FILE", tmp_path / "absent")
    session = _StubSession(500, cap_payload)
    _cap_ok(monkeypatch, cap_payload)
    result = fetchmod.fetch_case("383 U.S. 1", "graham", tmp_path / "out",
                                 provider="auto", session=session)
    assert result.provider == "cap"
    assert not any("courtlistener" in u for u in session.urls)
