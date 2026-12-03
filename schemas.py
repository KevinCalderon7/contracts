"""Pydantic models exchanged between agents and pipeline steps.

Still to come: OpportunityAssessment (research worker output).
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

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
