"""Contract checks for the models exchanged between pipeline steps."""

import copy

import pytest
from pydantic import ValidationError

from schemas import FACTOR_WEIGHTS, OpportunityAssessment, FactorKey

GOOD = {
    "opportunity_id": "n1",
    "summary": "The agency is buying help desk support.",
    "ratings": [
        {"factor": f, "rating": 3, "evidence": [{"source_id": "capabilities", "quote": "q"}], "rationale": "r"}
        for f in FACTOR_WEIGHTS
    ],
}


def test_weights_sum_to_100_and_match_factor_keys():
    assert sum(FACTOR_WEIGHTS.values()) == 100
    assert set(FACTOR_WEIGHTS) == set(FactorKey.__args__)


def test_valid_assessment_and_cited_ids():
    a = OpportunityAssessment.model_validate(GOOD)
    assert a.cited_ids() == {"capabilities"}


def test_null_rating_needs_no_evidence():
    data = copy.deepcopy(GOOD)
    data["ratings"][0].update(rating=None, evidence=[])
    OpportunityAssessment.model_validate(data)


@pytest.mark.parametrize(
    "mutate, msg",
    [
        (lambda d: d["ratings"][0].update(evidence=[]), "needs at least one evidence"),
        (lambda d: d["ratings"].pop(), "missing=\\['agency_familiarity'\\]"),
        (lambda d: d["ratings"].append(copy.deepcopy(d["ratings"][0])), "repeated=\\['capability_fit'\\]"),
        (lambda d: d["ratings"][0].update(rating=5), "less than or equal to 4"),
    ],
)
def test_invalid_assessments_are_rejected(mutate, msg):
    data = copy.deepcopy(GOOD)
    mutate(data)
    with pytest.raises(ValidationError, match=msg):
        OpportunityAssessment.model_validate(data)
