"""The one result type every eval case produces: a named pass/fail check with a detail line."""

from dataclasses import asdict, dataclass


@dataclass
class Check:
    suite: str  # "filters", "profile", "ranking", "injection", ...
    case: str  # which input, e.g. "acme" or a notice id
    name: str  # what was checked, e.g. "NAICS codes"
    passed: bool
    detail: str = ""  # what we got when it failed (or a short note when it passed)

    def to_dict(self) -> dict:
        return asdict(self)
