"""Scoring is pure code: hand-built assessments in, exact numbers out."""

import re

import pytest

from agents.scoring import score
from config import settings
from schemas import FACTOR_WEIGHTS, Evidence, FactorRating, OpportunityAssessment
from server import skills


def assessment(ratings: dict[str, int | None], opp_id: str = "n1") -> OpportunityAssessment:
    """All factors rated `default` unless given in `ratings`; non-null ratings cite one source."""
    return OpportunityAssessment(
        opportunity_id=opp_id,
        summary="Help desk support.",
        ratings=[
            FactorRating(
                factor=f,
                rating=ratings[f],
                evidence=[] if ratings[f] is None else [Evidence(source_id=opp_id, quote="q")],
                rationale="r",
            )
            for f in FACTOR_WEIGHTS
        ],
    )


def all_rated(value: int | None, **overrides: int | None) -> OpportunityAssessment:
    return assessment({**{f: value for f in FACTOR_WEIGHTS}, **overrides})


def test_factor_weights_match_skill_md_table():
    body = skills.read_skill(settings.skills_dir, "bid-no-bid").body
    table = {k: int(w) for k, w in re.findall(r"^\| `(\w+)` \| (\d+) \|", body, re.MULTILINE)}
    assert table == FACTOR_WEIGHTS
    assert sum(FACTOR_WEIGHTS.values()) == 100


@pytest.mark.parametrize("rating, expected", [(4, 100.0), (3, 75.0), (2, 50.0), (0, 0.0)])
def test_uniform_ratings(rating, expected):
    s = score(all_rated(rating))
    assert s.score == expected
    assert s.rated_weight == 100
    assert s.null_factors == []
    assert not s.low_confidence


def test_weighted_sum_by_hand():
    # capability_fit 4 (30), past_performance 2 (20), others 0 -> 30 + 10 = 40
    s = score(all_rated(0, capability_fit=4, past_performance=2))
    assert s.score == 40.0
    assert s.recommendation == "NO-BID"


def test_null_factors_are_rescaled_out():
    # Only capability_fit (30) + past_performance (20) rated, both 4 -> 50/50 = 100
    s = score(all_rated(None, capability_fit=4, past_performance=4))
    assert s.rated_weight == 50
    assert s.score == 100.0
    assert s.recommendation == "BID"
    assert s.null_factors == [
        "competition", "set_aside_advantage", "contract_value_fit", "timeline_feasibility", "agency_familiarity"
    ]
    assert s.low_confidence


@pytest.mark.parametrize(
    "overrides, expected",
    [
        # all 3 = 75 -> BID; dropping capability_fit to 2 -> 75 - 7.5 = 67.5 -> REVIEW
        ({}, "BID"),
        ({"capability_fit": 2}, "REVIEW"),
        # all 2 = 50 exactly -> REVIEW (50 is inclusive)
        ({f: 2 for f in FACTOR_WEIGHTS}, "REVIEW"),
        # all 2 but agency_familiarity 1 -> 50 - 1.25 = 48.75 -> NO-BID
        ({**{f: 2 for f in FACTOR_WEIGHTS}, "agency_familiarity": 1}, "NO-BID"),
    ],
)
def test_recommendation_thresholds(overrides, expected):
    assert score(all_rated(3, **overrides)).recommendation == expected


def test_seventy_is_bid():
    # 30 + 20 + 7.5 (competition 2) + 5 (set-aside 2) + 5 (value 2) + 2.5 (timeline 1) + 0 = 70
    s = score(all_rated(0, capability_fit=4, past_performance=4, competition=2,
                        set_aside_advantage=2, contract_value_fit=2, timeline_feasibility=1))
    assert s.score == 70.0
    assert s.recommendation == "BID"


def test_under_half_rated_weight_is_insufficient_evidence():
    # capability_fit (30) + competition (15) = 45 < 50
    s = score(all_rated(None, capability_fit=4, competition=4))
    assert s.rated_weight == 45
    assert s.score is None
    assert s.recommendation == "INSUFFICIENT_EVIDENCE"


def test_nothing_rated_is_insufficient_evidence():
    s = score(all_rated(None))
    assert s.score is None and s.rated_weight == 0 and s.recommendation == "INSUFFICIENT_EVIDENCE"


@pytest.mark.parametrize("nulls, low", [(2, False), (3, True)])
def test_low_confidence_above_two_nulls(nulls, low):
    small = ["agency_familiarity", "timeline_feasibility", "contract_value_fit"][:nulls]
    s = score(all_rated(3, **{f: None for f in small}))
    assert len(s.null_factors) == nulls
    assert s.low_confidence is low
    assert s.score == 75.0  # uniform ratings stay uniform after rescaling


def test_same_input_same_output():
    a = all_rated(2, capability_fit=4, competition=None)
    assert score(a) == score(a)
    assert score(a).opportunity_id == "n1"


def test_single_rated_factor_cannot_bid():
    # Rescaling alone would turn one capability_fit=4 into 100; the rated-weight floor stops it.
    s = score(all_rated(None, capability_fit=4))
    assert s.rated_weight == 30
    assert s.score is None
    assert s.recommendation == "INSUFFICIENT_EVIDENCE"
