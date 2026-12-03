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
RECIPIENT_SEARCH_URL = "https://api.usaspending.gov/api/v2/search/spending_by_category/recipient/"
RECIPIENT_PAGE_URL = "https://www.usaspending.gov/recipient/{id}/latest"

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


def build_filters(naics: str, agency: str | None, years: int, today: date | None = None) -> dict[str, Any]:
    """USAspending search filters shared by award and recipient searches: contracts only."""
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
    return filters


async def _post(url: str, body: dict[str, Any]) -> dict[str, Any]:
    """POST JSON and return the raw response. Raises httpx.HTTPError on failure."""
    async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
        resp = await client.post(url, json=body)
        resp.raise_for_status()
        return resp.json()


async def search_awards(
    naics: str,
    agency: str | None,
    years: int,
    limit: int,
    sort: Literal["recent", "largest"],
    today: date | None = None,
) -> dict[str, Any]:
    """spending_by_award: individual contract awards, newest or largest first."""
    body = {
        "filters": build_filters(naics, agency, years, today),
        "fields": AWARD_FIELDS,
        "limit": limit,
        "page": 1,
        "sort": SORT_FIELDS[sort],
        "order": "desc",
    }
    return await _post(AWARD_SEARCH_URL, body)


async def top_recipients(
    naics: str,
    agency: str | None,
    years: int,
    limit: int,
    today: date | None = None,
) -> dict[str, Any]:
    """spending_by_category/recipient: recipients ranked by total obligated contract dollars."""
    body = {"filters": build_filters(naics, agency, years, today), "limit": limit, "page": 1}
    return await _post(RECIPIENT_SEARCH_URL, body)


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


def trim_recipient(raw: dict[str, Any], rank: int, naics: str, agency: str | None) -> dict[str, Any]:
    """Keep only what agents need.

    `naics` and `agency` are the QUERY's filters (the API returns per-recipient totals,
    not per-record codes). They let the reviewer reject a competitor cited for a notice
    with a different NAICS or agency. `agency` is None when the ranking spans all agencies.

    `id` is USAspending's recipient hash (stable across calls). A few rows (e.g. redacted
    or multiple recipients) have no recipient_id; fall back to UEI, then the name, so every
    record still has an id an agent can cite.
    """
    name = raw.get("name")
    recipient_id = raw.get("recipient_id")
    record_id = recipient_id or (f"UEI:{raw['uei']}" if raw.get("uei") else f"NAME:{name}")
    return {
        "id": record_id,
        "rank": rank,
        "name": name,
        "uei": raw.get("uei"),
        "amount": raw.get("amount"),
        "naics": naics,
        "agency": agency,
        "url": RECIPIENT_PAGE_URL.format(id=recipient_id) if recipient_id else None,
    }
