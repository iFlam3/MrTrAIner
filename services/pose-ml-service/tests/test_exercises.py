"""Patrones reales sobre el muñeco de palos: identificación por postura, conteo y técnica."""

import numpy as np

from figures import figure
from pose_ml.geometry import features
from pose_ml.session import Session


def rep(n=10, **params):
    """Frames de una repetición: cada parámetro (inicio, giro) va y vuelve; los escalares quedan fijos."""
    frames = []
    for s in [*np.linspace(0, 1, n), *np.linspace(1, 0, n)[1:]]:
        kw = {k: v[0] + (v[1] - v[0]) * s if isinstance(v, tuple) else v for k, v in params.items()}
        frames.append(features(figure(**kw)))
    return frames


def play(session, *reps, dt=0.1):
    done, t = [], 0.0
    for frames in reps:
        for f in frames:
            done += session.update(f, t)
            t += dt
    return done


SQUAT = dict(thigh=(0, 85), shin=(0, 21), torso=(0, 40))
PUSHUP = dict(lying=True, arm=90, elbow=(170, 70))
CURL = dict(elbow=(170, 40))
PRESS = dict(arm=(90, 180), elbow=(90, 175))
LUNGE = dict(lunge=True, thigh=(0, 80), shin=(0, 15), torso=(0, 10))


def test_each_pattern_is_identified_counted_and_valid_with_good_form():
    for name, params in [("squat", SQUAT), ("pushup", PUSHUP), ("curl", CURL), ("press", PRESS), ("lunge", LUNGE)]:
        session = Session()
        reps = play(session, rep(**params), rep(**params))
        assert [(r["exercise"], r["n"], r["valid"]) for r in reps] == [(name, 1, True), (name, 2, True)], name
        assert session.exercise == name


def test_switching_exercise_switches_the_active_one_and_keeps_counts():
    session = Session()
    play(session, rep(**SQUAT), rep(**SQUAT), rep(**CURL))
    assert session.exercise == "curl"
    assert session.counts == {"squat": 2, "curl": 1}


def test_shallow_squat_is_a_rep_with_a_depth_fault():
    (r,) = play(Session(), rep(thigh=(0, 50), shin=(0, 12), torso=(0, 25)))
    assert r["exercise"] == "squat" and not r["valid"]
    assert any("Baja más" in fault for fault in r["faults"])


def test_squat_with_excessive_forward_lean_is_flagged():
    (r,) = play(Session(), rep(thigh=(0, 85), shin=(0, 21), torso=(0, 65)))
    assert r["exercise"] == "squat" and any("torso" in fault for fault in r["faults"])


def test_pushup_with_hips_out_of_line_is_flagged():
    (r,) = play(Session(), rep(lying=True, arm=90, elbow=(170, 70), torso=30))
    assert r["exercise"] == "pushup" and any("cadera" in fault for fault in r["faults"])


def test_curl_with_elbow_drifting_forward_is_flagged():
    (r,) = play(Session(), rep(arm=(0, 45), elbow=(170, 40)))
    assert r["exercise"] == "curl" and any("codo" in fault.lower() for fault in r["faults"])


def test_press_without_lockout_is_flagged():
    (r,) = play(Session(), rep(arm=(90, 170), elbow=(90, 155)))
    assert r["exercise"] == "press" and any("Extiende" in fault for fault in r["faults"])


def test_lunge_with_torso_leaning_forward_is_flagged():
    (r,) = play(Session(), rep(lunge=True, thigh=(0, 80), shin=(0, 15), torso=(0, 40)))
    assert r["exercise"] == "lunge" and any("torso" in fault for fault in r["faults"])


def test_upper_body_only_view_still_counts_curls():
    legs_and_hips = (23, 24, 25, 26, 27, 28, 29, 30, 31, 32)
    frames = [features(figure(elbow=e, hidden=legs_and_hips)) for e in [170, *np.linspace(170, 40, 10), *np.linspace(40, 170, 10)]]
    session = Session()
    assert [r["exercise"] for r in play(session, frames)] == ["curl"]


def test_pushup_filmed_from_above_still_counts():
    """Medido en los GIFs del dataset: con la cámara alta, el tronco sale a ~55° de la vertical y el brazo arriba
    a ~145°. Cuenta, y el bloqueo incompleto sale como error técnico, no como repetición perdida."""
    frames = [f | {"back": 55.0} for f in rep(lying=True, arm=90, elbow=(145, 70))]
    reps = play(Session(), frames, frames)
    assert [r["exercise"] for r in reps] == ["pushup", "pushup"]
    assert all("Extiende los brazos por completo arriba" in r["faults"] for r in reps)


def test_press_short_of_lockout_counts_with_a_fault():
    (r,) = play(Session(), rep(arm=(90, 180), elbow=(90, 147)))
    assert r["exercise"] == "press" and any("Extiende" in fault for fault in r["faults"])


def test_full_curl_measured_at_65_degrees_is_valid():
    """En 2D, un curl completo (~45° reales) se midió entre 54° y 61° en los GIFs: 65° sigue siendo completo."""
    (r,) = play(Session(), rep(elbow=(170, 65)))
    assert r["exercise"] == "curl" and r["valid"], r["faults"]


def test_half_curl_is_still_flagged():
    (r,) = play(Session(), rep(elbow=(170, 75)))
    assert r["exercise"] == "curl" and any("Sube más" in fault for fault in r["faults"])
