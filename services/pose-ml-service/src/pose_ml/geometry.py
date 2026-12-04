"""Geometría sobre los 33 landmarks de MediaPipe Pose.

Ángulos e inclinaciones se miden en la imagen (2D, en píxeles), no en las world landmarks (3D): la profundidad es
lo que peor estima el modelo y aplasta los ángulos. En los GIFs del dataset, un curl arriba (~50° reales) salía a
59° en 2D y a 115° en 3D. La proyección conserva las rectas, así que un brazo o una pierna extendidos se ven
extendidos desde cualquier lado: el bloqueo arriba se mide bien siempre. La flexión se mide bien cuando se mueve en
el plano de la imagen: cámara de lado para sentadilla, zancada, flexión y curl (el press también se ve de frente).
La única medida que necesita profundidad, la postura de los pies (stance), sale de las world landmarks.
Índices: https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker
"""

from typing import NamedTuple

import numpy as np

# hombro, codo, muñeca, cadera, rodilla, tobillo
SIDES = {"l": (11, 13, 15, 23, 25, 27), "r": (12, 14, 16, 24, 26, 28)}
UP = np.array([0.0, -1.0])  # imagen: y hacia abajo
MIN_VISIBILITY = 0.5  # por debajo, MediaPipe está adivinando una articulación que no ve


class Pose(NamedTuple):
    image: np.ndarray       # 33×2, coordenadas de la imagen normalizadas 0-1: ángulos y esqueleto dibujado
    world: np.ndarray       # 33×3, metros, origen entre las caderas, y hacia abajo: postura de los pies
    visibility: np.ndarray  # 33, 0-1
    size: tuple[int, int]   # ancho y alto del frame en píxeles: las coordenadas normalizadas no son cuadradas


def angle(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> float:
    """Ángulo ABC en grados (180 = alineados)."""
    return _between(a - b, c - b)


def _between(u: np.ndarray, v: np.ndarray) -> float:
    cos = np.dot(u, v) / (np.linalg.norm(u) * np.linalg.norm(v))
    return float(np.degrees(np.arccos(np.clip(cos, -1.0, 1.0))))


def features(pose: Pose, min_visibility: float = MIN_VISIBILITY) -> dict[str, float]:
    """Ángulos por lado y orientación del cuerpo, solo con las articulaciones visibles.

    knee/hip/elbow_{l,r}: ángulo articular (180 = extendido). arm_{l,r}: brazo respecto a la vertical
    (0 = colgando, 90 = horizontal, 180 = arriba). body_{l,r}: hombro-cadera-tobillo (180 = cuerpo recto).
    back: inclinación del tronco (0 = erguido, 90 = horizontal). stance: ángulo en planta entre la línea de
    caderas y la de tobillos (0 = pies a la par, 90 = uno delante del otro).
    """
    seen, p, f, backs = pose.visibility >= min_visibility, pose.image * pose.size, {}, []
    for side, (s, e, w, h, k, a) in SIDES.items():
        if seen[[s, e, w]].all():
            f[f"elbow_{side}"] = angle(p[s], p[e], p[w])
        if seen[[s, e]].all():
            f[f"arm_{side}"] = _between(p[e] - p[s], -UP)
        if seen[[h, k, a]].all():
            f[f"knee_{side}"] = angle(p[h], p[k], p[a])
        if seen[[s, h, k]].all():
            f[f"hip_{side}"] = angle(p[s], p[h], p[k])
        if seen[[s, h, a]].all():
            f[f"body_{side}"] = angle(p[s], p[h], p[a])
        if seen[[s, h]].all():
            backs.append(_between(p[s] - p[h], UP))
    if backs:
        f["back"] = float(np.mean(backs))
    if seen[[23, 24, 27, 28]].all():
        q = pose.world
        hips, feet = (q[24] - q[23])[[0, 2]], (q[28] - q[27])[[0, 2]]
        line = _between(hips, feet) if np.linalg.norm(feet) > 0.05 else 0.0  # pies juntos: a la par
        f["stance"] = min(line, 180.0 - line)
    return f
