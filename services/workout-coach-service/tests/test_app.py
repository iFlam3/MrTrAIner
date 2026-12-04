import asyncio
import json
import os
import uuid

import pytest
from fastapi.testclient import TestClient

from workout_coach.app import create_app

SESSION = {"session_id": "a" * 32, "sets": [{"exercise": "squat", "label": "Sentadilla", "set_no": 1, "count": 1,
                                             "valid": 1, "fatigue_from": None, "fatigue": [], "reps": []}]}


class FakeStore:
    def __init__(self, up=True):
        self.up, self.calls = up, []

    async def ping(self):
        if not self.up:
            raise OSError("Postgres caído")

    async def sessions(self, limit):
        self.calls.append(("sessions", limit))
        return [{"session_id": "a" * 32, "reps": 1}]

    async def session(self, session_id):
        return SESSION if session_id == "a" * 32 else None

    async def substitutes(self, exercise, equipment, limit):
        self.calls.append(("substitutes", exercise, equipment, limit))
        return None if exercise == "9999" else {"exercise": exercise, "substitutes": []}

    async def exercise(self, exercise):
        self.calls.append(("exercise", exercise))
        return None if exercise == "9999" else {"id": "0413", "name": "dumbbell squat"}


class FakeConsumer:
    def __init__(self, alive=True, error=None):
        self.alive, self.error, self.cancelled = alive, error, False

    async def run(self):
        try:
            if self.alive:
                await asyncio.Event().wait()  # como el de verdad: hasta que lo cancelan
        except asyncio.CancelledError:
            self.cancelled = True
            raise


def client(store=None, consumer=None, **kw) -> TestClient:
    return TestClient(create_app(store=store or FakeStore(), consumer=consumer or FakeConsumer(), **kw),
                      base_url="http://localhost")  # el Host por defecto, testserver, no está en la lista blanca


def test_health_is_ok_with_postgres_and_the_consumer_running():
    with client() as c:
        assert c.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("store, consumer", [
    (FakeStore(up=False), FakeConsumer()),
    (FakeStore(), FakeConsumer(alive=False)),
    (FakeStore(), FakeConsumer(error="Redis no responde")),
])
def test_health_fails_when_a_part_is_down(store, consumer):
    with client(store, consumer) as c:
        r = c.get("/health")
    assert r.status_code == 503 and r.json()["detail"]


def test_consumer_is_stopped_on_shutdown():
    consumer = FakeConsumer()
    with client(consumer=consumer):
        pass
    assert consumer.cancelled


def test_unknown_host_is_refused():
    with client() as c:
        assert c.get("/health", headers={"host": "evil.example"}).status_code == 400


def test_database_outage_is_a_503_not_a_500():
    import psycopg

    class DownStore(FakeStore):
        async def sessions(self, limit):
            raise psycopg.OperationalError("connection refused")

    with client(DownStore()) as c:
        r = c.get("/sessions")
    assert r.status_code == 503 and "Postgres" in r.json()["detail"]


def test_compose_service_name_is_an_allowed_host():
    with client() as c:
        assert c.get("/health", headers={"host": "workout-coach:8000"}).status_code == 200


def test_sessions_are_listed():
    store = FakeStore()
    with client(store) as c:
        assert c.get("/sessions?limit=5").json() == [{"session_id": "a" * 32, "reps": 1}]
        assert c.get("/sessions?limit=0").status_code == 422
        assert c.get("/sessions?limit=101").status_code == 422
    assert store.calls == [("sessions", 5)]


def test_session_is_returned_with_its_sets():
    with client() as c:
        assert c.get(f"/sessions/{'a' * 32}").json() == SESSION
        missing = c.get(f"/sessions/{'b' * 32}")
        assert missing.status_code == 404 and "sesión" in missing.json()["detail"]
        assert c.get("/sessions/..%2F..%2Fetc").status_code in (404, 422)
        assert c.get("/sessions/ABC").status_code == 422


