"""Series y fatiga: dónde empieza cada serie y qué repeticiones muestran fatiga dentro de ella.

Fatiga = degradación sostenida respecto al arranque de la serie: las 2 últimas repeticiones contra la mediana de
las 3 primeras (la mediana aguanta una primera repetición rara, la de colocarse). Señales:
- recorrido: el ángulo principal recorre un 20% menos (repeticiones parciales).
- ritmo: cada repetición dura un 25% más, ≈ 20% menos de velocidad media con el mismo recorrido: el corte
  habitual de fatiga en el entrenamiento basado en velocidad.
- técnica: errores en las 2 últimas cuando el arranque fue limpio (como mucho 1 de 3 con errores). Si los errores
  vienen desde el principio no es fatiga sino técnica, y eso ya lo dice cada repetición.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import mean, median

SET_GAP = timedelta(seconds=30)  # más tiempo sin repeticiones del ejercicio = descanso: empieza otra serie
BASELINE, WINDOW = 3, 2
ROM_LOSS, SLOWDOWN = 0.20, 0.25


@dataclass(frozen=True)
class Rep:
    rom: float         # grados que recorre el ángulo principal (máx − mín)
    duration_s: float
    valid: bool


def set_number(previous: tuple[int, datetime] | None, start: datetime) -> int:
    """Serie de una repetición que empieza en `start`, dadas la serie y la hora de fin de la anterior del ejercicio."""
    if previous is None:
        return 1
    set_no, end = previous
    return set_no if start - end <= SET_GAP else set_no + 1


def fatigue(reps: list[Rep]) -> list[str]:
    """Señales de fatiga al llegar la última repetición de la serie (en orden). Vacío mientras no hay base."""
    if len(reps) < BASELINE + WINDOW:
        return []
    base, last = reps[:BASELINE], reps[-WINDOW:]
    signals = []
    rom = median(r.rom for r in base)
    if rom > 0 and all(r.rom <= rom * (1 - ROM_LOSS) for r in last):
        signals.append(f"Recorrido un {1 - mean(r.rom for r in last) / rom:.0%} menor que al empezar la serie")
    t = median(r.duration_s for r in base)
    if t > 0 and all(r.duration_s >= t * (1 + SLOWDOWN) for r in last):
        signals.append(f"Repeticiones un {mean(r.duration_s for r in last) / t - 1:.0%} más lentas que al empezar la serie")
    if sum(not r.valid for r in base) <= 1 and not any(r.valid for r in last):
        signals.append("La técnica se rompe: errores en las 2 últimas repeticiones")
    return signals
