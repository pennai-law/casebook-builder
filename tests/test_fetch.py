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
                return FakeResp({"results": [{"opinions": [{"id": 107160}]}]})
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
            return FakeResp({"results": [{"caseName": "X v. Y", "opinions": []}]})

    with pytest.raises(fetchmod.SourceMiss) as exc:
        fetchmod._courtlistener_search("1 U.S. 1", "tok", FakeSession())
    assert "opinion id" in str(exc.value)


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


def test_control_characters_stripped(tmp_path, monkeypatch):
    monkeypatch.setattr(
        fetchmod, "_courtlistener_search",
        lambda cite, token, session: {"text": "clean■ text\r\nhere", "id": 1, "url": "u"},
    )
    result = fetchmod.fetch_case("1 U.S. 1", "x", tmp_path, provider="courtlistener")
    body = result.raw_path.read_text()
    assert "■" not in body
    assert "\r" not in body
