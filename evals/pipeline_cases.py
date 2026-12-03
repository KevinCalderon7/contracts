"""Full-run cases: one end-to-end pipeline run on the Acme sample (offline fixtures, real
model), measured two ways:

- citations: one check per evidence item in the final assessments. It fails when the
  reviewer's code checks flagged that citation (an id the worker never saw, or an award
  for another NAICS/agency) and the one revision round did not fix it.
- review: one check per shortlisted notice. It passes when the reviewer approved the
  final assessment (after at most one revision round).

Worker tool-result ids are not returned by the pipeline, so citation validity is read
from the reviewer's code-check issues, which all start "cites '<id>'".
"""

import re
from pathlib import Path

from agents.brief import BriefItem
from agents.pipeline import run_pipeline
from evals.checks import Check
from evals.fixed import ACME_CAPABILITIES, NOW

CITATION_ISSUE = re.compile(r"^cites '([^']+)'")


def pipeline_checks(items: list[BriefItem]) -> list[Check]:
    checks = []
    for item in items:
        case = item.opportunity.id[:12]
        if item.assessment is None or item.review is None:
            checks.append(Check("review", case, "assessment approved", False, item.error or "no assessment"))
            continue
        flagged = {
            (issue.factor, m.group(1))
            for issue in item.review.issues
            if (m := CITATION_ISSUE.match(issue.problem))
        }
        for rating in item.assessment.ratings:
            for e in rating.evidence:
                ok = (rating.factor, e.source_id) not in flagged
                checks.append(Check("citations", case, f"{rating.factor} cites {e.source_id}", ok,
                                    "" if ok else "reviewer code check flagged this citation"))
        problems = "; ".join(i.problem for i in item.review.issues)
        checks.append(Check("review", case, "assessment approved", item.review.approved, problems))
    return checks


async def run_pipeline_case(brief_path: Path) -> list[Check]:
    result = await run_pipeline(ACME_CAPABILITIES, NOW, out_path=brief_path)
    return pipeline_checks(result.items)
