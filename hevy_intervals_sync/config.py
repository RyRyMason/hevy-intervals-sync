"""Configuration, read from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class ConfigError(RuntimeError):
    pass


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Config:
    hevy_api_key: str
    intervals_api_key: str
    intervals_athlete_id: str
    data_dir: Path
    poll_minutes: int
    recent_pages: int
    sync_since: date | None
    timezone: str | None  # None = use the Intervals.icu athlete's timezone
    send_rpe: bool
    send_load: bool
    send_sets: bool
    dry_run: bool
    hevy_base_url: str
    intervals_base_url: str

    @property
    def db_path(self) -> Path:
        return self.data_dir / "state.db"

    @property
    def heartbeat_path(self) -> Path:
        return self.data_dir / "heartbeat"

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None, *, require_keys: bool = True) -> "Config":
        env = dict(os.environ if env is None else env)

        def need(name: str) -> str:
            value = env.get(name, "").strip()
            if require_keys and not value:
                raise ConfigError(f"{name} is not set")
            return value

        since_raw = env.get("SYNC_SINCE", "").strip()
        try:
            sync_since = date.fromisoformat(since_raw) if since_raw else None
        except ValueError as exc:
            raise ConfigError(f"SYNC_SINCE must be YYYY-MM-DD, got {since_raw!r}") from exc

        try:
            poll_minutes = int(env.get("POLL_MINUTES", "15"))
            recent_pages = int(env.get("RECENT_PAGES", "1"))
        except ValueError as exc:
            raise ConfigError("POLL_MINUTES and RECENT_PAGES must be whole numbers") from exc
        if poll_minutes < 5:
            raise ConfigError("POLL_MINUTES must be at least 5")
        if not 1 <= recent_pages <= 10:
            raise ConfigError("RECENT_PAGES must be between 1 and 10")

        tz = env.get("TZ", "").strip() or None
        if tz is not None:
            try:
                ZoneInfo(tz)
            except (ZoneInfoNotFoundError, ValueError) as exc:
                raise ConfigError(f"TZ {tz!r} is not a valid IANA timezone") from exc

        return cls(
            hevy_api_key=need("HEVY_API_KEY"),
            intervals_api_key=need("INTERVALS_API_KEY"),
            intervals_athlete_id=env.get("INTERVALS_ATHLETE_ID", "0").strip() or "0",
            data_dir=Path(env.get("DATA_DIR", "/data")),
            poll_minutes=poll_minutes,
            recent_pages=recent_pages,
            sync_since=sync_since,
            timezone=tz,
            send_rpe=_bool(env.get("SEND_RPE"), True),
            send_load=_bool(env.get("SEND_LOAD"), False),
            send_sets=_bool(env.get("SEND_SETS"), False),
            dry_run=_bool(env.get("DRY_RUN"), False),
            hevy_base_url=env.get("HEVY_BASE_URL", "https://api.hevyapp.com").rstrip("/"),
            intervals_base_url=env.get("INTERVALS_BASE_URL", "https://intervals.icu").rstrip("/"),
        )
