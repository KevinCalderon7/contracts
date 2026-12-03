"""Final step: write the bid/no-bid brief as plain Markdown. No model call.

Everything here is formatting of data the pipeline already produced: notice records,
research worker assessments, reviewer verdicts and code-computed scores. Every claim
in the brief carries the id of the record it came from in [brackets], so a human can
check it against the tool result (or the capabilities statement, id "capabilities").

Text that came from tool results or a model is untrusted. It is only ever placed in
the brief as data: table cells have pipes and newlines escaped so a stray `|` or
heading in a notice title cannot break the layout.
"""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import runlog
from agents.filters import Rejected
from agents.scoring import Scored
from config import ROOT, settings
from schemas import (
    CAPABILITIES_ID,
    FACTOR_WEIGHTS,
    CompanyProfile,
    Evidence,
    Opportunity,
    OpportunityAssessment,
    Review,
)


@dataclass
class BriefItem:
    """One shortlisted notice and whatever the pipeline produced for it.

    `error` is set when a step failed for this notice (e.g. the research worker's JSON
    never validated); the notice still appears in the brief so nothing silently vanishes.
    """

    opportunity: Opportunity
    fit_reason: str
    assessment: OpportunityAssessment | None = None
    review: Review | None = None
    scored: Scored | None = None
    error: str | None = None


def rank_key(item: BriefItem) -> tuple:
    """Scored notices by score (high first); then INSUFFICIENT_EVIDENCE; then failed/unscored.
    Notice id breaks ties so the order is stable."""
    s = item.scored
    if s is not None and s.score is not None:
        return (0, -s.score, item.opportunity.id)
    if s is not None:
        return (1, 0.0, item.opportunity.id)
    return (2, 0.0, item.opportunity.id)


def cell(text: str | None) -> str:
    """Make untrusted text safe inside one Markdown table cell."""
    if not text:
        return "—"
    return " ".join(text.split()).replace("|", "\\|")


def line(text: str | None) -> str:
    """Collapse untrusted text to one line (for bullets and headings)."""
    return " ".join((text or "").split()) or "—"


def cite(*ids: str) -> str:
    return " ".join(f"[{i}]" for i in ids)


def fmt_evidence(evidence: list[Evidence]) -> str:
    if not evidence:
        return "—"
    return "<br>".join(f"{cell(e.quote)} {cite(e.source_id)}" for e in evidence)


def fmt_score(s: Scored | None) -> str:
    return "—" if s is None or s.score is None else f"{s.score:.1f}"


def fmt_confidence(s: Scored | None) -> str:
    if s is None:
        return "—"
    if s.low_confidence:
        return f"low ({len(s.null_factors)} factors unrated)"
    return "normal"


def fmt_deadline(opp: Opportunity, now: datetime) -> str:
    if opp.response_deadline is None:
        return "—"
    days = (opp.response_deadline - now).days
    return f"{opp.response_deadline:%Y-%m-%d} ({days} days)"


def display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


def render_item(rank: int, item: BriefItem, now: datetime) -> list[str]:
    o, s, a, r = item.opportunity, item.scored, item.assessment, item.review
    rec = s.recommendation if s else "NOT SCORED"
    out = [
        f"## {rank}. {line(o.title)} {cite(o.id)}",
        "",
        f"**Recommendation: {rec}** · Score: {fmt_score(s)} / 100 · Confidence: {fmt_confidence(s)}",
        "",
        f"- Agency: {line(o.agency)}{' / ' + line(o.office) if o.office else ''} {cite(o.id)}",
        f"- Type: {line(o.type)} · Solicitation: {line(o.solicitation_number)} {cite(o.id)}",
        f"- Response deadline: {fmt_deadline(o, now)} {cite(o.id)}",
        f"- NAICS {line(o.naics)} · Set-aside: {line(o.set_aside) if o.set_aside else 'none (full and open)'} {cite(o.id)}",
        f"- Why it was shortlisted: {line(item.fit_reason)} {cite(CAPABILITIES_ID, o.id)}",
        f"- SAM.gov: {o.url or '—'}",
        "",
    ]
    if item.error:
        out += [f"> **Not fully assessed:** {line(item.error)}", ""]
    if s is not None:
        if s.score is None:
            out += [
                f"Rated factors carry only {s.rated_weight}/100 of the weight, so no score is given. "
                "A human needs to gather the missing evidence first.",
                "",
            ]
        elif s.null_factors:
            out += [
                f"Score is rescaled over the rated factors ({s.rated_weight}/100 of the weight). "
                f"Unrated: {', '.join(s.null_factors)}.",
                "",
            ]
    if a is not None:
        out += [f"**What they are buying:** {line(a.summary)} {cite(o.id)}", ""]
        out += [
            "| Factor | Weight | Rating | Evidence | Rationale |",
            "|---|---|---|---|---|",
        ]
        by_factor = {fr.factor: fr for fr in a.ratings}
        for factor, weight in FACTOR_WEIGHTS.items():
            fr = by_factor[factor]
            rating = "null" if fr.rating is None else f"{fr.rating}/4"
            out.append(f"| {factor} | {weight} | {rating} | {fmt_evidence(fr.evidence)} | {cell(fr.rationale)} |")
        out.append("")
        out += ["**Risks**", ""] + ([f"- {line(x)}" for x in a.risks] or ["- none listed"]) + [""]
        out += ["**Open questions for the capture manager**", ""]
        out += ([f"- {line(x)}" for x in a.open_questions] or ["- none listed"]) + [""]
    if r is not None:
        status = "approved" if r.approved else "NOT approved: check these before relying on this notice's ratings"
        out += [f"**Reviewer:** {status}", ""]
        for issue in r.issues:
            out.append(f"- {issue.factor or 'summary/risks'}: {line(issue.problem)}")
        if r.issues:
            out.append("")
    return out


