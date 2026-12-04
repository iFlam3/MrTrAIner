import numpy as np
import pytest

from pose_ml.exercises import Pattern
from pose_ml.reps import RepCounter

KNEE = Pattern(name="knee", label="Rodilla", joint="knee", rest="extended", low=120, high=155,
               gate=lambda f: f.get("ok", True), rules=())
ELBOW_UP = Pattern(name="press", label="Press", joint="elbow", rest="flexed", low=110, high=150,
                   gate=lambda f: True, rules=())


def cycle(start, turn, n=10):
    """Una repetición: de start a turn y vuelta, n frames por tramo."""
    way = list(np.linspace(start, turn, n))
    return way + way[-2::-1]


def run(pattern, angles, joint="knee", dt=0.1, gate=None):
    counter, reps = RepCounter(pattern), []
    for i, a in enumerate(angles):
        f = {f"{joint}_l": a, f"{joint}_r": a} | ({"ok": gate[i]} if gate else {})
        if rep := counter.update(f, i * dt):
            reps.append(rep)
    return reps


def test_counts_each_full_cycle():
    reps = run(KNEE, [170] * 3 + cycle(170, 90) * 3)
    assert [r["n"] for r in reps] == [1, 2, 3]


def test_noise_near_the_top_is_not_a_rep():
    assert run(KNEE, [170, 150, 168, 140, 171, 145, 170]) == []


def test_partial_movement_that_never_reaches_the_bottom_is_not_a_rep():
    assert run(KNEE, cycle(170, 130) * 2) == []


def test_half_rep_before_reaching_the_start_position_is_ignored():
    assert len(run(KNEE, [90, 110, 140, 170] + cycle(170, 90))) == 1


def test_rep_spans_from_leaving_the_top_to_returning_and_keeps_the_top_extension():
    (rep,) = run(KNEE, [175, 170, 100, 80, 100, 170], dt=0.5)
    assert rep["duration_s"] == pytest.approx(2.0)  # sale de arriba en t=0.5, vuelve en t=2.5
    assert rep["stats"]["primary"] == pytest.approx([80, 175])  # la extensión de arriba cuenta para la técnica


def test_primary_angle_uses_the_side_furthest_into_the_movement():
    counter = RepCounter(KNEE)
    for i, (left, right) in enumerate([(170, 170), (170, 100), (170, 170)]):
        rep = counter.update({"knee_l": left, "knee_r": right}, i * 0.5)
    assert rep["stats"]["primary"] == pytest.approx([100, 170])


def test_rest_flexed_pattern_counts_extend_and_return():
    reps = run(ELBOW_UP, [90] + cycle(90, 170) * 2, joint="elbow")
    assert [r["n"] for r in reps] == [1, 2]
    assert reps[0]["stats"]["primary"] == pytest.approx([90, 170])


def test_rep_is_discarded_when_the_posture_gate_mostly_fails():
    angles = [170] + cycle(170, 90)
    assert run(KNEE, angles, gate=[True] + [False] * (len(angles) - 1)) == []


def test_rep_counts_when_the_posture_holds_for_most_of_it():
    """Los frames de transición (aún de pie al empezar una zancada) no tienen la postura: decide la mayoría."""
    angles = [170] + cycle(170, 90)
    holds = [i % 5 != 0 for i in range(len(angles))]  # 1 de cada 5 sin la postura
    late = [False] * 9 + [True] * (len(angles) - 9)  # la postura llega tarde: 10 de los 17 frames de la rep
    assert len(run(KNEE, angles, gate=holds)) == 1
    assert len(run(KNEE, angles, gate=late)) == 1


def test_too_fast_flicker_is_not_a_rep():
    assert run(KNEE, [170] + cycle(170, 90, n=3), dt=0.02) == []


def test_frames_without_the_joint_are_skipped():
    counter = RepCounter(KNEE)
    assert counter.update({"elbow_l": 90}, 0.0) is None
    assert counter.count == 0
