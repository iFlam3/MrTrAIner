"""Muñeco de palos con los 33 landmarks de MediaPipe: de mundo (metros, origen en la cadera, y hacia abajo, mirando
hacia -z) y de imagen tal como lo ve una cámara de lado. Permite fijar ángulos exactos sin vídeo."""

import numpy as np

from pose_ml.geometry import Pose

THIGH, SHIN, TORSO, UPPER_ARM, FOREARM, NECK = 0.45, 0.45, 0.5, 0.3, 0.27, 0.25
SIZE = (640, 480)  # frame no cuadrado: los ángulos de imagen solo cuadran si se miden en píxeles
PIXELS_PER_METER = 180


def _dir(deg: float) -> np.ndarray:
    """Unitario en el plano sagital: 0 = hacia abajo, 90 = hacia delante, 180 = hacia arriba."""
    r = np.radians(deg)
    return np.array([0.0, np.cos(r), -np.sin(r)])


def figure(*, thigh=0.0, shin=0.0, torso=0.0, arm=0.0, elbow=180.0, lunge=False, lying=False,
           hidden=()) -> Pose:
    """Pose del muñeco con la cámara a su lado (perfil): x de la imagen = z del mundo.

    thigh, shin, torso: inclinación del muslo, la tibia y el tronco respecto a la vertical, en grados
    (rodilla = 180 − thigh − shin, cadera = 180 − torso − thigh). arm: brazo desde abajo hacia delante
    (90 = horizontal, 180 = arriba). elbow: ángulo del codo. lunge: pierna derecha atrás.
    lying: tumbado boca abajo (flexión). hidden: índices con visibilidad 0.
    """
    p = np.zeros((33, 3))
    for side, x, (s, e, w, h, k, a) in (("l", 0.1, (11, 13, 15, 23, 25, 27)), ("r", -0.1, (12, 14, 16, 24, 26, 28))):
        p[h] = [x, 0, 0]
        if lunge and side == "r":  # pierna de atrás recta e inclinada: solo marca el apoyo en zancada
            p[k] = p[h] + THIGH * _dir(-25)
            p[a] = p[k] + SHIN * _dir(-25)
        else:
            p[k] = p[h] + THIGH * _dir(thigh)
            p[a] = p[k] + SHIN * _dir(-shin)
        p[s] = p[h] + TORSO * _dir(180 - torso)
        p[e] = p[s] + UPPER_ARM * _dir(arm)
        p[w] = p[e] + FOREARM * _dir(arm + 180 - elbow)
    head = (p[11] + p[12]) / 2 + NECK * _dir(180 - torso)
    p[0:11] = head
    p[[17, 19, 21]], p[[18, 20, 22]] = p[15], p[16]
    p[[29, 31]], p[[30, 32]] = p[27], p[28]
    if lying:  # tumbado: la vertical del cuerpo pasa a horizontal y "delante" pasa a mirar al suelo
        p = np.stack([p[:, 0], -p[:, 2], p[:, 1]], axis=1)
    visibility = np.ones(33)
    visibility[list(hidden)] = 0.0
    pixels = np.array(SIZE) / 2 + PIXELS_PER_METER * p[:, [2, 1]]
    return Pose(image=pixels / SIZE, world=p, visibility=visibility, size=SIZE)
