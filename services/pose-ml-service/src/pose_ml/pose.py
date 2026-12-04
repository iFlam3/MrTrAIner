"""Adaptador de MediaPipe Pose Landmarker en modo VIDEO: sigue a la persona entre frames, más estable y rápido
que detectar cada imagen por separado. Un estimador por conexión: guarda estado del vídeo y no es thread-safe."""

import os
import time

# Antes de cargar OpenCV (mediapipe también lo importa): un PNG de 2 KB puede declarar 10000×10000 px y OpenCV
# acepta hasta 1 Gpx por defecto. Con este tope, decodificar falla en vez de reservar cientos de MB.
os.environ.setdefault("OPENCV_IO_MAX_IMAGE_PIXELS", str(1920 * 1080))

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

from pose_ml.geometry import Pose


def decode(frame: bytes) -> np.ndarray:
    """JPEG, PNG o WebP → matriz RGB."""
    try:
        image = cv2.imdecode(np.frombuffer(frame, np.uint8), cv2.IMREAD_COLOR)
    except cv2.error:
        image = None
    if image is None:
        raise ValueError("frame ilegible o demasiado grande: manda JPEG, PNG o WebP de hasta 1920×1080")
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


class PoseEstimator:
    def __init__(self, model_path: str):
        options = vision.PoseLandmarkerOptions(base_options=BaseOptions(model_asset_path=model_path),
                                               running_mode=vision.RunningMode.VIDEO, num_poses=1)
        self._landmarker = vision.PoseLandmarker.create_from_options(options)
        self._last_ms = -1

    def detect(self, frame: bytes) -> Pose | None:
        rgb = decode(frame)
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        self._last_ms = max(time.monotonic_ns() // 1_000_000, self._last_ms + 1)  # VIDEO: marcas crecientes
        result = self._landmarker.detect_for_video(image, self._last_ms)
        if not result.pose_landmarks:
            return None
        image_lm, world_lm = result.pose_landmarks[0], result.pose_world_landmarks[0]
        return Pose(image=np.array([[p.x, p.y] for p in image_lm]),
                    world=np.array([[p.x, p.y, p.z] for p in world_lm]),
                    visibility=np.array([p.visibility or 0.0 for p in image_lm]),
                    size=(rgb.shape[1], rgb.shape[0]))

    def close(self) -> None:
        self._landmarker.close()
