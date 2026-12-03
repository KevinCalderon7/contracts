"""SAM.gov Opportunities API client: raw API call + trimming to the fields agents need.

Docs: https://open.gsa.gov/api/get-opportunities-public-api/
Quota is ~10 requests/day on a public key, so every call goes through cache.py
and is never retried automatically.

The API key is a URL query parameter. httpx puts the full URL (key included) in
its exception messages, so callers must NEVER log or chain httpx exceptions from
this module; use `redact()` on any text that could contain a URL.
We cache the RAW response (not the trimmed one) so trimming can change without
spending quota to re-record fixtures.
"""

import re
from datetime import date, timedelta
from typing import Any

import httpx

SEARCH_URL = "https://api.sam.gov/opportunities/v2/search"
TIMEOUT_S = 30.0

_API_KEY_RE = re.compile(r"(api_key=)[^&\s\"']+", re.IGNORECASE)


def redact(text: str) -> str:
    """Replace any api_key=... value in `text` with ***."""
    return _API_KEY_RE.sub(r"\1***", text)


def _sam_date(d: date) -> str:
    return d.strftime("%m/%d/%Y")  # SAM wants MM/dd/yyyy


def build_params(
    naics: str,
    keyword: str | None,
    posted_within_days: int,
    limit: int,
    today: date | None = None,
) -> dict[str, str | int]:
    """Query params WITHOUT the api_key (so they are safe to log or assert on in tests)."""
    today = today or date.today()
    params: dict[str, str | int] = {
        "postedFrom": _sam_date(today - timedelta(days=posted_within_days)),
        "postedTo": _sam_date(today),
        "ncode": naics,
        "limit": limit,
        "offset": 0,
    }
    if keyword:
        params["title"] = keyword
    return params


async def search(
    api_key: str,
    naics: str,
    keyword: str | None,
    posted_within_days: int,
    limit: int,
) -> dict[str, Any]:
    """GET /opportunities/v2/search and return the raw JSON. Raises httpx.HTTPError on failure."""
    params = build_params(naics, keyword, posted_within_days, limit)
    async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
        resp = await client.get(SEARCH_URL, params={**params, "api_key": api_key})
        resp.raise_for_status()
        return resp.json()


def _place(raw: dict[str, Any]) -> str | None:
    pop = raw.get("placeOfPerformance") or {}
    city = (pop.get("city") or {}).get("name")
    state = (pop.get("state") or {}).get("code")
    parts = [p for p in (city, state) if p]
    return ", ".join(parts) or None


def trim_opportunity(raw: dict[str, Any]) -> dict[str, Any]:
    """Keep only what agents need. `id` is SAM's stable noticeId."""
    path = [p.strip() for p in (raw.get("fullParentPathName") or "").split(".") if p.strip()]
    return {
        "id": raw["noticeId"],
        "title": raw.get("title"),
        "solicitation_number": raw.get("solicitationNumber"),
        "agency": path[0] if path else None,
        "office": path[-1] if len(path) > 1 else None,
        "type": raw.get("type"),
        "posted_date": raw.get("postedDate"),
        "response_deadline": raw.get("responseDeadLine") or None,  # SAM sometimes sends ""
        "naics": raw.get("naicsCode"),
        "psc": raw.get("classificationCode"),
        "set_aside": raw.get("typeOfSetAsideDescription"),
        "set_aside_code": raw.get("typeOfSetAside") or None,
        "active": raw.get("active") == "Yes",
        "place_of_performance": _place(raw),
        "url": raw.get("uiLink"),
    }
