"""Deterministic cases: no model, no network.

- Filters: each case names one real recorded notice and the exact rejection reasons we
  expect at a fixed `NOW`. An empty list means the notice must be kept.
- Scoring: hand-made factor ratings with the score and recommendation worked out by hand.
"""

import json

import server.app as app
from agents.filters import apply_filters
from agents.orchestrator import SEARCH_ARGS
from agents.scoring import score
from evals.checks import Check
from evals.fixed import ACME_PROFILE, NOW
from schemas import (
    CAPABILITIES_ID,
    FACTOR_WEIGHTS,
    CompanyProfile,
    Evidence,
    FactorRating,
    Opportunity,
    OpportunityAssessment,
)

# Same profile, but only one NAICS code, to exercise the NAICS rule on real notices.
ACME_541512_ONLY = ACME_PROFILE.model_copy(update={"naics": ["541512"]})

# (notice id, profile, substrings that must each match one reason; [] = keep)
FILTER_CASES: list[tuple[str, CompanyProfile, list[str]]] = [
    # Kept: biddable, active, deadline > 3 days out, NAICS matches, set-aside OK.
    ("a256a1717dc74c16997a65128246ea88", ACME_PROFILE, []),  # Solicitation, small-business set-aside
    ("8ff5fb6a83d743659ae963984eec7ce6", ACME_PROFILE, []),  # Sources Sought, no set-aside
    ("0b48a6495bdb4fe5b3cb53e0b962a913", ACME_PROFILE, []),  # Combined Synopsis/Solicitation
    # Rejected, one reason each.
    ("a940f678f3134c4ab0b5acacfcc54e5f", ACME_PROFILE, ["passed or under 3 days"]),
    ("3499e632489f4e38a7fb6ec34317761f", ACME_PROFILE, ["no response deadline"]),
    ("020e637fe6e94f7cbbfc781539fe0f53", ACME_PROFILE, ["set-aside WOSB"]),
    ("1729630b6ac047e5a9c5378d39fca16e", ACME_PROFILE, ["'Special Notice' is not biddable"]),
    ("0b48a6495bdb4fe5b3cb53e0b962a913", ACME_541512_ONLY, ["NAICS 541511 is not one of"]),
    # Rejected, several reasons: every one must be reported.
    ("5dba1705d26c4b6f810aa9a2ee151235", ACME_PROFILE, ["'Award Notice' is not biddable", "no response deadline", "set-aside ISBEE"]),
    ("66c079ab92e144d7a2cce8ff65880941", ACME_PROFILE, ["'Justification' is not biddable", "no response deadline"]),
]


async def load_fixture_notices(naics_codes: list[str]) -> dict[str, Opportunity]:
    """All recorded notices for these NAICS codes, by id, via the real MCP tool (offline)."""
    notices: dict[str, Opportunity] = {}
    for naics in naics_codes:
        result = await app.mcp.call_tool("search_opportunities", {"naics": naics, **SEARCH_ARGS})
        for o in json.loads(result.content[0].text)["opportunities"]:
            notices[o["id"]] = Opportunity.model_validate(o)
    return notices


async def run_filter_cases() -> list[Check]:
    notices = await load_fixture_notices(ACME_PROFILE.naics)
    checks = []
    for notice_id, profile, expected in FILTER_CASES:
        case = f"{notice_id[:12]} ({'; '.join(profile.naics)})"
        if notice_id not in notices:
            checks.append(Check("filters", case, "notice in fixtures", False, "id not found in recorded fixtures"))
            continue
        result = apply_filters([notices[notice_id]], profile, NOW)
        got = result.rejected[0].reasons if result.rejected else []
        ok = len(got) == len(expected) and all(any(e in r for r in got) for e in expected)
        want = "keep" if not expected else f"reject: {expected}"
        checks.append(Check("filters", case, want, ok, "" if ok else f"got reasons {got}"))
    return checks


# --- Scoring (agents/scoring.py) on hand-made assessments --------------------------------

FACTORS = list(FACTOR_WEIGHTS)  # capability_fit 30, past_performance 20, competition 15,
# set_aside_advantage 10, contract_value_fit 10, timeline_feasibility 10, agency_familiarity 5


def assessment(ratings: list[int | None]) -> OpportunityAssessment:
    """One rating per factor, in rubric order. Every rated factor cites the capabilities statement."""
    return OpportunityAssessment(
        opportunity_id="eval",
        summary="Hand-made eval case.",
        ratings=[
            FactorRating(
                factor=f,
                rating=r,
                evidence=[] if r is None else [Evidence(source_id=CAPABILITIES_ID, quote="eval")],
                rationale="eval",
            )
            for f, r in zip(FACTORS, ratings)
        ],
    )


# (case name, ratings in rubric order, expected score, recommendation, low_confidence)
# score = 100 * sum(weight * rating / 4) / weight of rated factors
SCORING_CASES = [
    ("all 4s", [4, 4, 4, 4, 4, 4, 4], 100.0, "BID", False),
    ("all 3s", [3, 3, 3, 3, 3, 3, 3], 75.0, "BID", False),
    # 30 + 15 + 7.5 + 5 + 5 + 7.5 + 0 = 70: exactly the BID line
    ("exactly 70", [4, 3, 2, 2, 2, 3, 0], 70.0, "BID", False),
    ("all 2s (exactly 50)", [2, 2, 2, 2, 2, 2, 2], 50.0, "REVIEW", False),
    # strong fit, weak everything else: 30 + 20 + 50 * 1/4 = 62.5
    ("great fit, weak rest", [4, 4, 1, 1, 1, 1, 1], 62.5, "REVIEW", False),
    ("all 1s", [1, 1, 1, 1, 1, 1, 1], 25.0, "NO-BID", False),
    # only 50 of 100 weight rated (the minimum): (30 + 10) / 50 = 80, but 5 nulls -> low confidence
    ("half the weight rated", [4, 2, None, None, None, None, None], 80.0, "BID", True),
    # only 30 of 100 weight rated: no score at all
    ("too little evidence", [4, None, None, None, None, None, None], None, "INSUFFICIENT_EVIDENCE", True),
]


def run_scoring_cases() -> list[Check]:
    checks = []
    for name, ratings, want_score, want_rec, want_low in SCORING_CASES:
        got = score(assessment(ratings))
        ok = (got.score, got.recommendation, got.low_confidence) == (want_score, want_rec, want_low)
        want = f"{want_score} {want_rec}{' low-confidence' if want_low else ''}"
        detail = f"got {got.score} {got.recommendation} low_confidence={got.low_confidence}"
        checks.append(Check("scoring", name, want, ok, "" if ok else detail))
    return checks
