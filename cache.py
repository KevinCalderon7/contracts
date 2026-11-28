"""SQLite cache for every external call, plus recorded fixtures for offline mode.

Usage (inside a tool):

    result = await cache.get_or_fetch(
        tool="search_opportunities",
        args={"naics": "541512", "limit": 10},   # logical args only, never the API key
        ttl_s=SAM_TTL_S,
        fetch=lambda: call_sam_api(...),          # async, returns JSON-able data
    )
    result.data, result.cache_hit, result.source

Behavior:
  - Key = tool name + args as JSON with sorted keys (so arg order doesn't matter).
  - Online: fresh SQLite entry -> return it. Otherwise call `fetch`, store the
    response in SQLite, and also record it as a fixture under fixtures/<tool>/.
    Failed fetches are not cached.
  - Offline (OFFLINE=1): serve ONLY recorded fixtures; never call `fetch`.
    A missing fixture raises OfflineMiss listing the args that ARE recorded.
"""

import hashlib
import json
import sqlite3
import time
from collections.abc import Awaitable, Callable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from config import settings

SAM_TTL_S = 24 * 3600
USASPENDING_TTL_S = 7 * 24 * 3600


class OfflineMiss(LookupError):
    """OFFLINE=1 and no recorded fixture matches this tool + args."""


@dataclass(frozen=True)
class CacheResult:
    data: Any
    source: Literal["cache", "live", "fixture"]

    @property
    def cache_hit(self) -> bool:
        return self.source != "live"


def make_key(tool: str, args: dict[str, Any]) -> str:
    if "api_key" in args:
        raise ValueError("api_key must not be part of cache args (it would be stored and keyed on)")
    return tool + ":" + json.dumps(args, sort_keys=True, separators=(",", ":"))


class Cache:
    def __init__(
        self,
        db_path: Path,
        fixtures_dir: Path,
        offline: bool,
        clock: Callable[[], float] = time.time,
    ):
        self.db_path = db_path
        self.fixtures_dir = fixtures_dir
        self.offline = offline
        self.clock = clock

    async def get_or_fetch(
        self,
        tool: str,
        args: dict[str, Any],
        ttl_s: int,
        fetch: Callable[[], Awaitable[Any]],
    ) -> CacheResult:
        key = make_key(tool, args)

        if self.offline:
            return CacheResult(self._read_fixture(tool, args, key), "fixture")

        cached = self._read_db(key, ttl_s)
        if cached is not None:
            return CacheResult(cached, "cache")

        data = await fetch()  # exceptions propagate; nothing is cached
        self._write_db(key, tool, data)
        self._write_fixture(tool, args, key, data)
        return CacheResult(data, "live")

    # --- SQLite ---------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS cache ("
            " key TEXT PRIMARY KEY, tool TEXT NOT NULL,"
            " response TEXT NOT NULL, fetched_at REAL NOT NULL)"
        )
        return conn

    def _read_db(self, key: str, ttl_s: int) -> Any | None:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT response, fetched_at FROM cache WHERE key = ?", (key,)
            ).fetchone()
        if row is None or self.clock() - row[1] > ttl_s:
            return None
        return json.loads(row[0])

    def _write_db(self, key: str, tool: str, data: Any) -> None:
        with closing(self._connect()) as conn, conn:  # inner `conn` = commit transaction
            conn.execute(
                "INSERT OR REPLACE INTO cache (key, tool, response, fetched_at) VALUES (?, ?, ?, ?)",
                (key, tool, json.dumps(data), self.clock()),
            )

    # --- Fixtures -------------------------------------------------------

    def _fixture_path(self, tool: str, key: str) -> Path:
        digest = hashlib.sha256(key.encode()).hexdigest()[:16]
        return self.fixtures_dir / tool / f"{digest}.json"

    def _write_fixture(self, tool: str, args: dict[str, Any], key: str, data: Any) -> None:
        path = self._fixture_path(tool, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {"tool": tool, "args": args, "recorded_at": self.clock(), "response": data}
        path.write_text(json.dumps(record, indent=2, sort_keys=True))

    def _read_fixture(self, tool: str, args: dict[str, Any], key: str) -> Any:
        path = self._fixture_path(tool, key)
        if path.exists():
            return json.loads(path.read_text())["response"]

        recorded = [
            json.loads(p.read_text())["args"]
            for p in sorted((self.fixtures_dir / tool).glob("*.json"))
        ]
        hint = (
            f"recorded args for this tool: {json.dumps(recorded)}"
            if recorded
            else "no fixtures are recorded for this tool"
        )
        raise OfflineMiss(
            f"OFFLINE mode: no recorded fixture for {tool} with args {json.dumps(args, sort_keys=True)}; "
            f"retry with one of the recorded arg sets. {hint}"
        )


cache = Cache(settings.cache_path, settings.fixtures_dir, settings.offline)
