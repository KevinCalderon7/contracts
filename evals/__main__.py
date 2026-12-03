"""Entry point: `uv run python -m evals`.

Runs the fixed cases offline (recorded fixtures only), prints a scorecard, writes
evals/results/<run_id>.json, and exits 1 if any suite that ran is below its threshold.
"""

import os

os.environ["OFFLINE"] = "1"  # before any project import: config reads it at import time

import asyncio  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

import runlog  # noqa: E402
from evals import model_cases, pipeline_cases  # noqa: E402
from evals.checks import Check  # noqa: E402
from evals.deterministic import run_filter_cases, run_scoring_cases  # noqa: E402

RESULTS_DIR = Path(__file__).resolve().parent / "results"

# Pass rate each suite needs. Code and safety must be perfect. Ranking labels are
# judgment calls on a nondeterministic model, so one miss in five checks is allowed.
# The full-run rates are starting points: calibrate them after the first real runs.
THRESHOLDS = {
    "filters": 1.0,
    "scoring": 1.0,
    "profile": 1.0,
    "injection": 1.0,
    "ranking": 0.8,
    "citations": 0.95,  # share of evidence items citing a record the worker actually saw
    "review": 0.6,  # share of shortlisted notices the reviewer approved (3 of 5)
}
MODEL_SUITES = ("profile", "injection", "ranking", "citations", "review")


def summarize(checks: list[Check], skipped: dict[str, str]) -> dict[str, dict]:
    """Per-suite passed/total/rate/threshold/status. Skipped suites are reported, not failed."""
    suites: dict[str, dict] = {}
    for suite, threshold in THRESHOLDS.items():
        if suite in skipped:
            suites[suite] = {"status": "skipped", "reason": skipped[suite], "threshold": threshold}
            continue
        ran = [c for c in checks if c.suite == suite]
        passed = sum(c.passed for c in ran)
        rate = passed / len(ran) if ran else 0.0
        suites[suite] = {
            "passed": passed,
            "total": len(ran),
            "rate": round(rate, 3),
            "threshold": threshold,
            "status": "pass" if ran and rate >= threshold else "FAIL",
        }
    return suites


def print_scorecard(checks: list[Check], suites: dict[str, dict]) -> None:
    print(f"{'suite':<10} {'passed':>7} {'rate':>6} {'need':>6}  status")
    for name, s in suites.items():
        if s["status"] == "skipped":
            print(f"{name:<10} {'-':>7} {'-':>6} {'-':>6}  skipped: {s['reason']}")
        else:
            score = f"{s['passed']}/{s['total']}"
            print(f"{name:<10} {score:>7} {s['rate']:>6.0%} {s['threshold']:>6.0%}  {s['status']}")
    failed = [c for c in checks if not c.passed]
    if failed:
        print("\nFailed checks:")
        for c in failed:
            print(f"  [{c.suite}] {c.case}: {c.name} -- {c.detail}")


async def run_all(run_id: str) -> tuple[list[Check], dict[str, str]]:
    checks = await run_filter_cases() + run_scoring_cases()
    skipped: dict[str, str] = {}
    reason = model_cases.skip_reason()
    if reason:
        for suite in MODEL_SUITES:
            skipped[suite] = f"{reason} (model cases need a model)"
    else:
        RESULTS_DIR.mkdir(exist_ok=True)
        groups = await asyncio.gather(
            model_cases.run_model_cases(run_id),
            pipeline_cases.run_pipeline_case(RESULTS_DIR / f"{run_id}-brief.md"),
        )
        checks += groups[0] + groups[1]
    return checks, skipped


def main() -> int:
    run_id = runlog.new_run_id()
    checks, skipped = asyncio.run(run_all(run_id))
    suites = summarize(checks, skipped)
    print_scorecard(checks, suites)

    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"{run_id}.json"
    out.write_text(json.dumps({"run_id": run_id, "suites": suites, "checks": [c.to_dict() for c in checks]}, indent=2))
    print(f"\nResults: {out}")
    if not skipped:
        print(f"Model calls logged to: logs/{run_id}.jsonl (the full pipeline run logs under")
        print(f"its own run id, shown at the top of {RESULTS_DIR / (run_id + '-brief.md')})")
    return 1 if any(s["status"] == "FAIL" for s in suites.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
