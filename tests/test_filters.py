"""Deterministic filter + shortlist tests. `now` is fixed so results never drift with the calendar."""

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

import server.app as app
from agents.filters import apply_filters, rejection_reasons, shortlist
from schemas import CompanyProfile, Opportunity

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
ACME = CompanyProfile(name="Acme", naics=["541512", "541511", "541519"], set_aside_codes=["SBA", "SBP"])


def opp(**overrides) -> Opportunity:
    base = {
        "id": "n1",
        "type": "Solicitation",
        "active": True,
        "response_deadline": NOW + timedelta(days=10),
        "naics": "541512",
        "set_aside_code": None,
    }
    return Opportunity(**{**base, **overrides})


def test_good_notice_has_no_reasons():
    assert rejection_reasons(opp(), ACME, NOW) == []


@pytest.mark.parametrize(
    "overrides, reason",
    [
        ({"type": "Award Notice"}, "not biddable"),
        ({"type": "Justification"}, "not biddable"),
        ({"active": False}, "inactive"),
        ({"response_deadline": None}, "no response deadline"),
        ({"response_deadline": NOW - timedelta(days=1)}, "passed or under 3 days"),
        ({"response_deadline": NOW + timedelta(days=2)}, "passed or under 3 days"),
        ({"naics": "236220"}, "NAICS 236220 is not one of"),
        ({"set_aside_code": "8A", "set_aside": "8(a) Set-Aside"}, "set-aside 8A"),
        ({"set_aside_code": "WOSB"}, "set-aside WOSB"),
    ],
)
def test_each_rule_gives_a_readable_reason(overrides, reason):
    reasons = rejection_reasons(opp(**overrides), ACME, NOW)
    assert len(reasons) == 1 and reason in reasons[0]


@pytest.mark.parametrize("code", [None, "NONE", "SBA", "SBP"])
def test_unrestricted_and_qualifying_set_asides_pass(code):
    assert rejection_reasons(opp(set_aside_code=code), ACME, NOW) == []


def test_all_failing_reasons_are_kept():
    reasons = rejection_reasons(opp(type="Award Notice", naics="236220", response_deadline=None), ACME, NOW)
    assert len(reasons) == 3


def test_deadline_offsets_are_compared_correctly():
    # 4 days later in UTC-07:00 is still > 3 days away.
    mountain = timezone(timedelta(hours=-7))
    assert rejection_reasons(opp(response_deadline=(NOW + timedelta(days=4)).astimezone(mountain)), ACME, NOW) == []


def test_duplicates_are_kept_once_and_naive_now_is_refused():
    result = apply_filters([opp(), opp()], ACME, NOW)
    assert [o.id for o in result.kept] == ["n1"]
    with pytest.raises(ValueError, match="timezone-aware"):
        apply_filters([opp()], ACME, NOW.replace(tzinfo=None))


def test_shortlist_orders_by_type_then_deadline_then_id():
    kept = [
        opp(id="sources", type="Sources Sought", response_deadline=NOW + timedelta(days=4)),
        opp(id="sol-late", response_deadline=NOW + timedelta(days=20)),
        opp(id="pre", type="Presolicitation", response_deadline=NOW + timedelta(days=5)),
        opp(id="sol-b", response_deadline=NOW + timedelta(days=6)),
        opp(id="sol-a", response_deadline=NOW + timedelta(days=6)),
        opp(id="combined", type="Combined Synopsis/Solicitation", response_deadline=NOW + timedelta(days=8)),
    ]
    assert [o.id for o in shortlist(kept)] == ["sol-a", "sol-b", "combined", "sol-late", "pre"]


def test_recorded_fixtures_end_to_end():
    opps = []
    for naics in ACME.naics:
        result = asyncio.run(app.mcp.call_tool("search_opportunities", {"naics": naics}))
        opps += [Opportunity.model_validate(o) for o in json.loads(result.content[0].text)["opportunities"]]

    result = apply_filters(opps, ACME, NOW)
    assert len(opps) == 75
    assert len(result.kept) == 18 and len(result.rejected) == 57
    top = shortlist(result.kept)
    assert len(top) == 5
    assert all(o.type in ("Solicitation", "Combined Synopsis/Solicitation") for o in top)
    assert all(r.reasons for r in result.rejected)
