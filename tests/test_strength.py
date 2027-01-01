import json

import pytest

from hevy_intervals_sync.clients import IntervalsClient
from hevy_intervals_sync.http import ApiError
from hevy_intervals_sync.state import State
from hevy_intervals_sync.strength import build_strength
from hevy_intervals_sync.sync import sync_workouts
from test_sync import WORKOUT, FakeIntervals, cfg, s


def ex(title, sets, template=None, **over):
    return {"index": 0, "title": title, "notes": None, "superset_id": None,
            "exercise_template_id": template, "sets": sets, **over}


def one(exercise, **kw):
    return build_strength({"exercises": [exercise]}, **kw)["exercises"][0]


class Fake(FakeIntervals):
    def __init__(self, error=None):
        super().__init__()
        self.sets, self.error = [], error

    def set_strength(self, activity_id, strength):
        if self.error:
            raise self.error
        self.sets.append((activity_id, strength))


def test_known_exercise_and_set_fields():
    out = one(ex("Romanian Deadlift (Barbell)",
                 [s(0, 20, 10, type_="warmup"), s(1, 35, 8, 7.5), s(2, 30, 6, type_="dropset")],
                 "2B4B7310", superset_id=0, notes=" slow "))
    assert out["id"] and out["measure"] == "weight_reps"
    assert (out["superset"], out["note"]) == ("0", "slow")
    assert out["sets"] == [
        {"reps": 10, "kg": 20.0, "type": "warmup"},
        {"reps": 8, "kg": 35.0, "rpe": 7.5, "type": "normal"},
        {"reps": 6, "kg": 30.0, "type": "drop"},
    ]


def test_dumbbell_weight_sent_as_logged():
    out = one(ex("Bench Press (Dumbbell)", [s(0, 14, 10)], "3601968B"))
    assert out["sets"][0]["kg"] == 14
    assert "implements" not in out


def test_custom_exercise_is_name_only():
    out = one(ex("Skater Hops", [s(0, None, 6)], "custom-uuid"))
    assert "id" not in out
    assert (out["name"], out["measure"]) == ("Skater Hops", "reps")
    assert one(ex("Hold", [s(0, duration=45)]))["measure"] == "time"


def test_rpe_setting_and_empty_sets():
    assert "rpe" not in one(ex("X", [s(0, 10, 5, 8)]), send_rpe=False)["sets"][0]
    assert build_strength({"exercises": [ex("X", [s(0)])]}) == {"exercises": []}


def test_off_by_default(tmp_path):
    c, icu = cfg(tmp_path), Fake()
    sync_workouts([WORKOUT], c, icu, State(c.db_path))
    assert icu.sets == []


def test_turning_on_resends_once_and_keeps_load(tmp_path):
    c, icu = cfg(tmp_path, SEND_LOAD="true"), Fake()
    state = State(c.db_path)
    sync_workouts([WORKOUT], c, icu, state)
    on = cfg(tmp_path, SEND_LOAD="true", SEND_SETS="true")
    assert sync_workouts([WORKOUT], on, icu, state).sent == 1
    assert sync_workouts([WORKOUT], on, icu, state).unchanged == 1
    assert len(icu.sets) == 1 and icu.sets[0][0] == "i0"
    assert icu.calls[-1][0]["icu_training_load"] == 45
    assert "strength" not in icu.calls[-1][0]


def test_rejected_sets_do_not_block_or_loop(tmp_path):
    c = cfg(tmp_path, SEND_SETS="true")
    state = State(c.db_path)
    icu = Fake(ApiError("Intervals.icu", 422, "bad"))
    assert sync_workouts([WORKOUT], c, icu, state).sent == 1
    assert sync_workouts([WORKOUT], c, icu, state).unchanged == 1


@pytest.mark.parametrize("status", [None, 401, 503])
def test_temporary_failure_is_retried(tmp_path, status):
    c = cfg(tmp_path, SEND_SETS="true")
    state = State(c.db_path)
    with pytest.raises(ApiError):
        sync_workouts([WORKOUT], c, Fake(ApiError("Intervals.icu", status, "down")), state)
    assert sync_workouts([WORKOUT], c, Fake(), state).sent == 1


def test_dry_run_previews_sets(tmp_path):
    c, icu = cfg(tmp_path, SEND_SETS="true"), Fake()
    r = sync_workouts([WORKOUT], c, icu, State(c.db_path), dry_run=True)
    assert r.previews[0]["strength"]["exercises"]
    assert icu.calls == [] and icu.sets == []


def test_put_sends_only_strength():
    seen = {}

    class Session:
        headers = {}

        def request(self, method, url, **kw):
            seen.update(method=method, url=url, **kw)
            return type("R", (), {"status_code": 200, "headers": {}})()

    IntervalsClient("k", session=Session()).set_strength("i1", {"exercises": []})
    assert (seen["method"], seen["json"]) == ("PUT", {"strength": {"exercises": []}})
    assert seen["url"].endswith("/api/v1/activity/i1")
    json.dumps(seen["json"])
