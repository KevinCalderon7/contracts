"""Bid/no-bid score, computed in code from a research worker's factor ratings.

The model only rates factors 0-4 (with evidence). The number and the recommendation
come from here, so the same ratings always give the same result. The rule mirrors
skills/bid-no-bid/SKILL.md:

    score = sum(weight * rating / 4) over rated factors, rescaled to 0-100 by the
            weight of the factors that were rated (null ratings are left out)
    >= 70 BID, 50-69 REVIEW, < 50 NO-BID

Two guards against scoring on thin evidence:
- If the rated factors carry less than half the total weight, there is no score and
  the recommendation is INSUFFICIENT_EVIDENCE.
- More than two null ratings marks the result low_confidence.
"""

from dataclasses import dataclass
from typing import Literal

from schemas import FACTOR_WEIGHTS, OpportunityAssessment

BID_AT = 70
REVIEW_AT = 50
MIN_RATED_WEIGHT = 50  # out of 100
MAX_NULLS_FOR_CONFIDENCE = 2

Recommendation = Literal["BID", "REVIEW", "NO-BID", "INSUFFICIENT_EVIDENCE"]


@dataclass(frozen=True)
class Scored:
    opportunity_id: str
    score: float | None  # 0-100, one decimal; None when evidence is insufficient
    recommendation: Recommendation
    rated_weight: int  # weight of the factors that got a rating, out of 100
    null_factors: list[str]  # factors rated null, in rubric order
    low_confidence: bool


def recommend(score: float) -> Recommendation:
    if score >= BID_AT:
        return "BID"
    if score >= REVIEW_AT:
        return "REVIEW"
    return "NO-BID"


def score(assessment: OpportunityAssessment) -> Scored:
    ratings = {r.factor: r.rating for r in assessment.ratings}
    null_factors = [f for f in FACTOR_WEIGHTS if ratings[f] is None]
    rated = {f: ratings[f] for f in FACTOR_WEIGHTS if ratings[f] is not None}
    rated_weight = sum(FACTOR_WEIGHTS[f] for f in rated)

    if rated_weight < MIN_RATED_WEIGHT:
        value, rec = None, "INSUFFICIENT_EVIDENCE"
    else:
        points = sum(FACTOR_WEIGHTS[f] * r / 4 for f, r in rated.items())
        value = round(100 * points / rated_weight, 1)
        rec = recommend(value)

    return Scored(
        opportunity_id=assessment.opportunity_id,
        score=value,
        recommendation=rec,
        rated_weight=rated_weight,
        null_factors=null_factors,
        low_confidence=len(null_factors) > MAX_NULLS_FOR_CONFIDENCE,
    )
