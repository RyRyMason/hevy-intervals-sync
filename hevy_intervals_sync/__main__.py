"""Command line entry point.

    python -m hevy_intervals_sync run        # long-running service (container default)
    python -m hevy_intervals_sync sync       # one pass over recent workouts
    python -m hevy_intervals_sync backfill   # every workout since SYNC_SINCE
    python -m hevy_intervals_sync status     # read-only: check keys and show state
    python -m hevy_intervals_sync healthcheck
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import __version__
from .clients import HevyClient, IntervalsClient
from .config import Config, ConfigError
from .http import ApiError
from .privileges import PrivilegeError, drop_privileges
from .state import State
from .sync import stop_paging_before, sync_workouts

log = logging.getLogger("hevy_intervals_sync")


def _setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )


def _clients(cfg: Config) -> tuple[HevyClient, IntervalsClient]:
    return (
        HevyClient(cfg.hevy_api_key, cfg.hevy_base_url),
        IntervalsClient(cfg.intervals_api_key, cfg.intervals_athlete_id, cfg.intervals_base_url),
    )


def _recent(hevy: HevyClient, cfg: Config) -> list[dict]:
    return list(hevy.iter_workouts(max_pages=cfg.recent_pages))


def _all(hevy: HevyClient, cfg: Config) -> list[dict]:
    workouts: list[dict] = []
    page = 1
    while True:
        data = hevy.workouts_page(page)
        batch = data.get("workouts", [])
        workouts.extend(batch)
        if page >= int(data.get("page_count") or 1) or stop_paging_before(cfg, batch):
            return workouts
        page += 1


def cmd_status(cfg: Config) -> int:
    hevy, intervals = _clients(cfg)
    ok = True
    try:
        data = hevy.workouts_page(1)
        latest = (data.get("workouts") or [{}])[0]
        print(f"Hevy:          OK - {data.get('page_count', '?')} pages of workouts, "
              f"latest '{latest.get('title', '-')}' at {latest.get('start_time', '-')}")
    except ApiError as exc:
        ok = False
        print(f"Hevy:          FAILED - {exc}")
    try:
        athlete = intervals.athlete()
        print(f"Intervals.icu: OK - athlete {athlete.get('id', '?')} ({athlete.get('name', '')}), "
              f"timezone {athlete.get('timezone', '?')}")
    except ApiError as exc:
        ok = False
        print(f"Intervals.icu: FAILED - {exc}")

    state = State(cfg.db_path)
    count, last = state.summary()
    state.close()
    print(f"State:         {count} workouts synced, last sync {last or 'never'} ({cfg.db_path})")
    print(f"Settings:      SYNC_SINCE={cfg.sync_since or 'not set'}, POLL_MINUTES={cfg.poll_minutes}, "
          f"TZ={cfg.timezone or 'from Intervals.icu'}, SEND_RPE={cfg.send_rpe}, "
          f"SEND_LOAD={cfg.send_load}, SEND_SETS={cfg.send_sets}, DRY_RUN={cfg.dry_run}")
    return 0 if ok else 1


def _with_timezone(cfg: Config, intervals: IntervalsClient) -> Config:
    """Use TZ if set, otherwise the timezone on the Intervals.icu athlete profile."""
    if cfg.timezone:
        return cfg
    tz = intervals.athlete().get("timezone") or "UTC"
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        log.warning("Intervals.icu timezone %r not recognised, using UTC", tz)
        tz = "UTC"
    log.info("Using timezone %s from Intervals.icu (set TZ to override)", tz)
    return replace(cfg, timezone=tz)


def cmd_once(cfg: Config, *, backfill: bool, dry_run: bool, force: bool) -> int:
    hevy, intervals = _clients(cfg)
    state = State(cfg.db_path)
    try:
        cfg = _with_timezone(cfg, intervals)
        workouts = _all(hevy, cfg) if backfill else _recent(hevy, cfg)
        result = sync_workouts(workouts, cfg, intervals, state, dry_run=dry_run, force=force)
        log.info("%s%s", "[dry run] " if dry_run else "", result)
        return 0
    except ApiError as exc:
        log.error("%s", exc)
        return 1
    finally:
        state.close()


def cmd_run(cfg: Config) -> int:
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    log.info("hevy-intervals-sync %s starting: every %d min, SYNC_SINCE=%s, dry run=%s",
             __version__, cfg.poll_minutes, cfg.sync_since or "not set", cfg.dry_run)
    if cfg.sync_since is None:
        log.warning("SYNC_SINCE is not set: the latest %d workouts will be sent on first run",
                    cfg.recent_pages * HevyClient.PAGE_SIZE)

    hevy, intervals = _clients(cfg)
    state = State(cfg.db_path)
    try:
        while not stop.is_set():
            started = time.monotonic()
            try:
                cfg = _with_timezone(cfg, intervals)
                result = sync_workouts(_recent(hevy, cfg), cfg, intervals, state, dry_run=cfg.dry_run)
                if result.sent or result.previews:
                    log.info("%s", result)
                cfg.heartbeat_path.write_text(datetime.now(timezone.utc).isoformat())
            except ApiError as exc:
                log.error("Sync failed: %s", exc)
            except Exception:  # keep the service alive; the next poll retries
                log.exception("Unexpected error during sync")
            stop.wait(max(0, cfg.poll_minutes * 60 - (time.monotonic() - started)))
    finally:
        state.close()
    log.info("Stopped")
    return 0


def cmd_healthcheck(cfg: Config) -> int:
    try:
        beat = datetime.fromisoformat(cfg.heartbeat_path.read_text().strip())
    except (OSError, ValueError):
        return 1
    age = (datetime.now(timezone.utc) - beat).total_seconds()
    return 0 if age < cfg.poll_minutes * 60 * 3 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hevy-intervals-sync", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run", help="run continuously, polling Hevy")
    for name in ("sync", "backfill"):
        p = sub.add_parser(name, help=f"one-off {name}")
        p.add_argument("--dry-run", action="store_true", help="show what would be sent, send nothing")
        p.add_argument("--force", action="store_true", help="re-send even if unchanged")
    sub.add_parser("status", help="check API keys and show sync state (read-only)")
    sub.add_parser("healthcheck", help="exit 0 if the service polled recently")
    args = parser.parse_args(argv)

    if args.command == "healthcheck":
        return cmd_healthcheck(Config.from_env(require_keys=False))

    _setup_logging()
    try:
        drop_privileges(Path(os.environ.get("DATA_DIR", "/data")))
    except PrivilegeError as exc:
        log.error("Configuration error: %s", exc)
        return 2
    try:
        cfg = Config.from_env()
    except ConfigError as exc:
        log.error("Configuration error: %s", exc)
        return 2

    if args.command == "status":
        return cmd_status(cfg)
    if args.command in ("sync", "backfill"):
        return cmd_once(cfg, backfill=args.command == "backfill",
                        dry_run=args.dry_run or cfg.dry_run, force=args.force)
    return cmd_run(cfg)


if __name__ == "__main__":
    sys.exit(main())
