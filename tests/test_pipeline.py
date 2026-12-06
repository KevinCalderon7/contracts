"""Research workers + full pipeline, offline. The MCP server runs for real on fixtures;
every model call is answered by FakeModel below, so no model is ever called."""

import asyncio
import json
import re
from datetime import datetime, timezone

import pytest
from anthropic.types import Message, TextBlock, ToolUseBlock, Usage

import llm
import runlog
from agents import worker as worker_mod
from agents.__main__ import as_of_datetime, fixtures_recorded_date
from agents.agencies import usaspending_agency
from agents.mcp_client import ToolClient
from agents.pipeline import run_pipeline
from agents.worker import ResearchWorker, research_all, timeline_anchor
from schemas import FACTOR_WEIGHTS, CompanyProfile, FitRanking, Opportunity, Review

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
ACME = CompanyProfile(name="Acme", naics=["541512", "541511", "541519"], keywords=["cloud"], set_aside_codes=["SBA", "SBP"])
VA_NOTICE = Opportunity(
    id="va-notice", title="VA cloud support", agency="VETERANS AFFAIRS, DEPARTMENT OF", type="Solicitation",
    naics="541512", active=True, response_deadline=datetime(2026, 12, 20, tzinfo=timezone.utc),
)


def message(stop_reason: str, *blocks) -> Message:
    return Message(
        id="m", type="message", role="assistant", model="fake", content=list(blocks),
        stop_reason=stop_reason, stop_sequence=None, usage=Usage(input_tokens=10, output_tokens=5),
    )


def assessment_json(notice_id: str, award_id: str | None, rating: int = 3) -> str:
    def evidence(factor):
        source = award_id if factor == "competition" and award_id else "capabilities"
        return [{"source_id": source, "quote": "q"}]

    return json.dumps({
        "opportunity_id": notice_id,
        "summary": "s",
        "ratings": [{"factor": f, "rating": rating, "evidence": evidence(f), "rationale": "r"} for f in FACTOR_WEIGHTS],
        "risks": [f"tight timeline per {notice_id}"],
        "open_questions": [],
    })


class FakeModel:
    """Worker turn 1: call load_skill. Later turns: answer with an assessment for the notice
    in the first message, citing the first award in its market data. Profile, ranking and
    reviewer calls (complete_json) are answered by schema."""

    def __init__(self, reject_first_review=False, first_answer=None, always_call_tools=False):
        self.reject_first_review = reject_first_review
        self.first_answer = first_answer
        self.always_call_tools = always_call_tools
        self.reviews: dict[str, int] = {}
        self.worker_prompts: list[str] = []

    async def complete(self, **kw):
        first = kw["messages"][0]["content"]
        notice_id = json.loads(first.split("<notice>")[1].split("</notice>")[0])["id"]
        if len(kw["messages"]) == 1 or self.always_call_tools:
            self.worker_prompts.append(first)
            call = ToolUseBlock(type="tool_use", id=f"t{len(kw['messages'])}", name="load_skill", input={"name": "bid-no-bid"})
            return message("tool_use", call)
        if self.first_answer is not None and len(kw["messages"]) == 3:
            return message("end_turn", TextBlock(type="text", text=self.first_answer))
        award = re.search(r'"id": "(CONT_AWD_[^"]+)"', first)
        return message("end_turn", TextBlock(type="text", text=assessment_json(notice_id, award and award.group(1))))

    async def complete_json(self, **kw):
        schema = kw["schema"]
        if schema is CompanyProfile:
            return ACME
        if schema is FitRanking:
            ids = re.findall(r'"id": "([^"]+)"', kw["user"])[:2]
            return FitRanking(picks=[{"id": i, "fit": "strong", "reason": "test"} for i in ids])
        if schema is Review:
            opp = re.search(r'"opportunity_id": "([^"]+)"', kw["user"])
            opp_id = opp.group(1) if opp else "?"
            self.reviews[opp_id] = self.reviews.get(opp_id, 0) + 1
            if self.reject_first_review and self.reviews[opp_id] == 1:
                return Review(opportunity_id=opp_id, approved=False, issues=[{"factor": "competition", "problem": "be specific"}])
            return Review(opportunity_id=opp_id, approved=True, issues=[])
        raise AssertionError(f"unexpected schema {schema}")


