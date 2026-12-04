import os
import socket

import pytest

from frontend_app.coach import Coach, CoachError

SID = "ab" * 16
SESSION = {"session_id": SID, "sets": [{"exercise": "squat", "set_no": 1, "count": 1, "reps": []}]}


def test_session_is_returned_with_its_sets(coach_stub):
    coach_stub.routes[f"/sessions/{SID}"] = (200, SESSION)
    assert Coach(coach_stub.url).session(SID) == SESSION


def test_session_without_reps_yet_is_none(coach_stub):
    assert Coach(coach_stub.url).session(SID) is None


@pytest.mark.parametrize("bad", ["../health", "AB" * 16, "ab" * 15, f"{SID}/x", ""])
def test_session_id_from_the_browser_is_checked_before_the_request(coach_stub, bad):
    with pytest.raises(ValueError):
        Coach(coach_stub.url).session(bad)
    assert coach_stub.seen == []


def test_exercise_reference_is_fetched_by_pose_ml_name(coach_stub):
    coach_stub.routes["/exercises/squat"] = (200, {"id": "0413", "name": "dumbbell squat"})
    assert Coach(coach_stub.url).exercise("squat")["id"] == "0413"


@pytest.mark.parametrize("bad", ["Squat", "squat/../x", "", "12345"])
def test_exercise_name_is_checked_before_the_request(coach_stub, bad):
    with pytest.raises(ValueError):
        Coach(coach_stub.url).exercise(bad)
    assert coach_stub.seen == []


def test_substitutes_ask_for_each_piece_of_equipment(coach_stub):
    coach_stub.routes["/substitutes"] = (200, {"exercise": "0413", "substitutes": [{"id": "0291"}]})
    found = Coach(coach_stub.url).substitutes("0413", ["dumbbell", "body weight"], limit=3)
    assert found == [{"id": "0291"}]
    assert coach_stub.seen == ["/substitutes?exercise=0413&equipment=dumbbell&equipment=body+weight&limit=3"]


def test_coach_error_answer_is_a_coach_error(coach_stub):
    coach_stub.routes["/exercises/squat"] = (503, {"detail": "Postgres no responde: prueba en unos segundos"})
    with pytest.raises(CoachError, match="503"):
        Coach(coach_stub.url).exercise("squat")


def test_coach_down_is_a_coach_error():
    with socket.socket() as s:  # un puerto libre: nadie escucha
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with pytest.raises(CoachError, match="no responde"):
        Coach(f"http://127.0.0.1:{port}").exercise("squat")


# --- Contra el workout-coach de docker compose. ---

@pytest.mark.skipif(not os.environ.get("COACH_URL"), reason="sin COACH_URL")
def test_real_coach_shows_the_squat_and_its_alternatives():
    coach = Coach(os.environ["COACH_URL"])
    squat = coach.exercise("squat")
    assert (squat["id"], squat["gif_key"][:7], squat["attribution"][:11]) == ("0413", "videos/", "© Gym visua")
    found = coach.substitutes(squat["id"], ["body weight"], limit=3)
    assert len(found) == 3 and {s["equipment"] for s in found} == {"body weight"}
    assert found[0]["same_movement"] is True
