"""MediaPipe landmarker, gesture state and pose tracking."""

import os
import shutil
import urllib.request
from pathlib import Path

import numpy as np
from mediapipe.tasks import python
from mediapipe.tasks.python import vision

from .config import (
    DEFAULT_MODEL_PATH,
    MAX_TRACK_DIST_PCT,
    MODEL_URL,
    SMOOTH_ALPHA,
    STATE_BOTH_HANDS_UP,
    STATE_CROUCHING,
    STATE_HAND_RAISED,
    STATE_IDLE,
)


def ensure_model(model_path: Path = DEFAULT_MODEL_PATH) -> Path:
    if model_path.is_file() and model_path.stat().st_size > 0:
        return model_path

    model_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = model_path.with_suffix(f"{model_path.suffix}.part")
    print(f"Descargando modelo en {model_path}...")
    try:
        with urllib.request.urlopen(MODEL_URL, timeout=60) as resp, open(tmp_path, "wb") as out:
            shutil.copyfileobj(resp, out)
        if tmp_path.stat().st_size == 0:
            raise RuntimeError("El archivo descargado esta vacio.")
        os.replace(tmp_path, model_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return model_path


def create_landmarker(model_path: Path, num_poses: int = 5) -> vision.PoseLandmarker:
    options = vision.PoseLandmarkerOptions(
        base_options=python.BaseOptions(model_asset_path=str(model_path)),
        running_mode=vision.RunningMode.VIDEO,
        num_poses=num_poses,
        output_segmentation_masks=True,
    )
    return vision.PoseLandmarker.create_from_options(options)

def get_body_state(landmarks: list) -> tuple[str, bool]:
    if len(landmarks) < 29:
        return STATE_IDLE, False

    left_wrist = landmarks[15]
    right_wrist = landmarks[16]
    left_shoulder = landmarks[11]
    right_shoulder = landmarks[12]
    left_hip = landmarks[23]
    right_hip = landmarks[24]

    shoulder_y = (left_shoulder.y + right_shoulder.y) * 0.5
    hip_y = (left_hip.y + right_hip.y) * 0.5
    torso_height = hip_y - shoulder_y

    threshold_shoulder = shoulder_y - 0.15
    left_hand_up = left_wrist.y < threshold_shoulder
    right_hand_up = right_wrist.y < threshold_shoulder

    if left_hand_up and right_hand_up:
        return STATE_BOTH_HANDS_UP, True
    if left_hand_up or right_hand_up:
        return STATE_HAND_RAISED, True

    if torso_height < 0.16 and hip_y > 0.65:
        return STATE_CROUCHING, False

    return STATE_IDLE, False


def get_foot_pos(landmarks: list, width: int, height: int) -> tuple[int, int] | None:
    if len(landmarks) < 29:
        return None
    avg_x = (landmarks[27].x + landmarks[28].x) * 0.5
    avg_y = (landmarks[27].y + landmarks[28].y) * 0.5
    return int(avg_x * width), int(avg_y * height)


def track_pose(
    pct_x: float,
    pct_z: float,
    tracked_poses: dict[int, tuple[float, float]],
    assigned_pids: set[int],
    max_poses: int = 10,
) -> tuple[int | None, tuple[float, float]]:
    best_id = -1
    best_dist = float("inf")

    for pid, (old_x, old_z) in tracked_poses.items():
        if pid in assigned_pids:
            continue
        dist = float(np.hypot(pct_x - old_x, pct_z - old_z))
        if dist < best_dist and dist < MAX_TRACK_DIST_PCT:
            best_dist = dist
            best_id = pid

    if best_id == -1:
        for pid in range(max_poses):
            if pid not in tracked_poses and pid not in assigned_pids:
                best_id = pid
                break

    if best_id == -1:
        return None, (pct_x, pct_z)

    old_x, old_z = tracked_poses.get(best_id, (pct_x, pct_z))
    smoothed_x = old_x * (1.0 - SMOOTH_ALPHA) + pct_x * SMOOTH_ALPHA
    smoothed_z = old_z * (1.0 - SMOOTH_ALPHA) + pct_z * SMOOTH_ALPHA
    tracked_poses[best_id] = (smoothed_x, smoothed_z)
    assigned_pids.add(best_id)
    return best_id, (smoothed_x, smoothed_z)
