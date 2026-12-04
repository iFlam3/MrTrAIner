"""Publicador contra un Redis real (el de docker compose). Sin REDIS_URL se salta."""

import asyncio
import json
import os
import uuid

import pytest

from pose_ml.app import RedisPublisher

URL = os.environ.get("REDIS_URL")
pytestmark = pytest.mark.skipif(not URL, reason="sin REDIS_URL")


def test_rep_event_lands_in_the_stream_as_json():
    import redis

    stream = f"test:pose-ml:{uuid.uuid4().hex}"
    event = {"session_id": "abc", "exercise": "squat", "n": 1, "faults": ["Baja más"]}
    asyncio.run(RedisPublisher(URL, stream).publish(event))
    r = redis.from_url(URL)
    try:
        ((_, fields),) = r.xrange(stream)
        assert json.loads(fields[b"data"]) == event
    finally:
        r.delete(stream)


def test_password_can_come_apart_from_the_url():  # una contraseña con @, / o : rompería la URL
    from urllib.parse import urlsplit

    parts = urlsplit(URL)
    if not parts.password:
        pytest.skip("este Redis no tiene contraseña")
    bare = parts._replace(netloc=f"{parts.hostname}:{parts.port or 6379}").geturl()
    stream = f"test:pose-ml:{uuid.uuid4().hex}"
    asyncio.run(RedisPublisher(bare, stream, password=parts.password).publish({"n": 1}))
    import redis

    r = redis.from_url(URL)
    try:
        assert r.xlen(stream) == 1
    finally:
        r.delete(stream)


def test_unreachable_redis_does_not_break_the_session(caplog):
    asyncio.run(RedisPublisher("redis://127.0.0.1:1/0", "x").publish({"n": 1}))  # puerto cerrado
    assert "no publicada" in caplog.text
