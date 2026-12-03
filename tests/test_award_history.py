"""get_award_history tests. Offline: uses the committed fixture or a fake fetch."""

import asyncio
import json

import pytest
from mcp.server.mcpserver.exceptions import ToolError

import server.app as app
from cache import Cache
from server import usaspending

VA = "Department of Veterans Affairs"


def call(args: dict) -> dict:
    result = asyncio.run(app.mcp.call_tool("get_award_history", args))
    return json.loads(result.content[0].text)


def test_offline_fixture_returns_trimmed_awards_with_ids():
    out = call({"naics": "541512", "agency": VA})
    assert out["source"] == "USAspending.gov"
    assert len(out["awards"]) == 10
    for a in out["awards"]:
        assert a["id"].startswith("CONT_AWD_")
        assert a["url"].endswith(a["id"])
        assert a["agency"] == VA
        assert len(a["description"]) <= usaspending.DESCRIPTION_MAX_CHARS + 3
    assert "hint" not in out


def test_offline_miss_tells_model_what_is_recorded():
    with pytest.raises(ToolError, match="recorded args") as e:
        call({"naics": "541512", "agency": "Department of State"})  # never recorded
    assert VA in str(e.value)


@pytest.mark.parametrize(
    "args, msg",
    [
        ({"naics": "54-15"}, "naics must be 2-6 digits"),
        ({"naics": "5"}, "naics must be 2-6 digits"),
        ({"naics": "541512", "years": 0}, "years must be between 1 and 10"),
        ({"naics": "541512", "limit": 100}, "limit must be between 1 and 25"),
    ],
)
def test_bad_args_explain_the_fix(args, msg):
    with pytest.raises(ToolError, match=msg):
        call(args)


def test_empty_results_include_a_hint(tmp_path, monkeypatch):
    async def fake_search(*_args, **_kwargs):
        return {"results": [], "page_metadata": {"hasNext": False}}

    monkeypatch.setattr(app, "cache", Cache(tmp_path / "c.sqlite", tmp_path / "fx", offline=False))
    monkeypatch.setattr(usaspending, "search_awards", fake_search)
    out = call({"naics": "541512", "agency": "VA"})
    assert out["awards"] == []
    assert "exact top-tier name" in out["hint"]


def test_trim_award_truncates_description_and_handles_missing_naics():
    raw = {"generated_internal_id": "CONT_AWD_X", "Description": "x" * 500, "NAICS": None}
    trimmed = usaspending.trim_award(raw)
    assert trimmed["id"] == "CONT_AWD_X"
    assert trimmed["description"].endswith("...")
    assert len(trimmed["description"]) == usaspending.DESCRIPTION_MAX_CHARS + 3
    assert trimmed["naics"] is None
