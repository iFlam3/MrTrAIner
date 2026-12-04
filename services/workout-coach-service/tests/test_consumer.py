import asyncio
import json
import os
import uuid

import pytest
from pydantic import ValidationError

from workout_coach.consumer import Consumer, RepEvent

# Tal cual lo publica pose-ml (pose_ml/app.py): session_id, ts, clasificación y rango de cada ángulo.
EVENT = {"session_id": "a" * 32, "ts": "2026-12-03T12:00:03.120+00:00", "exercise": "squat", "label": "Sentadilla",
         "n": 1, "valid": False, "faults": ["Baja más"], "duration_s": 2.1,
         "stats": {"primary": [95.2, 171.0], "back": [4.0, 31.5], "knee_l": [95.2, 171.0]}}


def test_event_from_pose_ml_parses():
    e = RepEvent.model_validate_json(json.dumps(EVENT))
    assert (e.exercise, e.n, e.valid, e.stats["primary"]) == ("squat", 1, False, (95.2, 171.0))
    assert e.ts.utcoffset() is not None


@pytest.mark.parametrize("change", [
    {"session_id": "../../etc/passwd"},
    {"n": 0},
    {"duration_s": 0},
    {"ts": "2026-12-03T12:00:03"},           # sin zona horaria
    {"stats": {"back": [4.0, 31.5]}},        # sin el ángulo principal
    {"stats": {"primary": [120.0, 120.0]}},  # sin recorrido no hay repetición
    {"exercise": "Squat; DROP TABLE rep"},
])
def test_malformed_event_is_rejected(change):
    with pytest.raises(ValidationError):
        RepEvent.model_validate_json(json.dumps(EVENT | change))


# --- Contra el Redis real de docker compose. Sin REDIS_URL se salta. ---

STREAM = "test:coach:{}"


@pytest.fixture
async def redis_stream():
    """Cliente de Redis y un stream propio del test, que se borra al acabar."""
    if not os.environ.get("REDIS_URL"):
        pytest.skip("sin REDIS_URL: hace falta el Redis de docker compose")
    import redis.asyncio as redis

    r = redis.from_url(os.environ["REDIS_URL"], password=os.environ.get("REDIS_PASSWORD"), decode_responses=True)
    stream = STREAM.format(uuid.uuid4().hex)
    try:
        yield r, stream
    finally:
        await r.delete(stream)
        await r.aclose()


def recorder(fail=lambda e: None):
    """Handler que apunta lo que procesa; `fail` puede lanzar para simular errores."""
    seen = []

    async def handle(e: RepEvent):
        fail(e)
        seen.append(e.n)

    return seen, handle


async def started(redis_stream, handle, **kw) -> Consumer:
    r, stream = redis_stream
    c = Consumer(r, handle, stream=stream, group="coach", name="c1", retry_s=0.01, **kw)
    await c.setup()
    return c


async def publish(redis_stream, event: dict = EVENT, raw: str | None = None) -> None:
    r, stream = redis_stream
    await r.xadd(stream, {"data": json.dumps(event) if raw is None else raw})


async def drain(c: Consumer, done) -> None:
    """Procesa lotes hasta que `done()` se cumple (5 s como mucho: un fallo no debe colgar la suite)."""
    async with asyncio.timeout(5):
        while not done():
            await c.step()


async def pending(redis_stream) -> int:
    r, stream = redis_stream
    return (await r.xpending(stream, "coach"))["pending"]


@pytest.mark.anyio
async def test_rep_is_handled_then_acked(redis_stream):
    seen, handle = recorder()
    c = await started(redis_stream, handle)
    await publish(redis_stream)
    await drain(c, lambda: seen)
    assert seen == [1]
    assert await pending(redis_stream) == 0


@pytest.mark.anyio
async def test_broken_message_is_dropped_without_blocking_the_next(redis_stream):
    seen, handle = recorder()
    c = await started(redis_stream, handle)
    r, stream = redis_stream
    await r.xadd(stream, {"otro": "campo"})
    await publish(redis_stream, raw="{no es json")
    await publish(redis_stream, EVENT | {"n": 0})
    await publish(redis_stream, EVENT | {"n": 2})
    await drain(c, lambda: seen)
    assert seen == [2]
    assert await pending(redis_stream) == 0


@pytest.mark.anyio
async def test_rep_that_fails_for_a_bug_is_dropped(redis_stream):
    def bug(e):
        if e.n == 1:
            raise ValueError("bug")

    seen, handle = recorder(bug)
    c = await started(redis_stream, handle)
    await publish(redis_stream)
    await publish(redis_stream, EVENT | {"n": 2})
    await drain(c, lambda: seen)
    assert seen == [2]
    assert await pending(redis_stream) == 0


@pytest.mark.anyio
async def test_rep_left_unacked_by_a_crash_is_handled_on_restart(redis_stream):
    def down(e):
        raise OSError("Postgres caído")

    _, crash = recorder(down)
    first = await started(redis_stream, crash)
    await publish(redis_stream)
    with pytest.raises(OSError):
        await drain(first, lambda: False)
    assert await pending(redis_stream) == 1
    seen, handle = recorder()
    second = await started(redis_stream, handle)  # mismo nombre de consumidor: hereda sus pendientes
    await drain(second, lambda: seen)
    assert seen == [1]
    assert await pending(redis_stream) == 0


@pytest.mark.anyio
async def test_run_keeps_retrying_while_the_database_is_down(redis_stream):
    calls = []

    def flaky(e):
        calls.append(e.n)
        if len(calls) < 3:
            raise OSError("Postgres caído")

    _, handle = recorder(flaky)
    c = await started(redis_stream, handle, block_ms=50)
    task = asyncio.create_task(c.run())
    await publish(redis_stream)
    try:
        async with asyncio.timeout(5):
            while len(calls) < 3 or await pending(redis_stream):
                await asyncio.sleep(0.02)
    finally:
        task.cancel()
    assert calls == [1, 1, 1]
    assert c.error is None  # recuperado: /health vuelve a 200


@pytest.mark.anyio
async def test_run_reports_the_failure_while_redis_is_unreachable():
    import redis.asyncio as redis

    nowhere = redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2)
    seen, handle = recorder()
    c = Consumer(nowhere, handle, stream="s", group="g", name="c1", retry_s=0.01)
    task = asyncio.create_task(c.run())
    try:
        async with asyncio.timeout(5):
            while c.error is None:
                await asyncio.sleep(0.02)
    finally:
        task.cancel()
        await nowhere.aclose()
    assert "Redis" in c.error
