"""Store contra el Postgres real de docker compose (con el catálogo cargado por etl-catalog). Sin PGHOST se salta."""

import asyncio

import pytest

from conftest import rep

pytestmark = pytest.mark.anyio


async def test_rep_is_stored_with_its_metrics(store):
    await store.record(rep(1, valid=False))
    (s,) = (await store.session("a" * 32))["sets"]
    assert (s["exercise"], s["label"], s["set_no"], s["count"], s["valid"]) == ("squat", "Sentadilla", 1, 1, 0)
    (r,) = s["reps"]
    assert (r["n"], r["rom"], r["primary"], r["duration_s"]) == (1, 80.0, [90.0, 170.0], 2.0)
    assert r["faults"] == ["Baja más: lleva los muslos al menos a la paralela"]


async def test_redelivered_event_is_stored_once(store):
    await store.record(rep(1))
    await store.record(rep(1))
    assert (await store.session("a" * 32))["sets"][0]["count"] == 1


async def test_long_rest_opens_the_next_set(store):
    for n in (1, 2, 3):
        await store.record(rep(n))
    await store.record(rep(4, at=9 + 45))  # empieza 43 s después de acabar la 3
    sets = (await store.session("a" * 32))["sets"]
    assert [(s["set_no"], s["count"]) for s in sets] == [(1, 3), (2, 1)]


async def test_a_stray_rep_of_another_exercise_does_not_split_the_set(store):
    await store.record(rep(1))
    await store.record(rep(2))
    await store.record(rep(1, at=7, exercise="curl", primary=(60.0, 150.0)))
    await store.record(rep(3))
    sets = (await store.session("a" * 32))["sets"]
    assert [(s["exercise"], s["set_no"], s["count"]) for s in sets] == [("squat", 1, 3), ("curl", 1, 1)]


async def test_set_flags_fatigue_from_the_rep_where_it_shows(store):
    for n in range(1, 6):
        await store.record(rep(n))
    for n in (6, 7):
        await store.record(rep(n, duration=2.6))
    (s,) = (await store.session("a" * 32))["sets"]
    assert s["fatigue_from"] == 7
    assert s["fatigue"] == ["Repeticiones un 30% más lentas que al empezar la serie"]
    assert [r["fatigue"] for r in s["reps"]][-2:] == [[], s["fatigue"]]


async def test_unknown_session_is_none(store):
    assert await store.session("f" * 32) is None


async def test_sessions_are_listed_latest_first(store):
    await store.record(rep(1, session="1" * 32))
    await store.record(rep(1, session="2" * 32, at=60, valid=False))
    await store.record(rep(2, session="2" * 32, at=63))
    latest, older = await store.sessions(limit=10)
    assert (latest["session_id"], latest["reps"], latest["valid"], latest["exercises"]) == ("2" * 32, 2, 1, ["squat"])
    assert older["session_id"] == "1" * 32


async def test_squat_substitutes_with_dumbbells_are_dumbbell_squats(store):
    found = await store.substitutes("squat", ["dumbbell"], limit=3)
    assert found["targets"] == ["glutes", "quads"]
    assert all("squat" in s["name"] and s["equipment"] == "dumbbell" for s in found["substitutes"])
    assert not any("split" in s["name"] or "lunge" in s["name"] for s in found["substitutes"])  # eso es zancada
    assert all(s["same_movement"] for s in found["substitutes"])


async def test_split_squats_count_as_lunges(store):
    found = (await store.substitutes("lunge", ["body weight"], limit=5))["substitutes"]
    assert all(s["same_movement"] for s in found)
    assert "split squats" in {s["name"] for s in found}


async def test_squat_on_machines_is_a_leg_press(store):
    (best,) = (await store.substitutes("squat", ["leverage machine"], limit=1))["substitutes"]
    assert "leg press" in best["name"]


async def test_bench_press_without_gear_is_a_push_up(store):
    # Fase 2: por embedding, los fondos salían primero y el push-up 18.º.
    found = await store.substitutes("0025", ["body weight"], limit=5)  # 0025 = barbell bench press
    assert found["movement"] == "pushup"
    assert all("push" in s["name"] for s in found["substitutes"])


async def test_curl_substitutes_stay_on_the_biceps(store):
    found = await store.substitutes("curl", None, limit=20)
    assert len(found["substitutes"]) == 20
    assert {s["target"] for s in found["substitutes"]} == {"biceps"}  # nada de curl femoral ni de muñeca


async def test_substitute_carries_what_the_frontend_shows(store):
    (s,) = (await store.substitutes("pushup", ["body weight"], limit=1))["substitutes"]
    assert s["gif_key"].startswith("videos/") and s["attribution"].startswith("© Gym visual")
    assert s["steps_es"] and isinstance(s["steps_es"][0], str)
    assert 0 <= s["distance"] < 1


async def test_catalog_exercise_is_not_its_own_substitute(store):
    found = await store.substitutes("0025", None, limit=20)
    assert "0025" not in {s["id"] for s in found["substitutes"]}


async def test_unknown_exercise_has_no_substitutes(store):
    assert await store.substitutes("9999", None, limit=5) is None
    assert await store.substitutes("zumba", None, limit=5) is None


async def test_pose_ml_exercise_shows_its_reference_from_the_catalog(store):
    found = await store.exercise("squat")
    assert (found["id"], found["name"], found["equipment"]) == ("0413", "dumbbell squat", "dumbbell")
    assert found["gif_key"].startswith("videos/0413-") and found["attribution"].startswith("© Gym visual")
    assert found["steps_es"] and isinstance(found["steps_es"][0], str)


async def test_each_reference_is_the_same_movement_on_the_same_muscles(store):
    from workout_coach.store import TARGETS

    for name, targets in TARGETS.items():
        found = await store.exercise(name)
        assert (found["movement"], found["target"] in targets) == (name, True), found["name"]


async def test_catalog_exercise_is_found_by_id(store):
    found = await store.exercise("0025")
    assert (found["name"], found["movement"]) == ("barbell bench press", "pushup")


async def test_unknown_exercise_is_not_found(store):
    assert await store.exercise("9999") is None
    assert await store.exercise("zumba") is None


async def test_fatigue_compares_reps_within_the_set(store):
    for n in range(1, 6):
        await store.record(rep(n))
    await store.record(rep(6, at=15 + 60, duration=2.6))  # descanso: la serie 2 no hereda la base de la 1
    await store.record(rep(7, at=15 + 63, duration=2.6))
    first, second = (await store.session("a" * 32))["sets"]
    assert (second["set_no"], second["count"], second["fatigue_from"]) == (2, 2, None)


async def test_machine_curls_do_not_include_leg_curls(store):
    found = (await store.substitutes("curl", ["leverage machine"], limit=10))["substitutes"]
    assert found and {s["target"] for s in found} == {"biceps"}


async def test_squatting_curl_is_a_curl(store):
    found = (await store.substitutes("curl", ["cable"], limit=30))["substitutes"]
    assert {s["name"]: s["same_movement"] for s in found}["cable squatting curl"] is True


async def test_ping_fails_fast_when_postgres_is_unreachable():
    # /health debe contestar 503 antes de que venza el healthcheck de Docker (3 s), no colgarse 30 s.
    from psycopg_pool import AsyncConnectionPool, PoolTimeout

    from workout_coach.store import Store

    async with AsyncConnectionPool("host=127.0.0.1 port=1 connect_timeout=1", open=False) as pool:
        with pytest.raises(PoolTimeout):
            async with asyncio.timeout(3):
                await Store(pool).ping()
