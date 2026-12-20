from __future__ import annotations

import os
from dataclasses import dataclass

APP_NAME = "Bahi"
APP_TAGLINE = "A shop's day book that works with no network."
API_PREFIX = "/api/v1"


@dataclass(frozen=True)
class Settings:
    database_url: str
    duplicate_window_seconds: int
    max_clock_skew_seconds: int
    pull_page_size: int

    @staticmethod
    def from_env() -> "Settings":
        return Settings(
            database_url=os.environ.get(
                "DATABASE_URL",
                "postgresql+psycopg://bahi:bahi@localhost:5432/bahi",
            ),
            duplicate_window_seconds=int(os.environ.get("DUPLICATE_WINDOW_SECONDS", "600")),
            max_clock_skew_seconds=int(os.environ.get("MAX_CLOCK_SKEW_SECONDS", "86400")),
            pull_page_size=int(os.environ.get("PULL_PAGE_SIZE", "500")),
        )


settings = Settings.from_env()
