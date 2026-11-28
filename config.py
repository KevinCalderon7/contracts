"""Settings loaded from the environment / .env. Import `settings` from here."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent

load_dotenv(ROOT / ".env")


def _flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes"}


@dataclass(frozen=True)
class Settings:
    sam_api_key: str | None
    offline: bool
    llm_provider: str  # "anthropic" | "bedrock"
    model_id: str | None
    aws_region: str | None

    cache_path: Path = ROOT / "cache.sqlite"
    fixtures_dir: Path = ROOT / "fixtures"
    skills_dir: Path = ROOT / "skills"
    logs_dir: Path = ROOT / "logs"
    out_dir: Path = ROOT / "out"

    def __repr__(self) -> str:
        # Never print the SAM key, even by accident.
        key = "***" if self.sam_api_key else None
        return (
            f"Settings(sam_api_key={key!r}, offline={self.offline}, "
            f"llm_provider={self.llm_provider!r}, model_id={self.model_id!r})"
        )


def load_settings() -> Settings:
    return Settings(
        sam_api_key=os.getenv("SAM_API_KEY") or None,
        offline=_flag("OFFLINE"),
        llm_provider=os.getenv("LLM_PROVIDER", "anthropic"),
        model_id=os.getenv("MODEL_ID") or None,
        aws_region=os.getenv("AWS_REGION") or None,
    )


settings = load_settings()
