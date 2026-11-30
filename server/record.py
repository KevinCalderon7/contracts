"""Record live SAM.gov searches as offline fixtures. Spends one SAM request per query.

    uv run python -m server.record

Needs SAM_API_KEY in .env. Forces online mode for this process only, then checks
that the key does not appear in any fixture file before you commit them.
Already-cached queries (SQLite, 24h) are served from cache and cost nothing.
"""

import asyncio
import json
import os
import sys

os.environ["OFFLINE"] = "0"  # before project imports: settings/cache read it at import time

import server.app as app  # noqa: E402
from config import settings  # noqa: E402

# Sample company: small IT services contractor (no samples/acme_capabilities.md yet).
QUERIES = [
    {"naics": "541512"},  # Computer Systems Design Services
    {"naics": "541511"},  # Custom Computer Programming Services
    {"naics": "541519"},  # Other Computer Related Services
]


async def main() -> int:
    if not settings.sam_api_key:
        print("SAM_API_KEY is not set in .env", file=sys.stderr)
        return 1
    for q in QUERIES:
        result = await app.mcp.call_tool("search_opportunities", q)
        out = json.loads(result.content[0].text)
        print(f"{q}: {len(out['opportunities'])} of {out['total_records']} opportunities")

    leaked = [
        p for p in (settings.fixtures_dir / "search_opportunities").glob("*.json")
        if settings.sam_api_key in p.read_text()
    ]
    if leaked:
        print(f"API KEY FOUND IN FIXTURES, do not commit: {leaked}", file=sys.stderr)
        return 1
    print("OK: no API key in fixtures/search_opportunities/")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