def test_substitutes_pass_exercise_equipment_and_limit():
    store = FakeStore()
    with client(store) as c:
        r = c.get("/substitutes", params=[("exercise", "squat"), ("equipment", "dumbbell"),
                                          ("equipment", "body weight"), ("limit", "3")])
        assert r.status_code == 200
        assert c.get("/substitutes?exercise=0025").status_code == 200
    assert store.calls == [("substitutes", "squat", ["dumbbell", "body weight"], 3), ("substitutes", "0025", None, 5)]


def test_substitutes_reject_unknown_or_malformed_input():
    with client() as c:
        unknown = c.get("/substitutes?exercise=9999")
        assert unknown.status_code == 404 and "squat" in unknown.json()["detail"]
        assert c.get("/substitutes?exercise=Squat;DROP").status_code == 422
        assert c.get("/substitutes").status_code == 422
        assert c.get("/substitutes?exercise=squat&limit=21").status_code == 422
        assert c.get("/substitutes", params=[("exercise", "squat")] + [("equipment", "x")] * 31).status_code == 422
        assert c.get("/substitutes", params={"exercise": "squat", "equipment": "x" * 41}).status_code == 422


def test_exercise_is_found_by_pose_ml_name_or_catalog_id():
    store = FakeStore()
    with client(store) as c:
        assert c.get("/exercises/squat").json() == {"id": "0413", "name": "dumbbell squat"}
        assert c.get("/exercises/0413").status_code == 200
        unknown = c.get("/exercises/9999")
        assert unknown.status_code == 404 and "squat" in unknown.json()["detail"]
        assert c.get("/exercises/Squat;DROP").status_code == 422
        assert c.get("/exercises/..%2F..%2Fetc").status_code in (404, 422)
    assert store.calls == [("exercise", "squat"), ("exercise", "0413"), ("exercise", "9999")]


# --- El servicio entero contra el Postgres y el Redis reales: de un evento en el stream a la API. ---

@pytest.mark.skipif(not (os.environ.get("PGHOST") and os.environ.get("REDIS_URL")), reason="sin PGHOST o REDIS_URL")
def test_rep_published_by_pose_ml_reaches_the_api(monkeypatch):
    import psycopg
    import redis

    schema, stream, session = f"test_{uuid.uuid4().hex[:12]}", f"test:coach:{uuid.uuid4().hex}", uuid.uuid4().hex
    monkeypatch.setenv("PGOPTIONS", f"-c search_path={schema},public")  # tabla propia del test, catálogo a la vista
    monkeypatch.setenv("REPS_STREAM", stream)
    r = redis.from_url(os.environ["REDIS_URL"], password=os.environ.get("REDIS_PASSWORD"))
    with psycopg.connect(autocommit=True, options="") as admin:
        admin.execute(f'CREATE SCHEMA "{schema}"')
        try:
            event = {"session_id": session, "ts": "2026-12-03T12:00:03+00:00", "exercise": "squat",
                     "label": "Sentadilla", "n": 1, "valid": True, "faults": [], "duration_s": 2.0,
                     "stats": {"primary": [90.0, 170.0]}}
            r.xadd(stream, {"data": json.dumps(event)})
            with TestClient(create_app(), base_url="http://localhost",
                            backend_options={"loop_factory": asyncio.SelectorEventLoop}) as c:
                for _ in range(100):
                    if (got := c.get(f"/sessions/{session}")).status_code == 200:
                        break
                    asyncio.run(asyncio.sleep(0.05))
                assert got.json()["sets"][0]["reps"][0]["rom"] == 80.0
                assert c.get("/health").json() == {"status": "ok"}
                assert c.get("/substitutes?exercise=pushup&limit=1").json()["substitutes"][0]["name"]
        finally:
            r.delete(stream)
            r.close()
            admin.execute(f'DROP SCHEMA "{schema}" CASCADE')
