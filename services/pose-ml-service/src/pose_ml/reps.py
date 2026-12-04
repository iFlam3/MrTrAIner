"""Contador de repeticiones: máquina de estados con histéresis sobre el ángulo principal de un patrón."""

from pose_ml.exercises import Pattern

# Decide la mayoría de frames con la postura del patrón: los de transición (aún de pie al empezar una zancada)
# no la tienen. Las posturas de los patrones de una misma articulación se excluyen, así que solo uno gana.
MIN_SECONDS = 0.3   # más rápido es ruido del detector, no una repetición
MAX_SECONDS = 20.0  # más lento es que la persona se fue a media repetición


class RepCounter:
    """reposo → lejos (cruza el umbral contrario) → reposo = 1 repetición.

    La repetición dura desde el último frame en reposo hasta el primero de vuelta. Sus estadísticas guardan
    min/max de cada ángulo, y el ángulo principal incluye el extremo alcanzado en reposo (la extensión de
    arriba), que también cuenta para la técnica.
    """

    def __init__(self, pattern: Pattern):
        self.pattern = pattern
        self.count = 0
        self._state = None  # None: aún no vio la posición de partida; "rest"; "away"
        self._peak = 0.0
        self._window: list[dict] = []
        self._t0 = 0.0

    def update(self, f: dict, t: float) -> dict | None:
        p = self.pattern.primary(f)
        if p is None:
            return None
        f = f | {"primary": p}
        extended = self.pattern.rest == "extended"
        at_rest = p >= self.pattern.high if extended else p <= self.pattern.low
        away = p <= self.pattern.low if extended else p >= self.pattern.high

        if self._state is None:
            if not at_rest:
                return None
            self._state, self._peak = "rest", p
        if self._state == "rest" and at_rest:
            self._peak = max(self._peak, p) if extended else min(self._peak, p)
            self._window, self._t0 = [f], t
            return None
        self._window.append(f)
        if self._state == "rest":
            if away:
                self._state = "away"
            return None
        if not at_rest:
            return None
        rep = self._close(t)
        self._state, self._peak, self._window, self._t0 = "rest", p, [f], t
        return rep

    def _close(self, t: float) -> dict | None:
        frames, duration = self._window, t - self._t0
        if not MIN_SECONDS <= duration <= MAX_SECONDS:
            return None
        if 2 * sum(map(self.pattern.gate, frames)) <= len(frames):
            return None
        stats = {}
        for k in {k for f in frames for k in f}:
            values = [f[k] for f in frames if k in f]
            stats[k] = [round(min(values), 1), round(max(values), 1)]
        lo, hi = stats["primary"]
        stats["primary"] = [lo, round(max(hi, self._peak), 1)] if self.pattern.rest == "extended" \
            else [round(min(lo, self._peak), 1), hi]
        self.count += 1
        return {"exercise": self.pattern.name, "n": self.count, "duration_s": round(duration, 2), "stats": stats}
