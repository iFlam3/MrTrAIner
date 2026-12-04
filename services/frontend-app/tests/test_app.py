"""La página entera con AppTest: workout-coach y MinIO de mentira; la cámara se simula con su estado
(at.session_state["camera"]), que es lo que el componente manda a Python."""

import base64
import io
from pathlib import Path

import pytest
import streamlit as st
from PIL import Image
from streamlit.testing.v1 import AppTest

from frontend_app import clients
from frontend_app.coach import CoachError
from frontend_app.media import MediaError
from frontend_app.text import escape
from test_series import rep, set_of

APP = str(Path(__file__).parents[1] / "src" / "frontend_app" / "app.py")
SID = "ab" * 16
ATTRIBUTION = "© Gym visual — https://gymvisual.com/"


def exercise(id_, name, equipment="dumbbell"):
    return {"id": id_, "name": name, "target": "glutes", "equipment": equipment, "movement": "squat",
            "steps_es": ["Ponte de pie [aquí](http://evil)", "Baja hasta la paralela"],
            "gif_key": f"videos/{id_}-abcdefg.gif", "attribution": ATTRIBUTION}


REFERENCES = {"squat": exercise("0413", "dumbbell squat"), "curl": exercise("0294", "dumbbell biceps curl")}


class FakeCoach:
    def __init__(self, session=None, down=False):
        self.data, self.down, self.calls = session, down, []

    def _call(self, *call):
        self.calls.append(call)
        if self.down:
            raise CoachError("workout-coach no responde: conexión rechazada")

    def exercise(self, name):
        self._call("exercise", name)
        return REFERENCES[name]

    def substitutes(self, exercise_id, equipment, limit=3):
        self._call("substitutes", exercise_id, equipment)
        return [exercise("0291", "dumbbell goblet squat") | {"same_movement": True, "distance": 0.04}]

    def session(self, session_id):
        self._call("session", session_id)
        return self.data


class FakeMedia:
    def __init__(self, broken=False):
        self.broken = broken

    def gif(self, key):
        if self.broken:
            raise MediaError(f"MinIO no da el GIF {key}")
        buf = io.BytesIO()
        Image.new("RGB", (4, 4), "white").save(buf, "GIF")
        return buf.getvalue()


class FakeEvidence:
    def __init__(self, broken=False):
        self.broken, self.saved, self.deleted = broken, [], []

    def save(self, session_id, exercise, n, jpeg):
        if self.broken:
            raise MediaError("MinIO no guarda la foto: conexión rechazada")
        self.saved.append((session_id, exercise, n))
        return f"{session_id}/{exercise}-{n:03d}.jpg"

    def delete(self, session_id):
        self.deleted.append(session_id)
        return len(self.saved)


def jpeg_shot(session_id=SID, n=2):
    buf = io.BytesIO()
    Image.new("RGB", (16, 4), "gray").save(buf, "JPEG")
    return {"session_id": session_id, "exercise": "squat", "n": n, "jpeg": base64.b64encode(buf.getvalue()).decode()}


@pytest.fixture
def page(monkeypatch):
    def run(coach=None, media=None, camera=None, evidence=None, consent=False) -> AppTest:
        st.cache_data.clear()
        monkeypatch.setattr(clients, "coach", lambda: coach or FakeCoach())
        monkeypatch.setattr(clients, "media", lambda: media or FakeMedia())
        monkeypatch.setattr(clients, "evidence", lambda: evidence or FakeEvidence())
        at = AppTest.from_file(APP, default_timeout=30)
        if camera:
            at.session_state["camera"] = camera
        if consent:
            at.session_state["evidence"] = True  # el interruptor de las fotos
        return at.run()

    return run


def text(at: AppTest) -> str:
    parts = [e.value for kind in ("title", "subheader", "markdown", "caption", "info", "warning", "toast") for e in at.get(kind)]
    parts += [f"{m.label}: {m.value}" for m in at.metric] + [e.label for e in at.expander]
    return "\n".join(map(str, parts))


def fatigued_set():
    s = set_of(rep(1), rep(2, faults=["Baja más: lleva los muslos al menos a la paralela"]), rep(3), rep(4), rep(5),
               rep(6, duration=2.6), rep(7, duration=2.7), fatigue_from=6)
    return s | {"fatigue": ["Repeticiones un 33% más lentas que al empezar la serie"]}


def test_before_the_camera_starts_it_teaches_the_squat(page):
    at = page()
    assert not at.exception
    shown = text(at)
    assert "dumbbell squat" in shown and escape(ATTRIBUTION) in shown  # el GIF, con su atribución
    assert escape("Ponte de pie [aquí](http://evil)") in shown  # los pasos del catálogo, como texto
    assert len(at.get("image")) == 2 and "Pulsa Empezar" in shown  # GIF de la referencia y de su alternativa


def test_reference_follows_the_exercise_the_camera_detects(page):
    coach = FakeCoach()
    at = page(coach, camera={"exercise": "curl", "live": True})
    assert ("exercise", "curl") in coach.calls and at.segmented_control[0].value == "curl"
    assert "dumbbell biceps curl" in text(at)


def test_unknown_exercise_from_the_browser_is_ignored(page):
    coach = FakeCoach()
    page(coach, camera={"exercise": "../admin"})
    assert [c for c in coach.calls if c[0] == "exercise"] == [("exercise", "squat")]


