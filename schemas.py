"""Pydantic models exchanged between agents and pipeline steps.

This file is the shared contract between pipeline steps. Change it only together with
every step that uses it.
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

Naics = Annotated[str, StringConstraints(pattern=r"^\d{6}$")]

# SAM.gov set-aside codes a company can qualify for.
SetAsideCode = Literal[
    "SBA", "SBP",  # small business, total / partial
    "8A", "8AN",  # 8(a) competitive / sole source
    "HZC", "HZS",  # HUBZone
    "SDVOSBC", "SDVOSBS",  # service-disabled veteran-owned
    "WOSB", "WOSBSS", "EDWOSB", "EDWOSBSS",  # women-owned
    "VSA", "VSS",  # VA veteran-owned
    "ISBEE", "IEE",  # Indian economic enterprise
]


class CompanyProfile(BaseModel):
    """What the deterministic filters need to know about the company.

    The orchestrator fills this in from the capabilities statement (one model call).
    """

    name: str
    naics: list[Naics] = Field(min_length=1, description="6-digit NAICS codes the company works under")
    keywords: list[str] = Field(
        default_factory=list,
        description="Short capability phrases used to judge fit, e.g. 'cloud migration', 'help desk'",
    )
    set_aside_codes: list[SetAsideCode] = Field(
        default_factory=list,
        description=(
            "SAM.gov set-aside codes the company qualifies for, e.g. 'SBA' (total small business), "
            "'SBP' (partial small business), '8A', 'WOSB', 'SDVOSBC', 'HZC'. "
            "Unrestricted (full and open) notices are always eligible."
        ),
    )


class Opportunity(BaseModel):
    """One notice as returned by the search_opportunities tool (server/sam.py trim_opportunity)."""

    id: str
    title: str | None = None
    solicitation_number: str | None = None
    agency: str | None = None
    office: str | None = None
    type: str | None = None
    posted_date: str | None = None
    response_deadline: datetime | None = None
    naics: str | None = None
    psc: str | None = None
    set_aside: str | None = None
    set_aside_code: str | None = None
    active: bool = False
    place_of_performance: str | None = None
    url: str | None = None


class FitPick(BaseModel):
    """One notice the ranking model thinks fits the company, with its reason."""

    id: str = Field(description="The notice id, copied exactly from the list you were given")
    fit: Literal["strong", "moderate"]
    reason: str = Field(description="One sentence: which company capability matches which part of the notice")


class FitRanking(BaseModel):
    """Model output for the ranking step: best fit first. Notices that fit poorly are left out."""

    picks: list[FitPick]


# --- Research worker output (step 5) -> reviewer (7), scoring (6), brief (8) -------------

# Factor keys and weights, mirroring skills/bid-no-bid/SKILL.md (weights sum to 100).
FACTOR_WEIGHTS: dict[str, int] = {
    "capability_fit": 30,
    "past_performance": 20,
    "competition": 15,
    "set_aside_advantage": 10,
    "contract_value_fit": 10,
    "timeline_feasibility": 10,
    "agency_familiarity": 5,
}
FactorKey = Literal[
    "capability_fit",
    "past_performance",
    "competition",
    "set_aside_advantage",
    "contract_value_fit",
    "timeline_feasibility",
    "agency_familiarity",
]

CAPABILITIES_ID = "capabilities"  # source_id for evidence taken from the capabilities statement


class Evidence(BaseModel):
    source_id: str = Field(
        description='The `id` of a tool-result record (notice, award or competitor), or "capabilities"'
    )
    quote: str = Field(description="One sentence quoting or paraphrasing what that record says")


class FactorRating(BaseModel):
    factor: FactorKey
    rating: int | None = Field(ge=0, le=4, description="0-4 per the rubric anchors, or null if no evidence")
    evidence: list[Evidence] = Field(description="At least one item when rating is not null")
    rationale: str = Field(description="One sentence: why this rating, or what evidence is missing")

    @model_validator(mode="after")
    def rated_factors_cite_evidence(self) -> "FactorRating":
        if self.rating is not None and not self.evidence:
            raise ValueError(f"{self.factor}: a rating needs at least one evidence item (or use null)")
        return self


class OpportunityAssessment(BaseModel):
    """One research worker's assessment of one notice. Ratings only: the score is computed in code."""

    opportunity_id: str
    summary: str = Field(description="2-3 sentences on what the agency is buying")
    ratings: list[FactorRating] = Field(description="Exactly one entry per rubric factor")
    risks: list[str] = Field(default_factory=list, description="Short risk statements, each naming its source id")
    open_questions: list[str] = Field(default_factory=list, description="What a human should check before deciding")

    @model_validator(mode="after")
    def one_rating_per_factor(self) -> "OpportunityAssessment":
        got = [r.factor for r in self.ratings]
        if sorted(got) != sorted(FACTOR_WEIGHTS):
            missing = sorted(set(FACTOR_WEIGHTS) - set(got))
            extra = sorted({f for f in got if got.count(f) > 1})
            raise ValueError(f"ratings must cover each factor exactly once; missing={missing} repeated={extra}")
        return self

    def cited_ids(self) -> set[str]:
        return {e.source_id for r in self.ratings for e in r.evidence}


# --- Reviewer output (step 7) ----------------------------------------------------------


class ReviewIssue(BaseModel):
    factor: FactorKey | None = Field(description="The factor the problem is in, or null for summary/risks")
    problem: str = Field(description="What is wrong and how to fix it, in one sentence")


class Review(BaseModel):
    opportunity_id: str
    approved: bool
    issues: list[ReviewIssue] = Field(default_factory=list)
