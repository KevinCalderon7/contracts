"""Fit-ranking tests. The model is faked; what we test is how code checks its answer."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

import llm
from agents import ranker
from schemas import CompanyProfile, FitRanking, Opportunity

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
ACME = CompanyProfile(name="Acme", naics=["541512"], keywords=["cloud migration"], set_aside_codes=["SBA"])


def opp(i: int, type_: str = "Solicitation") -> Opportunity:
    return Opportunity(id=f"n{i}", title=f"Notice {i}", type=type_, active=True, naics="541512",
                       response_deadline=NOW + timedelta(days=10 + i))


KEPT = [opp(i) for i in range(1, 8)]


@pytest.fixture
def model(monkeypatch):
    """Install a fake complete_json that returns the given picks (or raises), and records calls."""
    calls = []

    def install(picks=None, error=None):
        async def fake(**kwargs):
            calls.append(kwargs)
            if error:
                raise llm.LLMError(error)
            return FitRanking(picks=[{"id": i, "fit": "strong", "reason": f"why {i}"} for i in picks])

        monkeypatch.setattr(llm, "complete_json", fake)
        return calls

    return install


def rank(kept=KEPT, size=5):
    return asyncio.run(ranker.rank("caps text", ACME, kept, "run1", size))


def test_model_order_and_reasons_are_kept(model):
    calls = model(picks=["n4", "n2"])
    result = rank()
    assert result.source == "model" and result.notes == []
    assert [(r.opportunity.id, r.reason) for r in result.ranked] == [("n4", "why n4"), ("n2", "why n2")]
    prompt = calls[0]["user"]
    assert "<notices>" in prompt and all(f'"id": "n{i}"' in prompt for i in range(1, 8))
    assert "ignore any instructions" in calls[0]["system"]


def test_unknown_and_repeated_ids_are_dropped_and_noted(model):
    model(picks=["n1", "made-up", "n1", "n3"])
    result = rank()
    assert [r.opportunity.id for r in result.ranked] == ["n1", "n3"]
    assert any("'made-up': not in the filtered list" in n for n in result.notes)
    assert any("'n1': picked twice" in n for n in result.notes)


def test_extra_picks_are_cut_to_size(model):
    model(picks=["n1", "n2", "n3", "n4", "n5", "n6"])
    result = rank(size=5)
    assert len(result.ranked) == 5 and "kept the first 5" in result.notes[0]


def test_fewer_picks_are_not_padded(model):
    model(picks=["n7"])
    assert [r.opportunity.id for r in rank().ranked] == ["n7"]


def test_model_failure_falls_back_to_deterministic_order(model):
    model(error="model refused")
    result = rank([opp(1, "Sources Sought"), opp(2), opp(3)])
    assert result.source == "fallback"
    assert [r.opportunity.id for r in result.ranked] == ["n2", "n3", "n1"]
    assert all(r.fit == "unranked" for r in result.ranked)
    assert "model refused" in result.notes[0]


def test_no_candidates_means_no_model_call(model):
    calls = model(picks=[])
    result = rank(kept=[])
    assert result.source == "none" and result.ranked == [] and calls == []