def test_alternatives_use_the_equipment_chosen(page):
    coach = FakeCoach()
    at = page(coach)
    assert ("substitutes", "0413", ["body weight", "dumbbell"]) in coach.calls
    assert "dumbbell goblet squat · Mancuernas" in text(at)
    at.multiselect[0].set_value(["barbell"]).run()
    assert ("substitutes", "0413", ["barbell"]) in coach.calls


def test_set_shows_its_reps_fatigue_and_faults(page):
    at = page(FakeCoach(session={"session_id": SID, "sets": [fatigued_set()]}), camera={"session_id": SID})
    assert not at.exception
    shown = text(at)
    assert "Sentadilla · serie 2" in shown and "Repeticiones: 7" in shown and "Con buena técnica: 6" in shown
    assert "Fatiga desde la repetición 6" in at.warning[0].value and "33% más lentas" in at.warning[0].value
    assert "repetición 2" in shown and "Baja más" in shown
    assert len(at.get("vega_lite_chart")) == 2


def test_session_without_reps_asks_for_the_first_one(page):
    at = page(FakeCoach(session=None), camera={"session_id": SID, "live": True})
    assert "Haz la primera repetición" in text(at)


def test_coach_down_is_said_and_the_page_stays_up(page):
    at = page(FakeCoach(down=True), camera={"session_id": SID, "live": True})
    assert not at.exception
    assert "workout-coach no responde" in text(at)


def test_session_id_from_the_browser_is_checked(page):
    coach = FakeCoach()
    at = page(coach, camera={"session_id": "../../health"})
    assert not at.exception and not [c for c in coach.calls if c[0] == "session"]


def test_missing_gif_keeps_the_steps(page):
    at = page(media=FakeMedia(broken=True))
    shown = text(at)
    assert "GIF no disponible" in shown and "Baja hasta la paralela" in shown and not at.get("image")


def captions(at: AppTest) -> list[str]:
    return [c for img in at.get("image") for c in img.captions]


def test_photos_are_not_kept_without_consent(page):
    evidence = FakeEvidence()
    at = page(FakeCoach(session={"session_id": SID, "sets": [fatigued_set()]}),
              camera={"session_id": SID, "evidence": jpeg_shot()}, evidence=evidence)
    assert not at.exception and evidence.saved == [] and "Repetición 2" not in captions(at)
    assert not at.toggle[0].value


def test_photo_of_a_faulty_rep_is_kept_and_shown_with_consent(page):
    evidence = FakeEvidence()
    at = page(FakeCoach(session={"session_id": SID, "sets": [fatigued_set()]}),
              camera={"session_id": SID, "evidence": jpeg_shot()}, evidence=evidence, consent=True)
    assert not at.exception and evidence.saved == [(SID, "squat", 2)]
    assert "Repetición 2" in captions(at)


def test_photo_for_another_session_is_dropped(page):
    evidence = FakeEvidence()
    page(camera={"session_id": SID, "evidence": jpeg_shot(session_id="cd" * 16)}, evidence=evidence, consent=True)
    assert evidence.saved == []


def test_photos_of_every_camera_session_can_be_deleted(page):
    evidence, earlier = FakeEvidence(), "cd" * 16
    at = page(FakeCoach(session={"session_id": earlier, "sets": [fatigued_set()]}),
              camera={"session_id": earlier, "evidence": jpeg_shot(session_id=earlier)}, evidence=evidence, consent=True)
    # Parar y Empezar: pose-ml da otro id de sesión, y la foto de antes también es tuya
    at.session_state["camera"] = {"session_id": SID, "evidence": jpeg_shot(n=3)}
    at.run()
    at.session_state["camera"] = {"session_id": SID}  # la foto llega una vez: el disparo dura una ejecución
    next(b for b in at.button if b.label.startswith("Borrar")).click().run()
    assert sorted(evidence.deleted) == sorted([earlier, SID]) and not at.button


def test_storage_down_loses_the_photo_not_the_page(page):
    at = page(camera={"session_id": SID, "evidence": jpeg_shot()}, evidence=FakeEvidence(broken=True), consent=True)
    assert not at.exception and "MinIO no guarda la foto" in text(at)


def test_only_the_last_three_photos_are_shown(page, monkeypatch):
    faulty = set_of(*(rep(n, faults=["Baja más"]) for n in range(1, 6)))
    jpeg = base64.b64decode(jpeg_shot()["jpeg"])
    at = AppTest.from_file(APP, default_timeout=30)
    monkeypatch.setattr(clients, "coach", lambda: FakeCoach(session={"session_id": SID, "sets": [faulty]}))
    monkeypatch.setattr(clients, "media", lambda: FakeMedia())
    monkeypatch.setattr(clients, "evidence", lambda: FakeEvidence())
    at.session_state["camera"] = {"session_id": SID}
    at.session_state["photos"] = {(SID, "squat", n): jpeg for n in range(1, 6)}
    at.run()
    assert [c for c in captions(at) if c.startswith("Repetición")] == ["Repetición 3", "Repetición 4", "Repetición 5"]


def test_earlier_sets_of_the_session_are_listed(page):
    first = set_of(rep(1), rep(2)) | {"set_no": 1}
    at = page(FakeCoach(session={"session_id": SID, "sets": [first, fatigued_set()]}), camera={"session_id": SID})
    table = at.dataframe[0].value
    assert not at.exception and list(table["Serie"]) == [1, 2] and list(table["Fatiga desde"].fillna(0)) == [0, 6]
