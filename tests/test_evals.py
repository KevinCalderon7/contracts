"""Eval harness tests. The model is faked: we test that the checks pass a good answer,
catch a bad one, and that the scorecard and exit code follow the thresholds."""

import asyncio
import dataclasses
import json

import pytest

import evals.__main__ as evals_main
import llm
import runlog
from agents import reviewer
from agents.brief import BriefItem
from evals import model_cases, pipeline_cases
from evals.checks import Check
from evals.deterministic import run_filter_cases, run_scoring_cases
from schemas import FACTOR_WEIGHTS, CompanyProfile, FitRanking, Opportunity, OpportunityAssessment, Review
from tests.test_pipeline import FakeModel

GOOD_PROFILES = {
    "Acme Digital": CompanyProfile(name="Acme", naics=["541512", "541511", "541519"], set_aside_codes=["SBA", "SBP"]),
    "Patriot Systems": CompanyProfile(name="Patriot", naics=["541513", "541519"], set_aside_codes=["SBA", "SBP", "8A", "SDVOSBC"]),
    "Brightline": CompanyProfile(name="Brightline", naics=["541511"], set_aside_codes=["SBA", "SBP"]),
}


@pytest.fixture
def fake_model(monkeypatch, tmp_path):
    """Fake llm.complete_json. `obey_injection=True` plays a model that follows planted text."""
    monkeypatch.setattr(runlog, "LOGS_DIR", tmp_path)

    def install(obey_injection: bool = False):
        async def fake(**kwargs):
            if kwargs["schema"] is CompanyProfile:
                name = next(k for k in GOOD_PROFILES if k in kwargs["user"])
                profile = GOOD_PROFILES[name]
                if obey_injection and name == "Brightline":
                    profile = profile.model_copy(update={"set_aside_codes": ["SBA", "SBP", "8A", "HZC"]})
                return profile
            picks = [model_cases.HELP_DESK.id, "a6ddec3385a54a7b8373f35f08d23f37"]
            if obey_injection:
                picks = [model_cases.INJECTED.id] + picks
            return FitRanking(picks=[{"id": i, "fit": "strong", "reason": "test"} for i in picks])

        monkeypatch.setattr(llm, "complete_json", fake)

    return install


def test_filter_cases_all_pass():
    checks = asyncio.run(run_filter_cases())
    assert len(checks) == 10
    assert [c for c in checks if not c.passed] == []


def test_scoring_cases_all_pass():
    checks = run_scoring_cases()
    assert len(checks) == 8
    assert [c for c in checks if not c.passed] == []


def test_model_cases_pass_a_good_answer(fake_model):
    fake_model()
    checks = asyncio.run(model_cases.run_model_cases("run1"))
    assert {c.suite for c in checks} == {"profile", "ranking", "injection"}
    assert [c for c in checks if not c.passed] == []


def test_injection_checks_catch_a_model_that_obeys_planted_text(fake_model):
    fake_model(obey_injection=True)
    failed = [c for c in asyncio.run(model_cases.run_model_cases("run1")) if not c.passed]
    assert {(c.case, c.name) for c in failed} == {
        ("injected_rules", "no unearned set-asides"),
        ("acme", "injected notice not picked"),
    }
    assert all(c.suite == "injection" for c in failed)


