"""Local record of what has been sent, so unchanged workouts aren't re-sent."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS synced (
    hevy_workout_id   TEXT PRIMARY KEY,
    checksum          TEXT NOT NULL,
    icu_activity_id   TEXT,
    workout_start     TEXT,
    synced_at         TEXT NOT NULL
);
"""


class State:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.executescript(SCHEMA)

    def checksum_for(self, workout_id: str) -> str | None:
        row = self.conn.execute(
            "SELECT checksum FROM synced WHERE hevy_workout_id = ?", (workout_id,)
        ).fetchone()
        return row[0] if row else None

    def activity_id_for(self, workout_id: str) -> str | None:
        row = self.conn.execute(
            "SELECT icu_activity_id FROM synced WHERE hevy_workout_id = ?", (workout_id,)
        ).fetchone()
        return row[0] if row else None

    def record(self, workout_id: str, checksum: str, icu_id: str | None, start: str) -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self.conn:
            self.conn.execute(
                """INSERT INTO synced (hevy_workout_id, checksum, icu_activity_id, workout_start, synced_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(hevy_workout_id) DO UPDATE SET
                     checksum = excluded.checksum,
                     icu_activity_id = COALESCE(excluded.icu_activity_id, synced.icu_activity_id),
                     synced_at = excluded.synced_at""",
                (workout_id, checksum, icu_id, start, now),
            )

    def summary(self) -> tuple[int, str | None]:
        count, last = self.conn.execute(
            "SELECT COUNT(*), MAX(synced_at) FROM synced"
        ).fetchone()
        return count, last

    def close(self) -> None:
        self.conn.close()
