"""Adaptador de MediaPipe con el modelo real. Sin modelo local (models/ o POSE_MODEL) estos tests se saltan."""

import os
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

MODEL = Path(os.environ.get("POSE_MODEL", Path(__file__).parents[1] / "models/pose_landmarker_full.task"))
needs_model = pytest.mark.skipif(not MODEL.exists(), reason="sin modelo de pose (lo descarga el Dockerfile)")


@pytest.fixture
def estimator():
    from pose_ml.pose import PoseEstimator

    e = PoseEstimator(str(MODEL))
    yield e
    e.close()


def jpeg(image: np.ndarray) -> bytes:
    return cv2.imencode(".jpg", image)[1].tobytes()


@needs_model
def test_frame_without_a_person_has_no_pose(estimator):
    assert estimator.detect(jpeg(np.full((480, 640, 3), 127, np.uint8))) is None


@needs_model
def test_unreadable_frame_is_rejected(estimator):
    with pytest.raises(ValueError):
        estimator.detect(b"esto no es una imagen")


@needs_model
def test_frames_faster_than_one_per_millisecond_are_accepted(estimator):
    frame = jpeg(np.zeros((240, 320, 3), np.uint8))
    for _ in range(5):  # el modo VIDEO exige marcas de tiempo estrictamente crecientes
        estimator.detect(frame)


def test_oversized_frame_is_refused_before_allocating_it():
    """Un PNG de 2 KB puede declarar 10000×10000 px: OpenCV no debe reservar esos 300 MB."""
    code = ("import numpy as np, cv2; from pose_ml.pose import decode;"
            "big = cv2.imencode('.png', np.zeros((10000, 10000), np.uint8))[1].tobytes();"
            "print(len(big));"
            "decode(big)")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert int(run.stdout.split()[0]) < 2 * 1024 * 1024  # cabe en un mensaje WebSocket
    assert "ValueError" in run.stderr


@needs_model
def test_service_starts_with_the_real_model(monkeypatch):
    from pose_ml.app import create_app

    monkeypatch.setenv("POSE_MODEL", str(MODEL))
    assert create_app().title == "pose-ml"


@needs_model
def test_service_refuses_to_start_if_the_model_cannot_load(tmp_path, monkeypatch):
    """Al arrancar y no en la primera sesión: el contenedor sale unhealthy en el momento (así se vio lo de libEGL)."""
    from pose_ml.app import create_app

    broken = tmp_path / "pose.task"
    broken.write_bytes(b"esto no es un modelo")
    monkeypatch.setenv("POSE_MODEL", str(broken))
    with pytest.raises(RuntimeError):
        create_app()
