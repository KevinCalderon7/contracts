"""USAspending.gov client: raw API calls + trimming to the fields agents need.

No API key, no daily quota. Docs: https://api.usaspending.gov/docs/endpoints
We cache the RAW response (not the trimmed one) so trimming can change
without re-recording fixtures.
"""

from datetime import date, timedelta
from typing import Any, Literal

import httpx

AWARD_SEARCH_URL = "https://api.usaspending.gov/api/v2/search/spending_by_award/"
AWARD_PAGE_URL = "https://www.usaspending.gov/award/{id}"

# Contract award types only: A=BPA call, B=purchase order, C=delivery order, D=definitive contract.
CONTRACT_AWARD_TYPES = ["A", "B", "C", "D"]

AWARD_FIELDS = [
    "Award ID",
    "Recipient Name",
    "Award Amount",
    "Description",
    "Start Date",
    "End Date",
    "Awarding Agency",
    "Awarding Sub Agency",
    "Contract Award Type",
    "NAICS",
]

SORT_FIELDS = {"recent": "Start Date", "largest": "Award Amount"}

DESCRIPTION_MAX_CHARS = 200
TIMEOUT_S = 30.0


async def search_awards(
    naics: str,
    agency: str | None,
    years: int,
    limit: int,
    sort: Literal["recent", "largest"],
    today: date | None = None,
) -> dict[str, Any]:
    """POST to spending_by_award and return the raw JSON. Raises httpx.HTTPError on failure."""
    today = today or date.today()
    filters: dict[str, Any] = {
        "award_type_codes": CONTRACT_AWARD_TYPES,
        "naics_codes": {"require": [naics]},  # a prefix like "5415" matches all children
        "time_period": [
            {"start_date": (today - timedelta(days=365 * years)).isoformat(), "end_date": today.isoformat()}
        ],
    }
    if agency:
        filters["agencies"] = [{"type": "awarding", "tier": "toptier", "name": agency}]

    body = {
        "filters": filters,
        "fields": AWARD_FIELDS,
        "limit": limit,
        "page": 1,
        "sort": SORT_FIELDS[sort],
        "order": "desc",
    }
    async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
        resp = await client.post(AWARD_SEARCH_URL, json=body)
        resp.raise_for_status()
        return resp.json()


def trim_award(raw: dict[str, Any]) -> dict[str, Any]:
    """Keep only what agents need. `id` is USAspending's stable generated_internal_id."""
    award_id = raw["generated_internal_id"]
    description = (raw.get("Description") or "").strip()
    if len(description) > DESCRIPTION_MAX_CHARS:
        description = description[:DESCRIPTION_MAX_CHARS].rstrip() + "..."
    return {
        "id": award_id,
        "piid": raw.get("Award ID"),
        "recipient": raw.get("Recipient Name"),
        "amount": raw.get("Award Amount"),
        "start_date": raw.get("Start Date"),
        "end_date": raw.get("End Date"),
        "agency": raw.get("Awarding Agency"),
        "sub_agency": raw.get("Awarding Sub Agency"),
        "award_type": raw.get("Contract Award Type"),
        "naics": (raw.get("NAICS") or {}).get("code"),
        "description": description,
        "url": AWARD_PAGE_URL.format(id=award_id),
    }
