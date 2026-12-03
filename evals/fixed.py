"""Inputs every eval shares, fixed so results never drift with the calendar."""

from datetime import datetime, timezone
from pathlib import Path

from schemas import CompanyProfile

ROOT = Path(__file__).resolve().parent.parent
CASES_DIR = Path(__file__).resolve().parent / "cases"

# The fixtures were recorded on 2026-11-30; this is the "today" the filters see.
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

ACME_CAPABILITIES = (ROOT / "samples" / "acme_capabilities.md").read_text()

# What extract_profile should produce for Acme. The ranking eval uses this fixed profile
# (not a model-extracted one) so a profile mistake cannot hide or cause a ranking result.
ACME_PROFILE = CompanyProfile(
    name="Acme Digital Services, LLC",
    naics=["541512", "541511", "541519"],
    keywords=["cloud migration", "custom web and API development", "IT service desk", "DevSecOps", "data dashboards"],
    set_aside_codes=["SBA", "SBP"],
)
