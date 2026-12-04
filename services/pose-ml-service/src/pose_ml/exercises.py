"""Patrones de ejercicio: ángulo principal, umbrales de conteo, postura que lo identifica y reglas de técnica.

Ángulos en grados medidos en la imagen, en 2D (ver geometry.features). Contar es más permisivo que la técnica:
una sentadilla corta cuenta como repetición, pero sale como error técnico con el motivo ("Baja más...").
La postura (gate) separa patrones que mueven la misma articulación: sentadilla y zancada (apoyo a la par o
en zancada), curl y press (brazo abajo o arriba), flexión y el resto (cuerpo horizontal o erguido).
"""

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    feature: str  # "primary", "back" o familia por lado ("arm", "body"...): se evalúa el peor lado
    stat: str     # "min", "max" o "range" (max − min)
    op: str       # "<=" o ">="
    limit: float
    message: str

    def ok(self, stats: dict[str, list[float]]) -> bool | None:
        """None si la articulación no se vio en la repetición: la regla no se puede evaluar."""
        keys = [self.feature] if self.feature in stats else [f"{self.feature}_l", f"{self.feature}_r"]
        ranges = [stats[k] for k in keys if k in stats]
        if not ranges:
            return None
        value = {"min": min(lo for lo, _ in ranges), "max": max(hi for _, hi in ranges),
                 "range": max(hi - lo for lo, hi in ranges)}[self.stat]
        return value <= self.limit if self.op == "<=" else value >= self.limit


@dataclass(frozen=True)
class Pattern:
    name: str
    label: str
    joint: str   # articulación que cuenta: "knee" o "elbow"
    rest: str    # posición de partida: "extended" (sentadilla, curl...) o "flexed" (press)
    low: float   # por debajo: articulación flexionada
    high: float  # por encima: articulación extendida
    gate: Callable[[dict], bool]
    rules: tuple[Rule, ...]

    def primary(self, f: dict) -> float | None:
        """Ángulo del lado que más se ha alejado de la posición de partida (vale para trabajo a una mano)."""
        sides = [f[k] for k in (f"{self.joint}_l", f"{self.joint}_r") if k in f]
        if not sides:
            return None
        return min(sides) if self.rest == "extended" else max(sides)

    def faults(self, stats: dict[str, list[float]]) -> list[str]:
        return [r.message for r in self.rules if r.ok(stats) is False]


def _arm(f: dict) -> float | None:
    arms = [f[k] for k in ("arm_l", "arm_r") if k in f]
    return max(arms) if arms else None


# Sin caderas visibles (cámara de escritorio, solo torso) "back" falta y se asume de pie.
# Umbrales contrastados con MediaPipe sobre GIFs del dataset (no solo con el muñeco de los tests): con la cámara
# alta, el tronco de una flexión sale a ~55° de la vertical y el brazo arriba a ~145°; un curl completo, a 54-61°.
PATTERNS = (
    Pattern("squat", "Sentadilla", "knee", "extended", low=120, high=155,
            gate=lambda f: f.get("back", 0) < 60 and f.get("stance", 0) < 40,
            rules=(Rule("primary", "min", "<=", 100, "Baja más: lleva los muslos al menos a la paralela"),
                   Rule("back", "max", "<=", 55, "Pecho arriba: inclinas demasiado el torso"))),
    Pattern("lunge", "Zancada", "knee", "extended", low=120, high=155,
            gate=lambda f: f.get("back", 0) < 45 and f.get("stance", 0) > 50,
            rules=(Rule("primary", "min", "<=", 100, "Baja más: la rodilla delantera debe llegar a 90°"),
                   Rule("back", "max", "<=", 30, "Mantén el torso erguido"))),
    Pattern("pushup", "Flexión", "elbow", "extended", low=110, high=140,
            gate=lambda f: f.get("back", 0) > 50,
            rules=(Rule("primary", "min", "<=", 90, "Baja más: el pecho cerca del suelo"),
                   Rule("primary", "max", ">=", 160, "Extiende los brazos por completo arriba"),
                   Rule("body", "min", ">=", 155, "Cuerpo recto: no hundas ni subas la cadera"))),
    Pattern("curl", "Curl de bíceps", "elbow", "extended", low=80, high=140,
            gate=lambda f: f.get("back", 0) < 45 and (_arm(f) or 0) < 55,
            rules=(Rule("primary", "min", "<=", 70, "Sube más: flexiona el codo por completo"),
                   Rule("primary", "max", ">=", 150, "Baja del todo: extiende el brazo abajo"),
                   Rule("arm", "max", "<=", 35, "Codo quieto: no lo adelantes al subir"),
                   Rule("back", "range", "<=", 15, "Sin balanceo: mantén el torso quieto"))),
    Pattern("press", "Press de hombros", "elbow", "flexed", low=110, high=145,
            gate=lambda f: f.get("back", 0) < 45 and (_arm(f) or 0) > 65,
            rules=(Rule("primary", "max", ">=", 165, "Extiende los brazos por completo arriba"),
                   Rule("primary", "min", "<=", 100, "Baja hasta la altura de los hombros"),
                   Rule("back", "max", "<=", 20, "No arquees la espalda: abdomen firme"))),
)
