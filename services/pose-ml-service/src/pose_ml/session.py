"""Sesión de una conexión: un contador por patrón en paralelo.

Identificar el ejercicio activo = el patrón de la última repetición completada con su postura. Así la primera
repetición ya cuenta (no hay fase previa de "detectando") y cambiar de ejercicio no requiere avisar.
"""

from pose_ml.exercises import PATTERNS, Pattern
from pose_ml.reps import RepCounter


class Session:
    def __init__(self, patterns: tuple[Pattern, ...] = PATTERNS):
        self.counters = [RepCounter(p) for p in patterns]
        self.exercise: str | None = None

    @property
    def counts(self) -> dict[str, int]:
        return {c.pattern.name: c.count for c in self.counters if c.count}

    def update(self, f: dict, t: float) -> list[dict]:
        """Repeticiones completadas en este frame, clasificadas como válidas o con sus errores técnicos."""
        reps = []
        for c in self.counters:
            if rep := c.update(f, t):
                faults = c.pattern.faults(rep["stats"])
                reps.append(rep | {"label": c.pattern.label, "valid": not faults, "faults": faults})
                self.exercise = c.pattern.name
        return reps
