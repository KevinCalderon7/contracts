"""Deterministic filters and shortlist. Runs in code BEFORE any LLM sees the opportunities.

Every rejected notice keeps the reasons it was dropped, so the brief can show what
was filtered out and why. Nothing here calls a model or the network, and `now` is
passed in, so the same inputs always give the same output.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from schemas import CompanyProfile, Opportunity

# Notice types a company can act on, best first. A solicitation can be bid now; a
# presolicitation says one is coming; a sources sought is market research (worth
# answering to shape the requirement, but not a bid). Everything else (Award Notice,
# Justification, Special Notice, ...) is dropped.
BIDDABLE_TYPE_PRIORITY = {
    "Solicitation": 0,
    "Combined Synopsis/Solicitation": 0,
    "Presolicitation": 1,
    "Sources Sought": 2,
}

# SAM uses these for "no set-aside": anyone can bid.
UNRESTRICTED_SET_ASIDE_CODES = {None, "", "NONE"}

MIN_DAYS_TO_RESPOND = 3
SHORTLIST_SIZE = 5


@dataclass
class Rejected:
    opportunity: Opportunity
    reasons: list[str]


@dataclass
class FilterResult:
    kept: list[Opportunity] = field(default_factory=list)
    rejected: list[Rejected] = field(default_factory=list)


def rejection_reasons(
    opp: Opportunity,
    profile: CompanyProfile,
    now: datetime,
    min_days_to_respond: int = MIN_DAYS_TO_RESPOND,
) -> list[str]:
    """All reasons this notice is not worth a bid decision. Empty list = keep."""
    reasons = []
    if opp.type not in BIDDABLE_TYPE_PRIORITY:
        reasons.append(f"notice type {opp.type!r} is not biddable")
    if not opp.active:
        reasons.append("notice is inactive")
    if opp.response_deadline is None:
        reasons.append("no response deadline")
    elif opp.response_deadline < now + timedelta(days=min_days_to_respond):
        reasons.append(
            f"deadline {opp.response_deadline.isoformat()} is passed or under "
            f"{min_days_to_respond} days away"
        )
    if opp.naics not in profile.naics:
        reasons.append(f"NAICS {opp.naics} is not one of the company's codes")
    if opp.set_aside_code not in UNRESTRICTED_SET_ASIDE_CODES and opp.set_aside_code not in profile.set_aside_codes:
        reasons.append(f"set-aside {opp.set_aside_code} ({opp.set_aside}) is one the company does not qualify for")
    return reasons


def apply_filters(
    opportunities: list[Opportunity],
    profile: CompanyProfile,
    now: datetime,
    min_days_to_respond: int = MIN_DAYS_TO_RESPOND,
) -> FilterResult:
    """Split notices into kept and rejected (with reasons). Duplicate ids are kept once."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware (SAM deadlines carry a UTC offset)")
    result = FilterResult()
    seen: set[str] = set()
    for opp in opportunities:
        if opp.id in seen:
            continue
        seen.add(opp.id)
        reasons = rejection_reasons(opp, profile, now, min_days_to_respond)
        if reasons:
            result.rejected.append(Rejected(opp, reasons))
        else:
            result.kept.append(opp)
    return result


def shortlist(kept: list[Opportunity], size: int = SHORTLIST_SIZE) -> list[Opportunity]:
    """Top `size` notices: solicitations before presolicitations before sources sought,
    then the soonest deadline (most urgent decision first), then id as a stable tie-break.
    """
    return sorted(
        kept,
        key=lambda o: (BIDDABLE_TYPE_PRIORITY[o.type], o.response_deadline, o.id),
    )[:size]
