"""Entry point: `uv run python -m agents --input samples/acme_capabilities.md [--as-of 2026-12-01]`."""

import argparse
import asyncio
import sys
from datetime import date, datetime, time, timezone
from pathlib import Path

import runlog
from agents import orchestrator
from agents.mcp_client import ToolClient


def as_of_datetime(day: date | None) -> datetime:
    """Noon UTC on the given day (or now). Offline demos pass the day the fixtures were recorded."""
    if day is None:
        return datetime.now(timezone.utc)
    return datetime.combine(day, time(12, 0), tzinfo=timezone.utc)


async def run(capabilities: str, now: datetime) -> int:
    run_id = runlog.new_run_id()
    async with ToolClient(run_id) as tools:
        result = await orchestrator.run(capabilities, tools, run_id, now)

    p = result.profile
    print(f"Company: {p.name} | NAICS {', '.join(p.naics)} | set-asides {', '.join(p.set_aside_codes) or 'none'}")
    for naics, err in result.search_errors.items():
        print(f"  search failed for {naics}: {err}")
    print(
        f"Found {len(result.opportunities)} notices; {len(result.filtered.kept)} pass the filters "
        f"as of {now.date()}; {len(result.filtered.rejected)} rejected."
    )
    print(f"Shortlist (ranked by {result.ranking.source}):")
    for r in result.ranking.ranked:
        o = r.opportunity
        print(f"  [{o.id}] {r.fit} fit | {o.type} | due {o.response_deadline:%Y-%m-%d} | {o.title}")
        print(f"      why: {r.reason}")
    for note in result.ranking.notes:
        print(f"  note: {note}")
    print(f"Log: {runlog.LOGS_DIR / (run_id + '.jsonl')}")
    print("(Research workers, scoring, reviewer and brief are not implemented yet.)", file=sys.stderr)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Produce a bid/no-bid brief.")
    parser.add_argument("--input", required=True, type=Path, help="Capabilities statement (markdown)")
    parser.add_argument("--as-of", type=date.fromisoformat, help="Evaluate deadlines as of this day (YYYY-MM-DD)")
    args = parser.parse_args()

    if not args.input.exists():
        print(f"error: input file not found: {args.input}", file=sys.stderr)
        return 2
    return asyncio.run(run(args.input.read_text(encoding="utf-8"), as_of_datetime(args.as_of)))


if __name__ == "__main__":
    raise SystemExit(main())