@pytest.fixture
def fake_model(monkeypatch, tmp_path):
    monkeypatch.setattr(runlog, "LOGS_DIR", tmp_path)

    def install(**options) -> FakeModel:
        model = FakeModel(**options)
        monkeypatch.setattr(llm, "complete", model.complete)
        monkeypatch.setattr(llm, "complete_json", model.complete_json)
        return model

    return install


def research(notice: Opportunity):
    async def go():
        async with ToolClient("run1") as tools:
            workers = await research_all([notice], "caps", tools, "run1", NOW)
            return workers[0].result

    return asyncio.run(go())


# --- research worker ------------------------------------------------------------------


def test_worker_uses_code_chosen_market_data_and_cites_seen_ids(fake_model):
    model = fake_model()
    result = research(VA_NOTICE)
    assert result.error is None and result.assessment.opportunity_id == "va-notice"
    prompt = model.worker_prompts[0]
    assert "agency='Department of Veterans Affairs'" in prompt and "NO DATA" not in prompt
    assert result.assessment.cited_ids() <= set(result.tool_results) | {"capabilities"}
    assert any(i.startswith("CONT_AWD_") for i in result.tool_results)


def test_worker_says_no_data_instead_of_substituting_other_arguments(fake_model):
    model = fake_model()
    fdic = VA_NOTICE.model_copy(update={"id": "fdic", "agency": "FEDERAL DEPOSIT INSURANCE CORPORATION"})
    result = research(fdic)
    assert "get_award_history(naics='541512', agency='Federal Deposit Insurance Corporation'): NO DATA" in model.worker_prompts[0]
    assert not any(i.startswith("CONT_AWD_") for i in result.tool_results)


def test_worker_retries_invalid_json_once(fake_model):
    fake_model(first_answer='{"opportunity_id": "va-notice"}')
    assert research(VA_NOTICE).assessment is not None


def test_worker_that_never_stops_calling_tools_fails_alone(fake_model):
    fake_model(always_call_tools=True)
    result = research(VA_NOTICE)
    assert result.assessment is None and "tool budget" in result.error


@pytest.mark.parametrize(
    "days, kind, expected",
    [
        (None, "Solicitation", "null"),
        (3, "Sources Sought", "0 "),  # under 5 days beats the sources-sought floor
        (4, "Solicitation", "0 "),
        (7, "Sources Sought", "3 or 4"),
        (9, "Solicitation", "1 "),
        (10, "Solicitation", "2 "),
        (30, "Combined Synopsis/Solicitation", "4 "),
    ],
)
def test_timeline_anchor_follows_the_rubric(days, kind, expected):
    assert timeline_anchor(days, kind).startswith(expected)


def test_worker_prompt_carries_the_computed_timeline_anchor(fake_model):
    model = fake_model()
    research(VA_NOTICE)  # deadline 2026-12-20, 18 days after NOW
    assert "timeline_feasibility anchor (computed in code from the rubric): 2 (18 days left" in model.worker_prompts[0]


def test_agency_names_are_mapped_in_code():
    assert usaspending_agency("DEPT OF DEFENSE") == "Department of Defense"
    assert usaspending_agency("interior, department of the") == "Department of the Interior"
    assert usaspending_agency("SOME NEW BOARD") is None and usaspending_agency(None) is None


# --- full pipeline ----------------------------------------------------------------------


def test_pipeline_end_to_end_writes_brief(fake_model, tmp_path):
    fake_model()
    result = asyncio.run(run_pipeline("caps", NOW, out_path=tmp_path / "brief.md"))
    assert len(result.items) == 2
    for item in result.items:
        assert item.error is None and item.review.approved
        assert item.scored.recommendation == "BID" and item.scored.score == 75.0
    brief = result.brief_path.read_text()
    assert all(item.opportunity.id in brief for item in result.items)

    log = [json.loads(x) for x in (tmp_path / f"{result.run_id}.jsonl").read_text().splitlines()]
    worker_tools = [x for x in log if x["agent"].startswith("worker:")]
    assert {x["tool"] for x in worker_tools} == {"get_award_history", "get_top_competitors", "load_skill"}


def test_rejected_review_gets_exactly_one_revision(fake_model, tmp_path):
    model = fake_model(reject_first_review=True)
    result = asyncio.run(run_pipeline("caps", NOW, out_path=tmp_path / "brief.md"))
    assert all(n == 2 for n in model.reviews.values())  # first review + one re-review
    assert all(item.review.approved for item in result.items)


def test_offline_default_date_is_the_fixture_record_date():
    assert fixtures_recorded_date().isoformat() == "2026-11-30"
    assert as_of_datetime(None) == datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
