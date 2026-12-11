"""Shared constants."""

from pathlib import Path

import numpy as np

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/"
    "pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task"
)
DEFAULT_MODEL_PATH = (
    Path(__file__).resolve().parent.parent / "models" / "pose_landmarker_lite.task"
)
DEFAULT_CALIB_FILE = Path(__file__).resolve().parent.parent / ".ar_calibration.json"

DEFAULT_SHM_RAW = Path("/dev/shm/ar_frame.raw")
DEFAULT_SEG_SHM_RAW = Path("/dev/shm/ar_seg.raw")
DEFAULT_PERSON_SHM_RAW = Path("/dev/shm/ar_person.raw")
DEFAULT_FRAME_SIZE_PATH = Path("/dev/shm/ar_frame.size")
DEFAULT_FRAME_SEQUENCE_PATH = Path("/dev/shm/ar_frame.seq")

PERSON_CANVAS = 512
PERSON_MARGIN = 0.96

DEFAULT_WIDTH = 1280
DEFAULT_HEIGHT = 720
MAX_CAMERA_WIDTH = 1920
MAX_CAMERA_HEIGHT = 1080
DEFAULT_FPS = 30
DEFAULT_CAMERA_INDEX = 2

DEFAULT_GODOT_IP = "127.0.0.1"
DEFAULT_GODOT_PORT = 9999
DEFAULT_CALIB_PORT = 9997
DEFAULT_LISTEN_PORT = 9998

DEFAULT_ZONE_WIDTH_M = 2.0
DEFAULT_ZONE_LENGTH_M = 1.5
CALIB_BOX_HEIGHT_M = 0.8

MAP_SIZE = 200
DRAG_RADIUS = 20
SMOOTH_ALPHA = 0.3
MAX_TRACK_DIST_PCT = 80.0

CORNER_LABELS = ("Fondo-Izq", "Fondo-Der", "Frente-Der", "Frente-Izq")

DEFAULT_SRC_NORM = np.array(
    [
        [0.3125, 0.7292],
        [0.6875, 0.7292],
        [0.9375, 0.9375],
        [0.0625, 0.9375],
    ],
    dtype=np.float32,
)
DST_PTS = np.array(
    [[0, 0], [MAP_SIZE, 0], [MAP_SIZE, MAP_SIZE], [0, MAP_SIZE]],
    dtype=np.float32,
)

POSE_CONNECTIONS = [
    (11, 12),
    (11, 13),
    (13, 15),
    (12, 14),
    (14, 16),
    (11, 23),
    (12, 24),
    (23, 24),
    (23, 25),
    (25, 27),
    (24, 26),
    (26, 28),
]
POSE_COLORS = [(0, 255, 0), (255, 0, 0), (0, 0, 255), (255, 255, 0), (255, 0, 255)]

STATE_IDLE = "idle"
STATE_HAND_RAISED = "hand_raised"
STATE_BOTH_HANDS_UP = "both_hands_up"
STATE_CROUCHING = "crouching"
STATE_WAVING = "waving"

STATE_TO_ID = {
    STATE_IDLE: 0,
    STATE_HAND_RAISED: 1,
    STATE_BOTH_HANDS_UP: 2,
    STATE_CROUCHING: 3,
    STATE_WAVING: 4,
}
