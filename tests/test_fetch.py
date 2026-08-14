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
    monkeypatch.setattr(fetchmod, "_cap_get", lambda cite, session: cap_payload)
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
        fetchmod, "_cap_get", lambda cite, session: (_ for _ in ()).throw(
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


def test_control_characters_stripped(tmp_path, monkeypatch):
    monkeypatch.setattr(
        fetchmod, "_courtlistener_search",
        lambda cite, token, session: {"text": "clean■ text\r\nhere", "id": 1, "url": "u"},
    )
    result = fetchmod.fetch_case("1 U.S. 1", "x", tmp_path, provider="courtlistener")
    body = result.raw_path.read_text()
    assert "■" not in body
    assert "\r" not in body