def render_brief(
    *,
    profile: CompanyProfile,
    now: datetime,
    run_id: str,
    items: list[BriefItem],
    rejected: list[Rejected],
    ranking_notes: list[str],
    search_errors: dict[str, str],
) -> str:
    ranked = sorted(items, key=rank_key)
    log_path = display_path(runlog.LOGS_DIR / f"{run_id}.jsonl")
    out = [
        f"# Bid/no-bid brief: {line(profile.name)}",
        "",
        f"As of {now:%Y-%m-%d %H:%M %Z} · Run `{run_id}` · Log `{log_path}`",
        "",
        "> **A human makes the decision.** This brief ranks notices and recommends, but it does not decide. "
        "Ratings come from a model reading tool results; scores and recommendations are computed in code "
        "from those ratings. Every claim cites the record it came from in [brackets] "
        f"(a notice, award or competitor id, or `{CAPABILITIES_ID}` for the capabilities statement). "
        "Check the cited records before committing bid resources.",
        "",
        f"Company NAICS: {', '.join(profile.naics)} · Set-asides held: "
        f"{', '.join(profile.set_aside_codes) or 'none'} {cite(CAPABILITIES_ID)}",
        "",
        "## Ranking",
        "",
    ]
    if ranked:
        out += ["| # | Notice | Recommendation | Score | Confidence | Deadline |", "|---|---|---|---|---|---|"]
        for i, it in enumerate(ranked, 1):
            o, s = it.opportunity, it.scored
            out.append(
                f"| {i} | {cell(o.title)} {cite(o.id)} | {s.recommendation if s else 'NOT SCORED'} "
                f"| {fmt_score(s)} | {fmt_confidence(s)} | {fmt_deadline(o, now)} |"
            )
    else:
        out.append("No notices passed the filters, so nothing was assessed. See the appendix for why.")
    out.append("")

    if search_errors or ranking_notes:
        out += ["## Run notes", ""]
        out += [f"- Search failed for NAICS {n}: {line(e)}" for n, e in sorted(search_errors.items())]
        out += [f"- {line(n)}" for n in ranking_notes]
        out.append("")

    for i, it in enumerate(ranked, 1):
        out += render_item(i, it, now)

    out += [
        "## Appendix: filtered out before ranking",
        "",
        "These notices were dropped by deterministic checks in code (deadline, NAICS, set-aside, "
        "notice type), not by a model.",
        "",
    ]
    if rejected:
        out += ["| Notice | Title | Reasons |", "|---|---|---|"]
        for rj in sorted(rejected, key=lambda x: x.opportunity.id):
            o = rj.opportunity
            out.append(f"| {cite(o.id)} | {cell(o.title)} | {cell('; '.join(rj.reasons))} |")
    else:
        out.append("None.")
    out += [
        "",
        "## How the score works",
        "",
        "Each factor is rated 0-4 against the bid-no-bid rubric (skills/bid-no-bid/SKILL.md). "
        "Score = sum(weight × rating / 4) over rated factors, rescaled to 0-100 by the weight that was rated. "
        "70+ BID, 50-69 REVIEW, under 50 NO-BID. Under 50/100 rated weight gives INSUFFICIENT_EVIDENCE; "
        "more than two unrated factors marks the result low confidence.",
        "",
    ]
    return "\n".join(out)


def write_brief(
    *,
    profile: CompanyProfile,
    now: datetime,
    run_id: str,
    items: list[BriefItem],
    rejected: list[Rejected],
    ranking_notes: list[str],
    search_errors: dict[str, str],
    out_path: Path | None = None,
) -> Path:
    """Render the brief and write it (default out/brief.md). Returns the path written."""
    path = out_path or settings.out_dir / "brief.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        render_brief(
            profile=profile,
            now=now,
            run_id=run_id,
            items=items,
            rejected=rejected,
            ranking_notes=ranking_notes,
            search_errors=search_errors,
        ),
        encoding="utf-8",
    )
    return path
