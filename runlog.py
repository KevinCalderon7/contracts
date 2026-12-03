"""Run logs: one JSONL line per model call and per tool call, in logs/<run_id>.jsonl.

Fields: ts, run_id, agent, kind ("model" | "tool"), tool, args (redacted), latency_ms,
cache_hit, input_tokens, output_tokens, error. Prompts and tool outputs are NOT logged:
they are large and may hold untrusted text. Secrets are redacted before writing.
"""

import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from config import settings

LOGS_DIR: Path = settings.logs_dir  # tests point this at tmp_path

_SECRET_KEY_RE = re.compile(r"(api_?key|token|secret|password)", re.IGNORECASE)
_SECRET_IN_TEXT_RE = re.compile(r"(api_key=)[^&\s\"']+", re.IGNORECASE)


def new_run_id() -> str:
    """Sortable and unique, e.g. 20261203T161502Z-1a2b3c."""
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]


def redact(value: Any) -> Any:
    """Replace secret-looking dict keys' values with *** and api_key=... inside strings."""
    if isinstance(value, dict):
        return {k: "***" if _SECRET_KEY_RE.search(str(k)) else redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str):
        return _SECRET_IN_TEXT_RE.sub(r"\1***", value)
    return value


def log_call(
    *,
    run_id: str,
    agent: str,
    kind: Literal["model", "tool"],
    tool: str,
    latency_ms: float,
    args: dict[str, Any] | None = None,
    cache_hit: bool | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    error: str | None = None,
) -> None:
    line = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id,
        "agent": agent,
        "kind": kind,
        "tool": tool,
        "args": redact(args or {}),
        "latency_ms": round(latency_ms, 1),
        "cache_hit": cache_hit,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "error": redact(error) if error else None,
    }
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOGS_DIR / f"{run_id}.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")
