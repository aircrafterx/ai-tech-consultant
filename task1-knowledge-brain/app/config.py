"""Configuration loader for Task 1 (Knowledge Brain)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

SERVICE_ROOT = Path(__file__).resolve().parent.parent
MONOREPO_ROOT = SERVICE_ROOT.parent

# Load root .env if present without overriding already-set environment variables.
load_dotenv(MONOREPO_ROOT / ".env", override=False)


@dataclass(frozen=True)
class Settings:
    """Runtime settings for Task 1."""

    gemini_api_key: str
    task1_port: int
    db_path: Path
    sitemap_url: str
    vision_model: str
    embedding_model: str
    embedding_dim: int
    user_agent: str
    max_concurrency: int
    min_delay_seconds: float
    max_delay_seconds: float
    request_timeout_seconds: float


def get_settings() -> Settings:
    """Build settings from environment variables and defaults."""
    default_db = SERVICE_ROOT / "data" / "knowledge.db"
    return Settings(
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        task1_port=int(os.getenv("TASK1_PORT", "8000")),
        db_path=Path(os.getenv("TASK1_DB_PATH", str(default_db))),
        sitemap_url=os.getenv(
            "BD_SITEMAP_URL",
            "https://support.brilliantdirectories.com/support/sitemap.xml",
        ),
        vision_model=os.getenv("GEMINI_VISION_MODEL", "gemini-2.5-flash"),
        embedding_model=os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001"),
        embedding_dim=768,
        user_agent=os.getenv(
            "CRAWLER_USER_AGENT",
            "AITechConsultantBot/1.0 (+https://support.brilliantdirectories.com; polite-kb-sync)",
        ),
        max_concurrency=2,
        min_delay_seconds=1.2,
        max_delay_seconds=2.2,
        request_timeout_seconds=30.0,
    )
