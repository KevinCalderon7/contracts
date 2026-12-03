"""search_opportunities tests. Offline: committed fixtures or a fake sam.search. Never hits SAM.gov."""

import asyncio
import dataclasses
import json
from datetime import date

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

import server.app as app
from cache import Cache
from server import sam

RAW = {
    "noticeId": "abc123",
    "title": "IT Help Desk Support",
    "solicitationNumber": "36C10B26Q0001",
    "fullParentPathName": "VETERANS AFFAIRS, DEPARTMENT OF.VETERANS AFFAIRS, DEPARTMENT OF.TECHNOLOGY ACQUISITION CENTER",
    "type": "Solicitation",
    "postedDate": "2026-11-20",
    "responseDeadLine": "2026-12-15T17:00:00-05:00",
    "naicsCode": "541512",
    "classificationCode": "DA01",
    "typeOfSetAsideDescription": "Total Small Business Set-Aside (FAR 19.5)",
    "typeOfSetAside": "SBA",
    "active": "Yes",
    "placeOfPerformance": {"city": {"name": "Austin"}, "state": {"code": "TX"}},
    "uiLink": "https://sam.gov/opp/abc123/view",
    "description": "https://api.sam.gov/prod/opportunities/v1/noticedesc?noticeid=abc123",
}


def call(args: dict) -> dict:
    result = asyncio.run(app.mcp.call_tool("search_opportunities", args))
    return json.loads(result.content[0].text)


@pytest.fixture
def online(tmp_path, monkeypatch):
    """Online cache in tmp_path + a fake key. Tests still must replace sam.search."""
    monkeypatch.setattr(app, "cache", Cache(tmp_path / "c.sqlite", tmp_path / "fx", offline=False))
    monkeypatch.setattr(app, "settings", dataclasses.replace(app.settings, sam_api_key="SECRET-KEY"))


def fake_search(response=None, exc=None):
    calls = []

    async def _search(api_key, *args):
        calls.append((api_key, *args))
        if exc:
            raise exc
        return response

    _search.calls = calls
    return _search


def status_error(code: int) -> httpx.HTTPStatusError:
    req = httpx.Request("GET", f"{sam.SEARCH_URL}?ncode=541512&api_key=SECRET-KEY")
    resp = httpx.Response(code, request=req, text=f"error for {req.url}")
    return httpx.HTTPStatusError(f"{code} for url {req.url}", request=req, response=resp)


def assert_no_httpx_in_chain(exc: BaseException) -> None:
    """The httpx error (whose message has the full URL + key) must not be reachable from the
    raised error, or a traceback logger could print it."""
    while exc is not None:
        assert not isinstance(exc, httpx.HTTPError)
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)


# --- pure functions ------------------------------------------------------


def test_build_params_uses_sam_date_format_and_never_the_key():
    params = sam.build_params("541512", "cloud", 30, 25, today=date(2026, 11, 30))
    assert params == {
        "postedFrom": "10/31/2026",
        "postedTo": "11/30/2026",
        "ncode": "541512",
        "limit": 25,
        "offset": 0,
        "title": "cloud",
    }


def test_redact_hides_api_key_values():
    url = "https://api.sam.gov/x?ncode=1&api_key=abc-123&limit=5"
    assert sam.redact(url) == "https://api.sam.gov/x?ncode=1&api_key=***&limit=5"


def test_trim_opportunity_keeps_agent_fields_only():
    t = sam.trim_opportunity(RAW)
    assert t["id"] == "abc123"
    assert t["agency"] == "VETERANS AFFAIRS, DEPARTMENT OF"
    assert t["office"] == "TECHNOLOGY ACQUISITION CENTER"
    assert t["active"] is True
    assert t["place_of_performance"] == "Austin, TX"
    assert "description" not in t  # that link needs the api_key to open


def test_trim_opportunity_handles_missing_optional_fields():
    t = sam.trim_opportunity({"noticeId": "x"})
    assert t["id"] == "x"
    assert t["agency"] is None and t["office"] is None and t["place_of_performance"] is None
    assert t["active"] is False


