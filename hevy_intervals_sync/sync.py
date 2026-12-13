"""Core sync logic."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Iterable

from .clients import IntervalsClient
from .config import Config
from .state import State
from .transform import checksum, to_activity, workout_date

log = logging.getLogger(__name__)

BATCH_SIZE = 20


@dataclass
class Result:
    sent: int = 0
    unchanged: int = 0
    skipped: int = 0
    previews: list[dict] = field(default_factory=list)

    def __str__(self) -> str:
        return f"sent {self.sent}, unchanged {self.unchanged}, skipped {self.skipped}"


def sync_workouts(
    workouts: Iterable[dict],
    cfg: Config,
    intervals: IntervalsClient | None,
    state: State,
    *,
    dry_run: bool = False,
    force: bool = False,
) -> Result:
    result = Result()
    tz = cfg.timezone or "UTC"
    pending: list[tuple[dict, dict, str]] = []

    for workout in workouts:
        wid = workout.get("id")
        if not wid or not workout.get("start_time") or not workout.get("end_time"):
            result.skipped += 1
            continue
        if cfg.sync_since and workout_date(workout, tz) < cfg.sync_since:
            result.skipped += 1
            continue

        activity = to_activity(workout, tz, send_rpe=cfg.send_rpe,
                               send_load=cfg.send_load)
        digest = checksum(activity)
        if not force and state.checksum_for(wid) == digest:
            result.unchanged += 1
            continue
        pending.append((workout, activity, digest))

    if dry_run:
        for workout, activity, _ in pending:
            log.info("[dry run] would send %s %s\n%s", activity["start_date_local"],
                     activity["name"], json.dumps(activity, indent=2, ensure_ascii=False))
            result.previews.append(activity)
        return result

    if pending and intervals is None:  # pragma: no cover - guarded by caller
        raise RuntimeError("Intervals client required when not in dry-run mode")

    for i in range(0, len(pending), BATCH_SIZE):
        batch = pending[i:i + BATCH_SIZE]
        response = intervals.upsert_activities([a for _, a, _ in batch])
        ids = {r.get("external_id"): r.get("id") for r in response if isinstance(r, dict)}
        for workout, activity, digest in batch:
            icu_id = ids.get(activity["external_id"])
            state.record(workout["id"], digest, str(icu_id) if icu_id else None, workout["start_time"])
            log.info("Synced %s '%s' -> Intervals activity %s",
                     activity["start_date_local"], activity["name"], icu_id or "(id not returned)")
            result.sent += 1
    return result


def stop_paging_before(cfg: Config, workouts: list[dict]) -> bool:
    """Workouts come newest first: once a page ends before SYNC_SINCE, stop."""
    if not cfg.sync_since or not workouts:
        return False
    last = workouts[-1]
    return bool(last.get("start_time")) and workout_date(last, cfg.timezone or "UTC") < cfg.sync_since
