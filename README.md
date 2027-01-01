<img src="assets/icon.png" alt="" width="96" align="right">

# hevy-intervals-sync

[![CI](https://github.com/RyRyMason/hevy-intervals-sync/actions/workflows/ci.yml/badge.svg)](https://github.com/RyRyMason/hevy-intervals-sync/actions/workflows/ci.yml)

A small Docker container that copies your finished [Hevy](https://www.hevyapp.com/) strength
workouts to [Intervals.icu](https://intervals.icu/) as `WeightTraining` activities.

It checks Hevy on a timer and only makes **outbound** HTTPS calls, so it runs anywhere
Docker does (a home server, NAS, Raspberry Pi or VPS) with no open ports, public URL or
webhook needed.

```
Hevy API  ──(every 15 min)──>  hevy-intervals-sync  ──>  Intervals.icu API
                                └─ /data/state.db  (what has been sent)
```

> Not affiliated with Hevy or Intervals.icu. Needs **Hevy Pro** for API access.

## What lands in Intervals.icu

| Field | From Hevy |
|---|---|
| Type | `WeightTraining`, indoor |
| Name | Workout title |
| Start / duration | Start time in your timezone, and end − start |
| Description | Every exercise and set (see below), plus workout and exercise notes |
| `kg_lifted` | Working volume: weight × reps, warm-ups excluded |
| RPE | Mean RPE of working sets, rounded to 1–10, if you log RPE in Hevy (`SEND_RPE=false` to turn off) |
| Load | Optional (`SEND_LOAD=true`): session-RPE load, hours × RPE × 10, so 50 min at RPE 7 = 58. Needs RPE logged in Hevy |
| Sets | Optional (`SEND_SETS=true`): every set in Intervals.icu's own strength view, with a muscle map |

Example description:

```
Synced from Hevy · 4 exercises · 11 working sets · 2,130 kg working volume

Squat (Barbell) (1,080 kg)
  W 20kg×10, 60kg×6 @7, 60kg×6 @7.5, 60kg×6 @8
Bench Press (Dumbbell) (840 kg)
  14kg×10 @7, 14kg×10 @7.5, 14kg×10 @8
Plank
  45s, 40s

W = warm-up, D = drop set, F = failure, @ = RPE, BW = bodyweight
```

Each activity's `external_id` is `hevy_<workout id>`. The Intervals.icu bulk endpoint
upserts on it, so editing a workout in Hevy updates the same activity on the next poll
instead of creating a duplicate.

**Not included:** heart rate (Hevy's API doesn't expose it) and training load (no
estimate is made up). Intervals.icu counts `WeightTraining` as 0% towards fitness by
default. You can change that under Settings → "Fitness and fatigue for different activity types".

## Quick start (Docker Compose)

**1. Get your API keys**
- Hevy: Settings → Developer → API key (Hevy Pro)
- Intervals.icu: Settings → Developer Settings → API key

**2. Configure**

```bash
mkdir hevy-intervals-sync && cd hevy-intervals-sync
curl -fsSLO https://raw.githubusercontent.com/RyRyMason/hevy-intervals-sync/main/docker-compose.yml
curl -fsSL https://raw.githubusercontent.com/RyRyMason/hevy-intervals-sync/main/.env.example -o .env
chmod 600 .env
nano .env   # add both API keys and set SYNC_SINCE
```

Set `SYNC_SINCE` (e.g. `2026-01-01`) unless you want your whole Hevy history in Intervals.icu.

**3. Check, without sending anything**

```bash
docker compose run --rm hevy-intervals-sync status              # read-only: checks both keys
docker compose run --rm hevy-intervals-sync backfill --dry-run  # prints what would be sent
```

**4. Send past workouts, then start the service**

```bash
docker compose run --rm hevy-intervals-sync backfill
docker compose up -d
docker compose logs -f
```

The container reports `unhealthy` if it hasn't completed a poll in three intervals.

### Plain `docker run`

```bash
docker run -d --name hevy-intervals-sync --restart unless-stopped \
  --env-file .env -v hevy-intervals-data:/data \
  ghcr.io/ryrymason/hevy-intervals-sync:latest
```

### User and permissions (`PUID` / `PGID`)

Like most self-hosted images, the container starts as root only to hand `/data` to
`PUID:PGID` (default `1000:1000`), then drops to that user. So a host folder works
without any manual `chown`:

```yaml
    environment:
      PUID: 1000      # Unraid: 99
      PGID: 1000      # Unraid: 100
    volumes:
      - ./data:/data
```

Find your IDs with `id` on the host. If you'd rather it never runs as root, start it
with `user: "UID:GID"` instead; the folder then has to be writable by that user already.

### Unraid

The repo includes an Unraid template that fills in the whole Add Container form
(repository, icon, `/data` path, `PUID`/`PGID`, masked API key fields). In the Unraid terminal:

```bash
wget -O /boot/config/plugins/dockerMan/templates-user/my-hevy-intervals-sync.xml \
  https://raw.githubusercontent.com/RyRyMason/hevy-intervals-sync/main/unraid/hevy-intervals-sync.xml
```

Then Docker → Add Container → Template → pick **hevy-intervals-sync** (under user
templates), paste your two API keys, set `SYNC_SINCE` and Apply.

> If you already created the container by hand, Unraid has saved your settings (API
> keys included) under that same file name. Running the `wget` would overwrite them,
> so just paste the icon URL into the existing container instead:
> `https://raw.githubusercontent.com/RyRyMason/hevy-intervals-sync/main/assets/icon.png`

Check the container's logs, and run `python -m hevy_intervals_sync status` from its Console.

## Commands

| Command | What it does |
|---|---|
| `run` | Default. Polls Hevy every `POLL_MINUTES` |
| `sync [--dry-run] [--force]` | One pass over the latest workouts |
| `backfill [--dry-run] [--force]` | Every workout since `SYNC_SINCE` |
| `status` | Read-only: checks both API keys and shows sync state |
| `healthcheck` | Exit 0 if the last poll was recent (used by Docker) |

With Compose, run them as `docker compose run --rm hevy-intervals-sync <command>`, or
`docker compose exec hevy-intervals-sync python -m hevy_intervals_sync <command>`
while the service is running. `--force` re-sends workouts even if they haven't changed.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `HEVY_API_KEY` | – | Required |
| `INTERVALS_API_KEY` | – | Required |
| `INTERVALS_ATHLETE_ID` | `0` | `0` = owner of the API key |
| `PUID` / `PGID` | `1000` | User and group the container runs as and that owns `/data` |
| `SYNC_SINCE` | none | Ignore workouts before this date (`YYYY-MM-DD`) |
| `POLL_MINUTES` | `15` | Minimum 5 |
| `RECENT_PAGES` | `1` | Pages of 10 recent workouts checked each poll |
| `SEND_RPE` | `true` | Send mean working-set RPE |
| `SEND_LOAD` | `false` | Send a session-RPE training load (see below) |
| `SEND_SETS` | `false` | Send structured sets (see below) |
| `DRY_RUN` | `false` | Log instead of sending |
| `TZ` | Intervals.icu profile | IANA timezone for activity start times |

## Training load

Hevy has no heart rate or power data, so Intervals.icu gives synced sessions no load
and they don't show on the fitness chart. With `SEND_LOAD=true` the sync sends a load
from Foster's session-RPE method: duration in hours × session RPE × 10. An hour at RPE 10
scores about 100, the same scale as an hour at threshold power, so a 50-minute session at
RPE 7 scores 58. Workouts without any RPE logged get no load.

Session RPE here is the mean RPE of your working sets, a proxy for a single rating of the
whole session. Treat gym and ride loads as comparable in size, not identical in meaning.

Intervals.icu counts Weight Training at 0% towards Fitness by default. To let gym load
show in Fatigue and Form without inflating Fitness, set Weight Training to Fitness 0%
and Fatigue 100% in your Intervals.icu sport settings. To add load to workouts that are
already synced, run `sync --force` (or `backfill --force` for older ones).

## Structured sets

With `SEND_SETS=true`, each workout's sets are also written to Intervals.icu's `strength`
field, so the activity page shows set tables and a muscle map, as its built-in Hevy
connection does. To add sets to workouts that are already synced, just turn it on: recent
ones are re-sent on the next poll (run `backfill` for older ones).

- **Don't use Intervals.icu's built-in Hevy connection at the same time**, or you may get
  two activities per session.
- Custom exercises show by name, without a muscle map.
- Weights are sent as logged. If you log one dumbbell's weight, that is what shows.
- Intervals.icu works out Weight Lifted from the sets and may include warm-ups, so it can
  be higher than the working volume in the description.

## Updating

```bash
docker compose pull && docker compose up -d
```

Images are published for `linux/amd64` and `linux/arm64`: `latest` tracks `main`,
and version tags (e.g. `1.0.0`) are published for releases.

## Limitations

- **Deletions aren't synced.** If you delete a workout in Hevy, delete the activity in Intervals.icu by hand.
- Each poll checks the latest `RECENT_PAGES × 10` workouts. To push an edit to an older workout, run `backfill`.
- If another route (Apple Health via HealthFit or the Intervals.icu iOS app, Garmin, Strava) also sends your gym sessions to Intervals.icu, you'll get two activities per session. Turn one off.

## Development

```bash
pip install -r requirements.txt pytest
pytest -q
python -m hevy_intervals_sync --help
```

## Licence

MIT, except `hevy_intervals_sync/exercise_map.json`, which is derived from the
[Wavio exercise library](https://wavio.co/exercises/), built on [wger](https://wger.de)
data, and licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
