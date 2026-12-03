"""Orchestrator tests: the model step is faked; the MCP server runs for real (offline fixtures)."""

import asyncio
import json
import re
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

import llm
import runlog
from agents import orchestrator
from agents.mcp_client import ToolCallError, ToolClient
from schemas import CompanyProfile, FitRanking

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
ACME = CompanyProfile(
    name="Acme Digital Services, LLC",
    naics=["541512", "541511", "541519"],
    keywords=["cloud migration", "help desk"],
    set_aside_codes=["SBA", "SBP"],
)


@pytest.fixture
def fake_profile(monkeypatch, tmp_path):
    """Fake both model calls: the profile step returns `profile`; the ranking step picks the
    first 3 notices it is shown. Logs go to tmp_path."""
    monkeypatch.setattr(runlog, "LOGS_DIR", tmp_path)
    seen = {}

    def install(profile: CompanyProfile):
        async def fake_complete_json(**kwargs):
            seen[kwargs["agent"]] = kwargs
            if kwargs["schema"] is CompanyProfile:
                return profile
            ids = re.findall(r'"id": "([^"]+)"', kwargs["user"])
            return FitRanking(picks=[{"id": i, "fit": "strong", "reason": "test"} for i in ids[:3]])

        monkeypatch.setattr(llm, "complete_json", fake_complete_json)
        return seen

    return install


def run(capabilities="caps text") -> orchestrator.OrchestratorResult:
    async def go():
        async with ToolClient("run1") as tools:
            return await orchestrator.run(capabilities, tools, "run1", NOW)

    return asyncio.run(go())


def test_end_to_end_over_real_mcp_server(fake_profile, tmp_path):
    seen = fake_profile(ACME)
    result = run("Acme does cloud migration.")

    assert seen["orchestrator"]["schema"] is CompanyProfile
    assert seen["orchestrator"]["user"] == "<capabilities_statement>\nAcme does cloud migration.\n</capabilities_statement>"
    assert len(result.opportunities) == 75 and result.search_errors == {}
    assert len(result.filtered.kept) == 18
    assert result.ranking.source == "model" and len(result.shortlist) == 3
    assert {o.id for o in result.shortlist} <= {o.id for o in result.filtered.kept}

    tool_lines = [json.loads(line) for line in (tmp_path / "run1.jsonl").read_text().splitlines()]
    assert [line["args"]["naics"] for line in tool_lines] == ACME.naics
    assert all(line["kind"] == "tool" and line["agent"] == "orchestrator" for line in tool_lines)
    assert all(line["cache_hit"] is True for line in tool_lines)  # offline = served from fixtures


def test_failed_search_is_recorded_and_run_continues(fake_profile):
    fake_profile(ACME.model_copy(update={"naics": ["999999", "541512"]}))
    result = run()
    assert list(result.search_errors) == ["999999"]
    assert "recorded args" in result.search_errors["999999"]
    assert len(result.opportunities) == 25


def test_tool_errors_carry_the_tools_advice(tmp_path, monkeypatch):
    monkeypatch.setattr(runlog, "LOGS_DIR", tmp_path)

    async def go():
        async with ToolClient("run1") as tools:
            await tools.call("orchestrator", "search_opportunities", {"naics": "5415"})

    with pytest.raises(ToolCallError, match="call once per child code"):
        asyncio.run(go())
    [line] = [json.loads(x) for x in (tmp_path / "run1.jsonl").read_text().splitlines()]
    assert "call once per child code" in line["error"]


@pytest.mark.parametrize("bad", [{"naics": ["5415"]}, {"naics": []}, {"set_aside_codes": ["SMALL"]}])
def test_profile_rejects_bad_model_output(bad):
    with pytest.raises(ValidationError):
        CompanyProfile.model_validate({"name": "X", "naics": ["541512"], **bad})
