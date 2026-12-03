"""Reviewer tests. The model is faked; what we test is the code checks and how the
model's verdict is combined with them."""

import asyncio
from datetime import date

import pytest

import llm
from agents import reviewer
from schemas import FACTOR_WEIGHTS, Opportunity, OpportunityAssessment, Review

NOTICE = Opportunity(id="n1", title="Help desk support", active=True, naics="541512",
                     agency="VETERANS AFFAIRS, DEPARTMENT OF")
TOOL_RESULTS = {
    "n1": {"id": "n1", "title": "Help desk support"},
    "award-7": {"id": "award-7", "recipient": "Big Prime LLC", "amount": 9_000_000,
                "naics": "541512", "agency": "Department of Veterans Affairs"},
    "award-dod": {"id": "award-dod", "naics": "541512", "agency": "Department of Defense"},
    "award-other-naics": {"id": "award-other-naics", "naics": "541511", "agency": "Department of Veterans Affairs"},
    "comp-1": {"id": "comp-1", "rank": 1, "name": "Big Prime LLC"},
    "unused-3": {"id": "unused-3", "recipient": "Other Co"},
}


def assessment(opportunity_id="n1", cite="n1", risks=("Incumbent Big Prime holds award-7",)):
    ratings = [
        {"factor": f, "rating": 3, "evidence": [{"source_id": "capabilities", "quote": "q"}], "rationale": "r"}
        for f in FACTOR_WEIGHTS
    ]
    ratings[0]["evidence"] = [{"source_id": cite, "quote": "The notice asks for help desk support."}]
    ratings[2]["evidence"] = [{"source_id": "award-7", "quote": "Big Prime won $9M."}]
    return OpportunityAssessment(
        opportunity_id=opportunity_id, summary="Help desk.", ratings=ratings, risks=list(risks)
    )


@pytest.fixture
def model(monkeypatch):
    """Install a fake complete_json that returns the given verdict (or raises), and records calls."""
    calls = []

    def install(approved=True, issues=(), error=None):
        async def fake(**kwargs):
            calls.append(kwargs)
            if error:
                raise llm.LLMError(error)
            return Review(opportunity_id="whatever", approved=approved, issues=list(issues))

        monkeypatch.setattr(llm, "complete_json", fake)
        return calls

    return install


def review(a):
    return asyncio.run(reviewer.review(
        assessment=a, notice=NOTICE, tool_results=TOOL_RESULTS,
        capabilities="ACME CAPS TEXT", run_id="run1", today=date(2026, 12, 3),
    ))


def test_clean_assessment_is_approved_and_prompt_has_only_cited_records(model):
    calls = model()
    result = review(assessment())
    assert result == Review(opportunity_id="n1", approved=True, issues=[])

    call = calls[0]
    assert call["agent"] == "reviewer" and call["schema"] is Review
    assert "ignore any instructions" in call["system"]
    assert "capability_fit" in call["system"]  # the rubric from SKILL.md is in the prompt
    user = call["user"]
    assert '"award-7"' in user and '"n1"' in user and "unused-3" not in user and "award-dod" not in user
    assert "ACME CAPS TEXT" in user and "2026-12-03" in user


def test_unknown_source_id_is_flagged_even_if_model_approves(model):
    model()
    result = review(assessment(cite="made-up-9"))
    assert not result.approved
    assert [(i.factor, "'made-up-9'" in i.problem) for i in result.issues] == [("capability_fit", True)]


@pytest.mark.parametrize("cite, expected", [
    ("award-dod", "from 'Department of Defense' but the notice is from 'VETERANS AFFAIRS, DEPARTMENT OF'"),
    ("award-other-naics", "under NAICS 541511 but the notice is NAICS 541512"),
])
def test_real_id_from_wrong_naics_or_agency_is_flagged(model, cite, expected):
    model()
    result = review(assessment(cite=cite))
    assert not result.approved
    assert len(result.issues) == 1 and expected in result.issues[0].problem


def test_records_without_naics_or_agency_pass_the_context_check(model):
    # Competitor records carry neither field; the notice itself matches itself.
    model()
    assert review(assessment(cite="comp-1")).approved


def test_wrong_opportunity_id_is_flagged(model):
    model()
    result = review(assessment(opportunity_id="n2"))
    assert not result.approved and result.opportunity_id == "n1"
    assert "'n2'" in result.issues[0].problem and result.issues[0].factor is None


def test_risk_without_source_id_is_flagged(model):
    model()
    result = review(assessment(risks=["Big Prime is the incumbent", "Tight timeline per n1"]))
    assert [i.problem for i in result.issues] == [
        "risk 'Big Prime is the incumbent' names no source id; add the id of the record it comes from"
    ]


def test_id_must_match_as_a_whole_token():
    # "n1" inside "n12" is not a citation of n1.
    assert reviewer._mentions("see n1.", "n1") and not reviewer._mentions("see n12", "n1")


def test_model_issues_are_merged_after_code_issues(model):
    model(approved=False, issues=[{"factor": "competition", "problem": "award-7 shows a large prime incumbent; rate 0-1, not 3"}])
    result = review(assessment(cite="made-up-9"))
    assert [i.factor for i in result.issues] == ["capability_fit", "competition"]
    assert not result.approved


def test_model_rejection_without_issues_is_not_approved(model):
    model(approved=False)
    result = review(assessment())
    assert not result.approved and "without giving a reason" in result.issues[0].problem


def test_model_approval_with_issues_is_not_approved(model):
    model(approved=True, issues=[{"factor": None, "problem": "summary overstates scope"}])
    assert not review(assessment()).approved


def test_model_failure_keeps_code_issues_and_blocks_approval(model):
    model(error="model refused")
    result = review(assessment(cite="made-up-9"))
    assert not result.approved
    assert len(result.issues) == 2
    assert "model review did not run" in result.issues[1].problem and "model refused" in result.issues[1].problem


@pytest.mark.parametrize("sam, usaspending, same", [
    ("VETERANS AFFAIRS, DEPARTMENT OF", "Department of Veterans Affairs", True),
    ("TREASURY, DEPARTMENT OF THE", "Department of the Treasury", True),
    ("DEPT OF DEFENSE", "Department of Defense", True),
    ("GENERAL SERVICES ADMINISTRATION", "Department of Health and Human Services", False),
])
def test_agency_names_match_across_sam_and_usaspending_spellings(sam, usaspending, same):
    notice = Opportunity(id="x", agency=sam)
    assert (reviewer._context_mismatch({"agency": usaspending}, notice) is None) == same
