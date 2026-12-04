"""De una serie de workout-coach (GET /sessions/{id} → sets[]) a lo que enseña la interfaz."""

from statistics import median

BASELINE = 3  # las 3 primeras repeticiones: la referencia con la que workout-coach mide la fatiga


def rows(s: dict) -> list[dict]:
    """Una fila por repetición. "i" cuenta desde 1 en la serie; "n" es el contador de la sesión que usa el coach."""
    at = s["fatigue_from"]
    return [{"i": i, "n": r["n"], "lo": r["primary"][0], "hi": r["primary"][1], "rom": r["rom"],
             "duration": r["duration_s"], "status": "Correcta" if r["valid"] else "Con errores",
             "faults": " · ".join(r["faults"]) or "Ninguno", "fatigued": at is not None and r["n"] >= at}
            for i, r in enumerate(s["reps"], start=1)]


def fatigue_at(s: dict) -> int | None:
    """Repetición de la serie (contando desde 1) en la que apareció la fatiga."""
    return next((i for i, r in enumerate(s["reps"], start=1) if r["n"] == s["fatigue_from"]), None)


def baseline(s: dict) -> dict | None:
    """Ángulo mínimo, máximo y duración de las 3 primeras (medianas: una repetición rara no la mueve)."""
    first = s["reps"][:BASELINE]
    if len(first) < BASELINE:
        return None
    return {"lo": median(r["primary"][0] for r in first), "hi": median(r["primary"][1] for r in first),
            "duration": median(r["duration_s"] for r in first)}


def faults(s: dict) -> list[tuple[str, list[int]]]:
    """Cada error de técnica con las repeticiones de la serie en que salió; el más repetido, primero."""
    found: dict[str, list[int]] = {}
    for i, r in enumerate(s["reps"], start=1):
        for fault in r["faults"]:
            found.setdefault(fault, []).append(i)
    return sorted(found.items(), key=lambda item: -len(item[1]))
