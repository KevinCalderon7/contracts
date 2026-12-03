"""Entry point: `uv run python -m agents --input samples/acme_capabilities.md [--as-of 2026-12-01] [--out PATH]`."""

import argparse
import asyncio
import json
import sys
from datetime import date, datetime, time, timezone
from pathlib import Path

import runlog
from agents.pipeline import run_pipeline
from config import settings


def fixtures_recorded_date() -> date | None:
    """The day the SAM.gov fixtures were recorded (latest file), or None if there are none."""
    stamps = [
        json.loads(p.read_text())["recorded_at"]
        for p in (settings.fixtures_dir / "search_opportunities").glob("*.json")
    ]
    return datetime.fromtimestamp(max(stamps), timezone.utc).date() if stamps else None


def as_of_datetime(day: date | None) -> datetime:
    """Noon UTC on `day`. Default: offline runs use the fixtures' record date, so the demo
    shows the same notices every day; online runs use the real clock."""
    if day is None and settings.offline:
        day = fixtures_recorded_date()
    if day is None:
        return datetime.now(timezone.utc)
    return datetime.combine(day, time(12, 0), tzinfo=timezone.utc)


async def run(capabilities: str, now: datetime, out_path: Path | None = None) -> int:
    result = await run_pipeline(capabilities, now, out_path)
    orch = result.orchestrator
    print(
        f"{orch.profile.name}: {len(orch.opportunities)} notices found, {len(orch.filtered.kept)} pass the "
        f"filters as of {now.date()}, {len(result.items)} researched (ranking: {orch.ranking.source})."
    )
    for item in result.items:
        s = item.scored
        verdict = f"{s.recommendation} {s.score if s.score is not None else '-'}" if s else f"ERROR {item.error}"
        print(f"  {verdict:<28} {item.opportunity.title}")
    print(f"Brief: {result.brief_path}")
    print(f"Log:   {runlog.LOGS_DIR / (result.run_id + '.jsonl')}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Produce a bid/no-bid brief.")
    parser.add_argument("--input", required=True, type=Path, help="Capabilities statement (markdown)")
    parser.add_argument(
        "--as-of", type=date.fromisoformat,
        help="Judge deadlines as of this day (YYYY-MM-DD). Offline default: the fixtures' record date.",
    )
    parser.add_argument("--out", type=Path, help="Where to write the brief (default out/brief.md)")
    args = parser.parse_args()

    if not args.input.exists():
        print(f"error: input file not found: {args.input}", file=sys.stderr)
        return 2
    return asyncio.run(run(args.input.read_text(encoding="utf-8"), as_of_datetime(args.as_of), args.out))


if __name__ == "__main__":
    raise SystemExit(main())
