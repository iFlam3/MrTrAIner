from frontend_app.series import baseline, fatigue_at, faults, rows


def rep(n, lo=92.0, hi=171.0, duration=2.0, faults=(), fatigue=()):
    return {"n": n, "ts": "2026-12-03T17:10:19+00:00", "duration_s": duration, "valid": not faults,
            "faults": list(faults), "rom": hi - lo, "primary": [lo, hi], "fatigue": list(fatigue)}


def set_of(*reps, fatigue_from=None):
    return {"exercise": "squat", "label": "Sentadilla", "set_no": 2, "count": len(reps),
            "valid": sum(not r["faults"] for r in reps), "fatigue_from": fatigue_from, "fatigue": [], "reps": list(reps)}


def test_reps_are_numbered_within_the_set():
    # n cuenta en toda la sesión (la serie 2 empieza en la 8): el usuario cuenta desde 1 en cada serie
    found = rows(set_of(rep(8), rep(9, faults=["Baja más"]), rep(10)))
    assert [(r["i"], r["n"]) for r in found] == [(1, 8), (2, 9), (3, 10)]
    assert [r["status"] for r in found] == ["Correcta", "Con errores", "Correcta"]
    assert (found[0]["faults"], found[1]["faults"]) == ("Ninguno", "Baja más")  # se leen en el tooltip
    assert (found[0]["lo"], found[0]["hi"], found[0]["rom"], found[0]["duration"]) == (92.0, 171.0, 79.0, 2.0)


def test_reps_from_the_fatigue_onwards_are_marked():
    s = set_of(*(rep(n) for n in range(8, 15)), fatigue_from=13)
    assert [r["fatigued"] for r in rows(s)] == [False] * 5 + [True] * 2
    assert fatigue_at(s) == 6
    assert fatigue_at(set_of(rep(1), rep(2))) is None


def test_band_is_the_median_of_the_first_three_reps():
    s = set_of(rep(1, lo=120, hi=165, duration=4.0), rep(2, lo=92, hi=171), rep(3, lo=95, hi=170), rep(4, lo=130))
    assert baseline(s) == {"lo": 95, "hi": 170, "duration": 2.0}  # la primera, corta y lenta, no la mueve


def test_no_band_before_the_third_rep():
    assert baseline(set_of(rep(1), rep(2))) is None


def test_faults_are_grouped_most_frequent_first():
    s = set_of(rep(1, faults=["Pecho arriba"]), rep(2, faults=["Baja más"]), rep(3),
               rep(4, faults=["Baja más", "Pecho arriba"]), rep(5, faults=["Baja más"]))
    assert faults(s) == [("Baja más", [2, 4, 5]), ("Pecho arriba", [1, 4])]
