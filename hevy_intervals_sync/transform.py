"""Turn a Hevy workout into an Intervals.icu manual activity."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

WARMUP = "warmup"
SET_MARKERS = {"warmup": "W", "dropset": "D", "failure": "F"}
EXTERNAL_ID_PREFIX = "hevy_"


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _num(value: float) -> str:
    """12.0 -> '12', 7.5 -> '7.5'."""
    return f"{value:g}"


def _seconds(total: float) -> str:
    total = int(round(total))
    mins, secs = divmod(total, 60)
    return f"{mins}:{secs:02d}" if mins else f"{secs}s"


def format_set(s: dict) -> str:
    weight = s.get("weight_kg")
    reps = s.get("reps")
    duration = s.get("duration_seconds")
    distance = s.get("distance_meters")
    rpe = s.get("rpe")

    if reps:
        load = f"{_num(weight)}kg" if weight else "BW"
        text = f"{load}×{reps}"
    elif duration:
        text = _seconds(duration)
        if weight:
            text = f"{_num(weight)}kg {text}"
    elif distance:
        text = f"{_num(distance)}m"
        if weight:
            text = f"{_num(weight)}kg {text}"
    else:
        text = "–"

    if distance and (reps or duration):
        text += f" {_num(distance)}m"
    if rpe:
        text += f" @{_num(rpe)}"
    marker = SET_MARKERS.get(s.get("type") or "normal")
    return f"{marker} {text}" if marker else text


def set_volume(s: dict) -> float:
    return float(s.get("weight_kg") or 0) * float(s.get("reps") or 0)


def working_sets(workout: dict) -> list[dict]:
    return [s for ex in workout.get("exercises", []) for s in ex.get("sets", [])
            if (s.get("type") or "normal") != WARMUP]


def working_volume(workout: dict) -> float:
    return sum(set_volume(s) for s in working_sets(workout))


def session_rpe(workout: dict) -> int | None:
    """Mean RPE of working sets, rounded to Intervals' 1-10 scale.

    A proxy for session RPE: Hevy records RPE per set, not for the session.
    """
    values = [float(s["rpe"]) for s in working_sets(workout) if s.get("rpe")]
    if not values:
        return None
    return max(1, min(10, round(sum(values) / len(values))))


def session_load(workout: dict, seconds: int) -> int | None:
    """Session-RPE training load: duration in hours x session RPE x 10.

    Foster's session-RPE method (minutes x RPE), scaled so an hour at RPE 10
    scores about 100, the same scale as an hour at threshold power. Duration is
    the whole session, rests included, as in the original method.
    """
    rpe = session_rpe(workout)
    if rpe is None or seconds <= 0:
        return None
    return round(seconds / 3600 * rpe * 10)


def build_description(workout: dict) -> str:
    exercises = workout.get("exercises", [])
    sets = working_sets(workout)
    volume = working_volume(workout)

    summary = [f"{len(exercises)} exercises", f"{len(sets)} working sets"]
    if volume:
        summary.append(f"{volume:,.0f} kg working volume")
    lines = []
    if (workout.get("description") or "").strip():
        lines += [workout["description"].strip(), ""]
    lines += ["Synced from Hevy · " + " · ".join(summary), ""]

    for ex in sorted(exercises, key=lambda e: e.get("index", 0)):
        ex_sets = sorted(ex.get("sets", []), key=lambda s: s.get("index", 0))
        ex_volume = sum(set_volume(s) for s in ex_sets if (s.get("type") or "normal") != WARMUP)
        header = ex.get("title") or "Exercise"
        if ex.get("superset_id") is not None:
            header += f" [superset {ex['superset_id']}]"
        if ex_volume:
            header += f" ({ex_volume:,.0f} kg)"
        lines.append(header)
        lines.append("  " + ", ".join(format_set(s) for s in ex_sets))
        if (ex.get("notes") or "").strip():
            lines.append(f"  Note: {ex['notes'].strip()}")

    lines += ["", "W = warm-up, D = drop set, F = failure, @ = RPE, BW = bodyweight"]
    return "\n".join(lines)


def to_activity(workout: dict, tz: str, *, send_rpe: bool = True,
                send_load: bool = False) -> dict:
    start = parse_ts(workout["start_time"])
    end = parse_ts(workout["end_time"]) if workout.get("end_time") else start
    seconds = max(0, int((end - start).total_seconds()))
    start_local = start.astimezone(ZoneInfo(tz)).replace(tzinfo=None)

    activity = {
        "external_id": f"{EXTERNAL_ID_PREFIX}{workout['id']}",
        "type": "WeightTraining",
        "name": (workout.get("title") or "Strength workout").strip(),
        "description": build_description(workout),
        "start_date_local": start_local.isoformat(timespec="seconds"),
        "moving_time": seconds,
        "elapsed_time": seconds,
        "trainer": True,
    }
    volume = working_volume(workout)
    if volume:
        activity["kg_lifted"] = round(volume)
    if send_rpe:
        rpe = session_rpe(workout)
        if rpe is not None:
            activity["icu_rpe"] = rpe
    if send_load:
        load = session_load(workout, seconds)
        if load is not None:
            activity["icu_training_load"] = load
    return activity


def checksum(activity: dict) -> str:
    raw = json.dumps(activity, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(raw).hexdigest()


def workout_date(workout: dict, tz: str) -> date:
    return parse_ts(workout["start_time"]).astimezone(ZoneInfo(tz)).date()
