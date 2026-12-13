from datetime import date
from pathlib import Path

import pytest

from hevy_intervals_sync.config import Config, ConfigError
from hevy_intervals_sync.state import State
from hevy_intervals_sync.sync import sync_workouts
from hevy_intervals_sync.transform import (
    build_description, format_set, session_load, session_rpe, to_activity, working_volume,
)


def s(index, weight=None, reps=None, rpe=None, type_="normal", duration=None):
    return {"index": index, "type": type_, "weight_kg": weight, "reps": reps,
            "distance_meters": None, "duration_seconds": duration, "rpe": rpe,
            "custom_metric": None}


# Synthetic workout in the shape returned by GET /v1/workouts
WORKOUT = {
    "id": "00000000-0000-4000-8000-000000000001",
    "title": "Full Body A",
    "description": "",
    "start_time": "2026-12-04T08:14:36+00:00",
    "end_time": "2026-12-04T08:52:52+00:00",
    "updated_at": "2026-12-04T08:53:15.050Z",
    "exercises": [
        {"index": 0, "title": "Goblet Squat", "notes": None, "superset_id": None,
         "sets": [s(0, 12, 10, 6), s(1, 16, 10, 7.5), s(2, 16, 10, 7.5)]},
        {"index": 1, "title": "Dumbbell Step Up", "notes": None, "superset_id": None,
         "sets": [s(0, 0, 10, 6), s(1, 0, 10, 6)]},
        {"index": 2, "title": "Plank", "notes": None, "superset_id": None,
         "sets": [s(0, duration=33), s(1, duration=31)]},
    ],
}

SUMMER = dict(WORKOUT, id="summer", start_time="2026-07-01T07:00:00+00:00",
              end_time="2026-07-01T08:00:00+00:00",
              exercises=[{"index": 0, "title": "Squat (Barbell)", "notes": "felt good",
                          "superset_id": None,
                          "sets": [s(0, 20, 10, type_="warmup"), s(1, 60, 6), s(2, 60, 6)]}])


def cfg(tmp_path: Path, **over) -> Config:
    env = {"HEVY_API_KEY": "h", "INTERVALS_API_KEY": "i", "DATA_DIR": str(tmp_path),
           "TZ": "Europe/London"}
    env.update(over)
    return Config.from_env(env)


def test_activity_fields():
    a = to_activity(WORKOUT, "Europe/London")
    assert a["external_id"] == "hevy_00000000-0000-4000-8000-000000000001"
    assert a["type"] == "WeightTraining"
    assert a["start_date_local"] == "2026-12-04T08:14:36"
    assert a["moving_time"] == 38 * 60 + 16
    assert a["kg_lifted"] == 120 + 160 + 160
    assert a["icu_rpe"] == 7  # mean of 6, 7.5, 7.5, 6, 6 = 6.6


def test_bst_converts_to_local_time():
    assert to_activity(SUMMER, "Europe/London")["start_date_local"] == "2026-07-01T08:00:00"


def test_warmups_excluded_from_volume_and_marked():
    assert working_volume(SUMMER) == 720
    desc = build_description(SUMMER)
    assert "W 20kg×10" in desc
    assert "Squat (Barbell) (720 kg)" in desc
    assert "Note: felt good" in desc


def test_set_formatting():
    assert format_set(s(0, 16, 10, 7.5)) == "16kg×10 @7.5"
    assert format_set(s(0, 0, 10)) == "BW×10"
    assert format_set(s(0, duration=33)) == "33s"
    assert format_set(s(0, duration=95)) == "1:35"
    assert format_set(s(0, 40, 8, type_="failure")) == "F 40kg×8"


def test_no_rpe():
    assert session_rpe(SUMMER) is None
    assert "icu_rpe" not in to_activity(SUMMER, "Europe/London")
    assert "icu_rpe" not in to_activity(WORKOUT, "Europe/London", send_rpe=False)


class FakeIntervals:
    def __init__(self):
        self.calls = []

    def upsert_activities(self, activities):
        self.calls.append(activities)
        return [{"id": f"i{n}", "external_id": a["external_id"]} for n, a in enumerate(activities)]


def test_sync_is_idempotent_and_resends_edits(tmp_path):
    c = cfg(tmp_path)
    state, icu = State(c.db_path), FakeIntervals()

    assert sync_workouts([WORKOUT, SUMMER], c, icu, state).sent == 2
    again = sync_workouts([WORKOUT, SUMMER], c, icu, state)
    assert (again.sent, again.unchanged) == (0, 2)

    edited = dict(WORKOUT, title="Full Body A - edited")
    assert sync_workouts([edited], c, icu, state).sent == 1
    assert icu.calls[-1][0]["name"] == "Full Body A - edited"
    assert len(icu.calls) == 2


def test_sync_since_and_dry_run(tmp_path):
    c = cfg(tmp_path, SYNC_SINCE="2026-12-01")
    state, icu = State(c.db_path), FakeIntervals()
    r = sync_workouts([WORKOUT, SUMMER], c, icu, state, dry_run=True)
    assert (len(r.previews), r.skipped) == (1, 1)
    assert icu.calls == []
    assert state.summary()[0] == 0


def test_in_progress_workout_skipped(tmp_path):
    c = cfg(tmp_path)
    r = sync_workouts([dict(WORKOUT, end_time=None)], c, FakeIntervals(), State(c.db_path))
    assert r.skipped == 1


def test_config_validation(tmp_path):
    with pytest.raises(ConfigError):
        Config.from_env({"INTERVALS_API_KEY": "i"})
    with pytest.raises(ConfigError):
        cfg(tmp_path, SYNC_SINCE="1 Dec")
    assert cfg(tmp_path, SYNC_SINCE="2026-12-01").sync_since == date(2026, 12, 1)


def test_timezone_optional_and_validated(tmp_path):
    env = {"HEVY_API_KEY": "h", "INTERVALS_API_KEY": "i", "DATA_DIR": str(tmp_path)}
    assert Config.from_env(env).timezone is None
    with pytest.raises(ConfigError):
        Config.from_env(dict(env, TZ="Mars/Olympus"))
    assert to_activity(WORKOUT, "America/New_York")["start_date_local"] == "2026-12-04T03:14:36"


def test_session_load_off_by_default():
    assert "icu_training_load" not in to_activity(WORKOUT, "Europe/London")


def test_session_load():
    # 38:16 at session RPE 7 -> 0.6378 h x 7 x 10 = 44.6
    a = to_activity(WORKOUT, "Europe/London", send_load=True)
    assert a["icu_training_load"] == 45
    assert session_load(WORKOUT, 3600) == 70


def test_no_load_without_rpe():
    assert session_load(SUMMER, 3600) is None
    assert "icu_training_load" not in to_activity(SUMMER, "Europe/London", send_load=True)


def test_send_load_setting(tmp_path):
    assert cfg(tmp_path).send_load is False
    assert cfg(tmp_path, SEND_LOAD="true").send_load is True