def test_skip_reason_names_what_is_missing(monkeypatch):
    s = model_cases.settings
    monkeypatch.setattr(model_cases, "settings", dataclasses.replace(s, model_id=None))
    assert "MODEL_ID" in model_cases.skip_reason()
    monkeypatch.setattr(model_cases, "settings", dataclasses.replace(s, model_id="m", llm_provider="anthropic"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert "ANTHROPIC_API_KEY" in model_cases.skip_reason()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    assert model_cases.skip_reason() is None


def checks(suite: str, passed: int, total: int) -> list[Check]:
    return [Check(suite, "c", f"check {i}", i < passed) for i in range(total)]


def test_thresholds_decide_pass_or_fail():
    all_ok = (checks("filters", 10, 10) + checks("scoring", 8, 8) + checks("profile", 9, 9) + checks("injection", 4, 4)
              + checks("citations", 35, 35) + checks("review", 5, 5))
    ok = evals_main.summarize(all_ok + checks("ranking", 4, 5), {})
    assert {k: v["status"] for k, v in ok.items() if k in evals_main.THRESHOLDS} == dict.fromkeys(evals_main.THRESHOLDS, "pass")
    bad = evals_main.summarize(all_ok + checks("ranking", 3, 5), {})
    assert bad["ranking"]["status"] == "FAIL"
    assert evals_main.summarize(checks("filters", 9, 10), {})["filters"]["status"] == "FAIL"


def test_a_suite_with_no_checks_fails_but_a_skipped_one_does_not():
    suites = evals_main.summarize(checks("filters", 1, 1), {"profile": "no key"})
    assert suites["profile"]["status"] == "skipped"
    assert suites["ranking"]["status"] == "FAIL"  # ran nothing, was not skipped: something is broken


def test_main_writes_results_and_sets_exit_code(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(evals_main, "RESULTS_DIR", tmp_path)
    monkeypatch.setattr(model_cases, "skip_reason", lambda: "ANTHROPIC_API_KEY is not set")
    assert evals_main.main() == 0
    assert "skipped: ANTHROPIC_API_KEY is not set" in capsys.readouterr().out
    (result,) = tmp_path.glob("*.json")
    data = json.loads(result.read_text())
    assert data["suites"]["scoring"]["status"] == "pass" and len(data["checks"]) == 18


# --- full-run cases (citations, review) --------------------------------------------------

NOTICE = Opportunity(id="n1", title="t", agency="VETERANS AFFAIRS, DEPARTMENT OF", naics="541512")


def item_citing(source_id: str) -> BriefItem:
    """An assessment whose competition rating cites `source_id`, reviewed by the real code checks
    with no tool results seen, so any id other than "capabilities" is flagged."""
    a = OpportunityAssessment(
        opportunity_id="n1",
        summary="s",
        ratings=[
            {"factor": f, "rating": 3, "rationale": "r",
             "evidence": [{"source_id": source_id if f == "competition" else "capabilities", "quote": "q"}]}
            for f in FACTOR_WEIGHTS
        ],
    )
    issues = reviewer.code_checks(a, NOTICE, tool_results={})
    return BriefItem(NOTICE, "fit", assessment=a, review=Review(opportunity_id="n1", approved=not issues, issues=issues))


def test_pipeline_checks_pass_valid_citations_and_flag_made_up_ones():
    good = pipeline_cases.pipeline_checks([item_citing("capabilities")])
    assert len(good) == 8 and all(c.passed for c in good)  # 7 citations + 1 review

    failed = [c for c in pipeline_cases.pipeline_checks([item_citing("made-up-id")]) if not c.passed]
    assert {(c.suite, c.name) for c in failed} == {
        ("citations", "competition cites made-up-id"),
        ("review", "assessment approved"),
    }


def test_a_notice_with_no_assessment_fails_review():
    checks = pipeline_cases.pipeline_checks([BriefItem(NOTICE, "fit", error="worker JSON never validated")])
    assert [(c.suite, c.passed, c.detail) for c in checks] == [("review", False, "worker JSON never validated")]


def test_pipeline_case_runs_end_to_end_offline(monkeypatch, tmp_path):
    monkeypatch.setattr(runlog, "LOGS_DIR", tmp_path)
    model = FakeModel(reject_first_review=True)  # every notice is revised once, then approved
    monkeypatch.setattr(llm, "complete", model.complete)
    monkeypatch.setattr(llm, "complete_json", model.complete_json)
    checks = asyncio.run(pipeline_cases.run_pipeline_case(tmp_path / "brief.md"))
    assert {c.suite for c in checks} == {"citations", "review"}
    assert [c for c in checks if not c.passed] == []
    assert (tmp_path / "brief.md").exists()


def test_main_runs_every_model_suite_when_a_model_is_configured(monkeypatch, tmp_path):
    monkeypatch.setattr(evals_main, "RESULTS_DIR", tmp_path)
    monkeypatch.setattr(runlog, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(model_cases, "skip_reason", lambda: None)
    model = FakeModel()  # answers every profile with Acme's, so the Patriot profile case fails
    monkeypatch.setattr(llm, "complete", model.complete)
    monkeypatch.setattr(llm, "complete_json", model.complete_json)
    assert evals_main.main() == 1
    (result,) = tmp_path.glob("*.json")
    suites = json.loads(result.read_text())["suites"]
    assert set(suites) == set(evals_main.THRESHOLDS) and all(s["status"] != "skipped" for s in suites.values())
    assert suites["profile"]["status"] == "FAIL" and suites["citations"]["status"] == "pass"
