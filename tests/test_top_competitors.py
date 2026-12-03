"""get_top_competitors tests. Offline: uses the committed fixtures or a fake fetch."""

import asyncio
import json

import pytest
from mcp.server.mcpserver.exceptions import ToolError

import server.app as app
from cache import Cache
from server import usaspending

VA = "Department of Veterans Affairs"


def call(args: dict) -> dict:
    result = asyncio.run(app.mcp.call_tool("get_top_competitors", args))
    return json.loads(result.content[0].text)


@pytest.mark.parametrize("args", [{"naics": "541512"}, {"naics": "541512", "agency": VA}])
def test_offline_fixture_returns_ranked_competitors_with_ids(args):
    out = call(args)
    assert out["source"] == "USAspending.gov"
    comps = out["competitors"]
    assert len(comps) == 10
    assert [c["rank"] for c in comps] == list(range(1, 11))
    amounts = [c["amount"] for c in comps]
    assert amounts == sorted(amounts, reverse=True)
    for c in comps:
        assert c["id"] and c["name"]
        assert c["url"].endswith(f"/recipient/{c['id']}/latest")
        assert c["naics"] == "541512"
        assert c["agency"] == args.get("agency")
    assert len({c["id"] for c in comps}) == 10
    assert "hint" not in out


def test_offline_miss_tells_model_what_is_recorded():
    with pytest.raises(ToolError, match="recorded args") as e:
        call({"naics": "541511"})
    assert "541512" in str(e.value)


@pytest.mark.parametrize(
    "args, msg",
    [
        ({"naics": "54-15"}, "naics must be 2-6 digits"),
        ({"naics": "541512", "years": 11}, "years must be between 1 and 10"),
        ({"naics": "541512", "limit": 0}, "limit must be between 1 and 25"),
    ],
)
def test_bad_args_explain_the_fix(args, msg):
    with pytest.raises(ToolError, match=msg):
        call(args)


def test_empty_results_include_a_hint(tmp_path, monkeypatch):
    async def fake_top(*_args, **_kwargs):
        return {"results": [], "page_metadata": {"hasNext": False}}

    monkeypatch.setattr(app, "cache", Cache(tmp_path / "c.sqlite", tmp_path / "fx", offline=False))
    monkeypatch.setattr(usaspending, "top_recipients", fake_top)
    out = call({"naics": "541512", "agency": "VA"})
    assert out["competitors"] == []
    assert "exact top-tier name" in out["hint"]


def test_trim_recipient_falls_back_to_uei_then_name_for_id():
    with_uei = usaspending.trim_recipient({"recipient_id": None, "uei": "ABC123", "name": "X"}, 1, "541512", None)
    assert with_uei["id"] == "UEI:ABC123"
    assert with_uei["url"] is None
    name_only = usaspending.trim_recipient({"name": "MULTIPLE RECIPIENTS", "amount": 5.0}, 2, "5415", VA)
    assert name_only["id"] == "NAME:MULTIPLE RECIPIENTS"
    assert name_only["rank"] == 2
    assert (name_only["naics"], name_only["agency"]) == ("5415", VA)


def test_filters_are_shared_with_award_search():
    from datetime import date

    f = usaspending.build_filters("5415", VA, 2, today=date(2026, 12, 1))
    assert f["naics_codes"] == {"require": ["5415"]}
    assert f["time_period"] == [{"start_date": "2024-12-01", "end_date": "2026-12-01"}]
    assert f["agencies"][0]["name"] == VA
    assert "agencies" not in usaspending.build_filters("5415", None, 2)
