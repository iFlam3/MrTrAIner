from datetime import UTC, datetime, timedelta

from workout_coach.fatigue import Rep, fatigue, set_number

T0 = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def steady(n: int) -> list[Rep]:
    return [Rep(rom=80.0, duration_s=2.0, valid=True)] * n


def test_first_rep_of_an_exercise_opens_set_1():
    assert set_number(None, T0) == 1


def test_rep_after_a_short_pause_stays_in_the_set():
    assert set_number((2, T0), T0 + timedelta(seconds=10)) == 2


def test_rest_longer_than_the_gap_opens_the_next_set():
    assert set_number((2, T0), T0 + timedelta(seconds=45)) == 3


def test_no_verdict_before_three_reps_of_baseline_and_two_to_compare():
    assert fatigue(steady(3) + [Rep(40.0, 4.0, False)]) == []


def test_steady_set_shows_no_fatigue():
    assert fatigue(steady(12)) == []


def test_sustained_shorter_range_is_fatigue():
    reps = steady(6) + [Rep(60.0, 2.0, True), Rep(58.0, 2.0, True)]
    assert fatigue(reps) == ["Recorrido un 26% menor que al empezar la serie"]


def test_a_single_partial_rep_is_not_fatigue():
    reps = steady(6) + [Rep(80.0, 2.0, True), Rep(50.0, 2.0, True)]
    assert fatigue(reps) == []


def test_sustained_slowdown_is_fatigue():
    reps = steady(5) + [Rep(80.0, 2.6, True), Rep(80.0, 2.8, True)]
    assert fatigue(reps) == ["Repeticiones un 35% más lentas que al empezar la serie"]


def test_baseline_shrugs_off_a_slow_first_rep():
    # La primera, lenta mientras la persona se coloca: la mediana de las 3 primeras sigue en 2 s.
    reps = [Rep(80.0, 4.0, True)] + steady(4) + [Rep(80.0, 2.6, True), Rep(80.0, 2.6, True)]
    assert fatigue(reps) == ["Repeticiones un 30% más lentas que al empezar la serie"]


def test_technique_breaking_after_a_clean_start_is_fatigue():
    reps = steady(5) + [Rep(80.0, 2.0, False), Rep(80.0, 2.0, False)]
    assert fatigue(reps) == ["La técnica se rompe: errores en las 2 últimas repeticiones"]


def test_errors_since_the_first_rep_are_technique_not_fatigue():
    assert fatigue([Rep(80.0, 2.0, False)] * 7) == []


def test_signals_add_up():
    reps = steady(5) + [Rep(60.0, 2.6, False), Rep(60.0, 2.6, False)]
    assert fatigue(reps) == [
        "Recorrido un 25% menor que al empezar la serie",
        "Repeticiones un 30% más lentas que al empezar la serie",
        "La técnica se rompe: errores en las 2 últimas repeticiones",
    ]


def test_a_single_slow_rep_is_not_fatigue():
    reps = steady(6) + [Rep(80.0, 2.0, True), Rep(80.0, 3.0, True)]
    assert fatigue(reps) == []


def test_baseline_shrugs_off_a_shallow_first_rep():
    reps = [Rep(40.0, 2.0, True)] + steady(4) + [Rep(60.0, 2.0, True), Rep(60.0, 2.0, True)]
    assert fatigue(reps) == ["Recorrido un 25% menor que al empezar la serie"]
