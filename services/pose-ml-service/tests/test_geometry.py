import numpy as np
import pytest

from figures import figure
from pose_ml.geometry import Pose, angle, features


def test_angle_between_three_points():
    assert angle(np.array([1, 0, 0]), np.zeros(3), np.array([0, 1, 0])) == pytest.approx(90)
    assert angle(np.array([1, 0, 0]), np.zeros(3), np.array([-1, 0, 0])) == pytest.approx(180)


def test_standing_figure_is_straight_and_upright():
    f = features(figure())
    for name in ("knee_l", "knee_r", "hip_l", "hip_r", "elbow_l", "elbow_r", "body_l", "body_r"):
        assert f[name] == pytest.approx(180, abs=0.5), name
    assert f["back"] == pytest.approx(0, abs=0.5)
    assert f["arm_l"] == pytest.approx(0, abs=0.5)
    assert f["stance"] == pytest.approx(0, abs=0.5)


def test_joint_angles_follow_segment_inclinations():
    f = features(figure(thigh=80, shin=20, torso=40, arm=0, elbow=50))
    assert f["knee_l"] == pytest.approx(180 - 80 - 20, abs=0.5)
    assert f["hip_l"] == pytest.approx(180 - 40 - 80, abs=0.5)
    assert f["back"] == pytest.approx(40, abs=0.5)
    assert f["elbow_r"] == pytest.approx(50, abs=0.5)


def test_arm_overhead_points_up():
    assert features(figure(arm=180))["arm_l"] == pytest.approx(180, abs=0.5)


def test_lying_figure_is_horizontal():
    assert features(figure(lying=True, arm=90))["back"] == pytest.approx(90, abs=0.5)


def test_split_stance_is_detected():
    assert features(figure(lunge=True))["stance"] > 50
    assert features(figure(thigh=60, shin=15))["stance"] < 10


def test_hidden_landmarks_drop_dependent_features():
    f = features(figure(hidden=(25, 26)))  # rodillas fuera de cuadro
    assert not {"knee_l", "knee_r", "hip_l", "hip_r"} & f.keys()
    assert "back" in f and "elbow_l" in f


def test_angles_come_from_the_image_so_depth_errors_do_not_bend_them():
    """MediaPipe estima mal la profundidad: en los GIFs del dataset un curl arriba (~50°) salía a 115° en 3D."""
    pose = figure(arm=90, elbow=50)
    squashed = pose._replace(world=pose.world * [1, 1, 0.2])  # profundidad aplastada, como hace el modelo
    assert features(squashed)["elbow_r"] == pytest.approx(50, abs=0.5)


def test_image_angles_are_measured_in_pixels_not_normalized_units():
    image = np.zeros((33, 2))
    image[[12, 14, 16]] = [[0.5, 0.0], [0.5, 0.5], [1.0, 0.5]]  # 90° en píxeles sobre un frame 16:9
    visibility = np.zeros(33)
    visibility[[12, 14, 16]] = 1
    pose = Pose(image=image, world=np.zeros((33, 3)), visibility=visibility, size=(1280, 720))
    assert features(pose)["elbow_r"] == pytest.approx(90, abs=0.5)
