"""Record USAspending fixtures for every notice in the recorded SAM.gov fixtures.

    uv run python -m agents.record_market

USAspending has no key and no daily quota, so this is safe to rerun. It never calls
SAM.gov: it reads the SAM notices from fixtures/ and makes the same USAspending calls a
research worker would (same NAICS + agency mapping), so offline runs find every fixture.
"""

import asyncio
import json
import os
import sys

os.environ["OFFLINE"] = "0"  # before project imports: settings read it at import time

import runlog  # noqa: E402
from agents.agencies import usaspending_agency  # noqa: E402
from agents.mcp_client import ToolCallError, ToolClient  # noqa: E402
from agents.worker import MARKET_TOOLS  # noqa: E402
from config import settings  # noqa: E402


def recorded_pairs() -> list[dict]:
    """Distinct (naics, USAspending agency) pairs across all recorded SAM notices."""
    pairs = set()
    for path in sorted((settings.fixtures_dir / "search_opportunities").glob("*.json")):
        for raw in json.loads(path.read_text())["response"].get("opportunitiesData") or []:
            agency = (raw.get("fullParentPathName") or "").split(".")[0]
            if raw.get("naicsCode"):
                pairs.add((raw["naicsCode"], usaspending_agency(agency)))
    return [{"naics": n, "agency": a} for n, a in sorted(pairs, key=lambda p: (p[0], p[1] or ""))]


async def main() -> int:
    run_id = runlog.new_run_id()
    failures = 0
    async with ToolClient(run_id) as tools:
        for args in recorded_pairs():
            for tool in MARKET_TOOLS:
                try:
                    out = await tools.call("recorder", tool, args)
                    n = len(out.get("awards") or out.get("competitors") or [])
                    print(f"{tool} {args}: {n} records")
                except ToolCallError as e:
                    failures += 1
                    print(f"{tool} {args}: FAILED {e}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
