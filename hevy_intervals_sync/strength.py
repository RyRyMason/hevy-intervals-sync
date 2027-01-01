"""Turn a Hevy workout into Intervals.icu's structured `strength` field.

Intervals.icu shows this field as set tables with a muscle map. It fills in the
muscles itself from the exercise ID, so each Hevy exercise is matched to an ID
using exercise_map.json. Exercises without a match (custom ones, for example) are
sent by name only: their sets show, but without a muscle map.

Weights are sent exactly as logged in Hevy. Hevy doesn't record whether a dumbbell
weight is for one dumbbell or the pair, so no "2 x" multiplier is guessed.
"""

from __future__ import annotations

import json
from functools import lru_cache
from importlib.resources import files

SET_TYPES = {"warmup": "warmup", "dropset": "drop", "failure": "failure"}
WEIGHTED = {"reps": "weight_reps", "time": "weight_time"}


@lru_cache(maxsize=1)
def exercise_map() -> dict[str, dict]:
    raw = files(__package__).joinpath("exercise_map.json").read_text(encoding="utf-8")
    return json.loads(raw)["exercises"]


def _set(s: dict, send_rpe: bool) -> dict | None:
    out: dict = {}
    if s.get("reps") is not None:
        out["reps"] = int(s["reps"])
    if s.get("duration_seconds") is not None:
        out["seconds"] = round(s["duration_seconds"])
    if s.get("distance_meters") is not None:
        out["meters"] = s["distance_meters"]
    if not out:
        return None  # nothing was done
    if s.get("weight_kg"):
        out["kg"] = round(float(s["weight_kg"]), 2)
    if send_rpe and s.get("rpe"):
        out["rpe"] = s["rpe"]
    out["type"] = SET_TYPES.get(s.get("type") or "normal", "normal")
    return out


def _infer_measure(sets: list[dict]) -> str:
    def has(key: str) -> bool:
        return any(key in s for s in sets)

    if has("meters"):
        return "weight_distance" if has("kg") else "distance_time"
    if has("reps"):
        return "weight_reps" if has("kg") else "reps"
    return "weight_time" if has("kg") else "time"


def build_strength(workout: dict, *, send_rpe: bool = True) -> dict:
    """An empty exercise list is valid: it clears sets sent earlier."""
    exercises = []
    for ex in sorted(workout.get("exercises", []), key=lambda e: e.get("index", 0)):
        ordered = sorted(ex.get("sets", []), key=lambda s: s.get("index", 0))
        sets = [done for s in ordered if (done := _set(s, send_rpe))]
        if not sets:
            continue
        out: dict = {"name": (ex.get("title") or "Exercise").strip()}
        known = exercise_map().get(ex.get("exercise_template_id") or "")
        if known:
            out["id"] = known["id"]
            out["measure"] = known["measure"]
            if any("kg" in s for s in sets):  # weight added to a bodyweight exercise
                out["measure"] = WEIGHTED.get(known["measure"], known["measure"])
            if known.get("per_side"):
                out["per_side"] = True
        else:
            out["measure"] = _infer_measure(sets)
        if ex.get("superset_id") is not None:
            out["superset"] = str(ex["superset_id"])
        if (ex.get("notes") or "").strip():
            out["note"] = ex["notes"].strip()
        out["sets"] = sets
        exercises.append(out)
    return {"exercises": exercises}
