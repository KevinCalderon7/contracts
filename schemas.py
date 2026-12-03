"""Pydantic models exchanged between agents and pipeline steps.

Still to come: OpportunityAssessment (research worker output).
"""

from datetime import datetime

from pydantic import BaseModel, Field


class CompanyProfile(BaseModel):
    """What the deterministic filters need to know about the company.

    Later the orchestrator derives this from the capabilities statement.
    """

    name: str
    naics: list[str] = Field(min_length=1, description="6-digit NAICS codes the company works under")
    set_aside_codes: list[str] = Field(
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
