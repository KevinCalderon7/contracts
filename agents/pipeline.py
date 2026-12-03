"""The whole run, in order:

  orchestrator  capabilities -> profile -> search -> filters -> fit ranking -> top 5
  workers       one per notice, in parallel, isolated context -> OpportunityAssessment
  reviewer      code citation checks + one model check; if not approved, the worker
                revises ONCE and the reviewer looks again (remaining issues go in the brief)
  scoring       weighted score from the ratings, in code
  brief         out/brief.md; a human makes the decision
"""

import asyncio
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import runlog
from agents import orchestrator, reviewer
from agents.brief import BriefItem, write_brief
from agents.mcp_client import ToolClient
from agents.scoring import score
from agents.worker import ResearchWorker, research_all


@dataclass
class PipelineResult:
    run_id: str
    orchestrator: orchestrator.OrchestratorResult
    items: list[BriefItem]
    brief_path: Path


async def review_and_score(worker: ResearchWorker, fit_reason: str, capabilities: str, now: datetime) -> BriefItem:
    result = worker.result
    item = BriefItem(opportunity=result.notice, fit_reason=fit_reason, error=result.error)
    if result.assessment is None:
        item.error = item.error or "research worker returned no assessment"
        return item

    async def check():
        return await reviewer.review(
            assessment=result.assessment,
            notice=result.notice,
            tool_results=result.tool_results,
            capabilities=capabilities,
            run_id=worker.run_id,
            today=now.date(),
        )

    review = await check()
    if not review.approved:  # at most one revision round
        try:
            await worker.revise(review)
        except Exception as e:  # noqa: BLE001 - keep the first assessment and say why
            item.error = f"revision failed, showing the first assessment: {type(e).__name__}: {e}"
        else:
            review = await check()

    item.assessment = result.assessment
    item.review = review
    item.scored = score(result.assessment)
    return item


async def run_pipeline(capabilities: str, now: datetime, out_path: Path | None = None) -> PipelineResult:
    run_id = runlog.new_run_id()
    async with ToolClient(run_id) as tools:  # workers need the tools again if they revise
        orch = await orchestrator.run(capabilities, tools, run_id, now)
        workers = await research_all(orch.shortlist, capabilities, tools, run_id, now)
        reasons = {r.opportunity.id: r.reason for r in orch.ranking.ranked}
        items = await asyncio.gather(
            *(review_and_score(w, reasons[w.notice.id], capabilities, now) for w in workers)
        )

    path = write_brief(
        profile=orch.profile,
        now=now,
        run_id=run_id,
        items=list(items),
        rejected=orch.filtered.rejected,
        ranking_notes=orch.ranking.notes,
        search_errors=orch.search_errors,
        out_path=out_path,
    )
    return PipelineResult(run_id, orch, list(items), path)
