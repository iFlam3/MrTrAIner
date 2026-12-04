"""API completa con un estimador falso (sin MediaPipe ni cámara) y un publicador en memoria."""

import itertools

import numpy as np
import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse
from starlette.websockets import WebSocketDisconnect

from figures import figure
from pose_ml.app import create_app

FRAME = b"\xff\xd8 jpeg"  # el estimador falso no lo lee


class FakeEstimator:
    """Devuelve las poses de un guion en orden. Una excepción simula un frame ilegible."""

    def __init__(self, script):
        self.script, self.closed = iter(script), False

    def detect(self, frame):
        item = next(self.script)
        if isinstance(item, Exception):
            raise item
        return item

    def close(self):
        self.closed = True


class Recorder:
    def __init__(self):
        self.events = []

    async def publish(self, event):
        self.events.append(event)


def make(script=(), **kw):
    estimators, recorder = [], Recorder()

    def factory():
        estimators.append(FakeEstimator(script))
        return estimators[-1]

    app = create_app(estimator_factory=factory, publisher=recorder, allowed_hosts=["testserver"],
                     clock=itertools.count(0, 0.1).__next__, **kw)
    return TestClient(app), recorder, estimators


def squat():
    depths = [*np.linspace(0, 85, 10), *np.linspace(85, 0, 10)[1:]]
    return [figure(thigh=d, shin=d / 4, torso=d / 2) for d in depths]


def test_health():
    client, _, _ = make()
    assert client.get("/health").json() == {"status": "ok"}


def test_unknown_host_header_is_refused():  # DNS rebinding: otra web resolviendo a 127.0.0.1
    client, _, _ = make()
    assert client.get("/health", headers={"host": "evil.example"}).status_code == 400
    with pytest.raises(WebSocketDenialResponse) as denied:
        with client.websocket_connect("/ws", headers={"host": "evil.example"}):
            pass
    assert denied.value.status_code == 400


def test_index_serves_the_webcam_client():
    client, _, _ = make()
    page = client.get("/")
    assert page.headers["content-type"].startswith("text/html") and "getUserMedia" in page.text


def test_session_starts_with_hello_listing_the_exercises():
    client, _, _ = make()
    with client.websocket_connect("/ws") as ws:
        hello = ws.receive_json()
    assert hello["type"] == "hello" and len(hello["session_id"]) == 32
    assert hello["exercises"]["squat"] == "Sentadilla"


def test_frame_returns_landmarks_angles_and_counts():
    client, _, _ = make([figure()])
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_bytes(FRAME)
        msg = ws.receive_json()
    assert msg["type"] == "frame" and len(msg["landmarks"]) == 33 and len(msg["landmarks"][0]) == 3
    assert msg["angles"]["knee_l"] == pytest.approx(180, abs=0.5)
    assert (msg["exercise"], msg["reps"], msg["rep"]) == (None, {}, None)
    assert msg["ms"] >= 0


def test_frame_without_a_person_is_empty():
    client, _, _ = make([None])
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_bytes(FRAME)
        msg = ws.receive_json()
    assert (msg["landmarks"], msg["angles"]) == (None, {})


def test_each_completed_rep_is_sent_to_the_client_and_published_once():
    frames = squat() + squat()
    client, recorder, _ = make(frames)
    with client.websocket_connect("/ws") as ws:
        session_id = ws.receive_json()["session_id"]
        reps = []
        for _ in frames:
            ws.send_bytes(FRAME)
            if (msg := ws.receive_json())["rep"]:
                reps.append(msg["rep"])
    assert [(r["exercise"], r["n"], r["valid"]) for r in reps] == [("squat", 1, True), ("squat", 2, True)]
    assert "stats" not in reps[0] and reps[0]["rom"][0] < 100
    assert msg["exercise"] == "squat" and msg["reps"] == {"squat": 2}
    assert [(e["session_id"], e["exercise"], e["n"]) for e in recorder.events] == [(session_id, "squat", 1),
                                                                                (session_id, "squat", 2)]
    assert {"stats", "ts", "faults", "duration_s"} <= recorder.events[0].keys()


def test_unreadable_frame_returns_an_error_and_the_session_continues():
    client, _, _ = make([ValueError("frame ilegible"), figure()])
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_bytes(b"basura")
        assert ws.receive_json() == {"type": "error", "detail": "frame ilegible"}
        ws.send_bytes(FRAME)
        assert ws.receive_json()["type"] == "frame"


def test_text_message_returns_an_error():
    client, _, _ = make()
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_text("hola")
        assert ws.receive_json()["type"] == "error"


def test_foreign_origin_is_rejected():  # otra web abierta en el navegador no puede usar la cámara del usuario
    client, _, _ = make()
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect("/ws", headers={"origin": "http://evil.example"}):
            pass
    assert closed.value.code == 1008


@pytest.mark.parametrize("origin", ["http://testserver", "http://localhost:8501"])
def test_same_origin_and_the_frontend_origin_are_accepted(origin):
    client, _, _ = make()
    with client.websocket_connect("/ws", headers={"origin": origin}) as ws:
        assert ws.receive_json()["type"] == "hello"


def test_sessions_beyond_the_limit_are_turned_away_with_a_reason():
    client, _, estimators = make(max_sessions=1)
    with client.websocket_connect("/ws") as first:
        first.receive_json()
        with client.websocket_connect("/ws") as second, pytest.raises(WebSocketDisconnect) as closed:
            second.receive_json()
    assert closed.value.code == 1013 and closed.value.reason  # el navegador puede mostrar el motivo
    assert len(estimators) == 1  # el rechazado no llega a cargar un modelo


def test_idle_session_is_closed_to_free_its_slot():
    client, _, _ = make(idle_seconds=0.05)
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
    assert closed.value.code == 1000 and "inactiv" in closed.value.reason


def test_estimator_is_released_when_the_client_leaves():
    client, _, estimators = make()
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
    assert estimators[0].closed


def test_unexpected_server_error_closes_the_session_with_a_reason():
    def broken():
        raise OSError("libEGL.so.1: cannot open shared object file")  # lo que pasó en el contenedor sin libegl1

    app = create_app(estimator_factory=broken, publisher=Recorder(), allowed_hosts=["testserver"])
    with TestClient(app).websocket_connect("/ws") as ws, pytest.raises(WebSocketDisconnect) as closed:
        ws.receive_json()
    assert closed.value.code == 1011 and closed.value.reason and "libEGL" not in closed.value.reason