def test_trim_opportunity_turns_empty_strings_into_none():
    # SAM sends "" for some missing deadlines/set-asides; "" would fail datetime parsing downstream.
    t = sam.trim_opportunity({"noticeId": "x", "responseDeadLine": "", "typeOfSetAside": ""})
    assert t["response_deadline"] is None and t["set_aside_code"] is None


# --- tool behavior -------------------------------------------------------


@pytest.mark.parametrize(
    "args, msg",
    [
        ({"naics": "5415"}, "call once per child code"),
        ({"naics": "54-151"}, "exactly 6 digits"),
        ({"naics": "541512", "posted_within_days": 0}, "between 1 and 365"),
        ({"naics": "541512", "limit": 101}, "between 1 and 100"),
    ],
)
def test_bad_args_explain_the_fix(args, msg):
    with pytest.raises(ToolError, match=msg):
        call(args)


@pytest.mark.parametrize("naics", ["541512", "541511", "541519"])
def test_offline_fixtures_return_trimmed_opportunities_with_ids(naics):
    out = call({"naics": naics})
    assert out["source"] == "SAM.gov"
    assert len(out["opportunities"]) == 25 and out["has_more"] is True
    for o in out["opportunities"]:
        assert o["id"] and o["id"] in o["url"]
        assert o["naics"] == naics
    assert "hint" not in out


def test_offline_miss_tells_model_what_to_do():
    with pytest.raises(ToolError, match="recorded args") as e:
        call({"naics": "999999"})
    assert "541512" in str(e.value)


def test_live_result_is_trimmed_and_cached(online, monkeypatch):
    search = fake_search({"totalRecords": 3, "opportunitiesData": [RAW]})
    monkeypatch.setattr(sam, "search", search)
    first = call({"naics": "541512", "keyword": "  help desk "})
    second = call({"naics": "541512", "keyword": "help desk"})
    assert (first.pop("cache_hit"), second.pop("cache_hit")) == (False, True)
    assert first == second
    assert len(search.calls) == 1  # second call served from cache: quota spent once
    assert search.calls[0] == ("SECRET-KEY", "541512", "help desk", 30, 25)
    assert first["opportunities"][0]["id"] == "abc123"
    assert first["total_records"] == 3 and first["has_more"] is True


def test_empty_results_include_a_hint(online, monkeypatch):
    monkeypatch.setattr(sam, "search", fake_search({"totalRecords": 0, "opportunitiesData": []}))
    out = call({"naics": "541512"})
    assert out["opportunities"] == [] and out["has_more"] is False
    assert "Try without a keyword" in out["hint"]


def test_missing_key_online_is_explained(online, monkeypatch):
    monkeypatch.setattr(app, "settings", dataclasses.replace(app.settings, sam_api_key=None))
    search = fake_search({})
    monkeypatch.setattr(sam, "search", search)
    with pytest.raises(ToolError, match="SAM_API_KEY is not set"):
        call({"naics": "541512"})
    assert search.calls == []


@pytest.mark.parametrize(
    "code, msg",
    [(429, "quota is used up"), (403, "rejected the API key"), (400, "HTTP 400")],
)
def test_http_errors_never_leak_the_key(online, monkeypatch, code, msg):
    monkeypatch.setattr(sam, "search", fake_search(exc=status_error(code)))
    with pytest.raises(ToolError, match=msg) as e:
        call({"naics": "541512"})
    assert "SECRET-KEY" not in str(e.value)
    assert_no_httpx_in_chain(e.value)


def test_unreachable_never_leaks_the_key(online, monkeypatch):
    req = httpx.Request("GET", f"{sam.SEARCH_URL}?api_key=SECRET-KEY")
    monkeypatch.setattr(sam, "search", fake_search(exc=httpx.ConnectError(f"fail {req.url}", request=req)))
    with pytest.raises(ToolError, match="unreachable") as e:
        call({"naics": "541512"})
    assert "SECRET-KEY" not in str(e.value)
    assert_no_httpx_in_chain(e.value)
