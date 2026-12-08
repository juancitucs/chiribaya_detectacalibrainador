"""AR Fusionado: calibracion 3D de camara (PnP/FOV) + tracking de pose + segmentacion RGBA.

Combina en un solo flujo:
- Calibracion 3D de camara (FOV, posicion y rotacion para Godot en UDP 9997)
  a partir de las 4 esquinas del rectangulo fisico en metros.
- Homografia 2D del suelo (0-100%) con minimapa y personas simuladas.
- Deteccion de poses con MediaPipe PoseLandmarker + mascaras de segmentacion.
- Escritura atomica en /dev/shm (ar_frame.raw, ar_seg.raw, ar_person.raw).
- Envio UDP de poses/acto (9999) y recepcion no bloqueante de ordenes (9998).
- Boton dedicado en la interfaz OpenCV (y tecla S) para enviar la calibracion.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import socket
import struct
import sys
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks import python
from mediapipe.tasks.python import vision

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/"
    "pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task"
)
DEFAULT_MODEL_PATH = Path(__file__).parent / "models" / "pose_landmarker_lite.task"

DEFAULT_SHM_RAW = Path("/dev/shm/ar_frame.raw")
DEFAULT_SEG_SHM_RAW = Path("/dev/shm/ar_seg.raw")
DEFAULT_PERSON_SHM_RAW = Path("/dev/shm/ar_person.raw")

PERSON_CANVAS = 512
PERSON_MARGIN = 0.96

DEFAULT_WIDTH = 1280
DEFAULT_HEIGHT = 720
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

# Trapecio inicial en coordenadas normalizadas (Fondo-Izq, Fondo-Der, Frente-Der, Frente-Izq)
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


@dataclass(frozen=True)
class UIButton:
    """Clickable button region in the OpenCV window."""

    action: str
    x1: int
    y1: int
    x2: int
    y2: int
    requires_ui: bool = False

    def contains(self, x: int, y: int) -> bool:
        return self.x1 <= x <= self.x2 and self.y1 <= y <= self.y2


@dataclass(frozen=True)
class CameraInfo:
    """Detected camera device and its negotiated capabilities."""

    index: int
    name: str
    width: int
    height: int
    fps: float
    supports_mjpg: bool
    active: bool = True
    driver: str = ""

    def short_label(self) -> str:
        lower = self.name.lower()
        if "droidcam" in lower:
            tag = "DroidCam"
        elif "androidcam" in lower:
            tag = "AndroidCam"
        elif "usb" in lower or "integrated" in lower or "webcam" in lower or "hd" in lower:
            tag = "Laptop"
        else:
            tag = self.name[:10]
        return f"CAM {self.index}: {tag}"


def build_zone_plane(zone_width_m: float, zone_length_m: float) -> np.ndarray:
    """Build 2D ground rectangle corners in meters matching Godot X/Z ordering."""
    hw = zone_width_m / 2.0
    hd = zone_length_m / 2.0
    return np.array([[-hw, hd], [hw, hd], [hw, -hd], [-hw, -hd]], dtype=np.float64)


def is_valid_quad(pts_px: np.ndarray, min_area: float = 100.0) -> bool:
    """Validate that 4 points form a non-degenerate convex quad."""
    if pts_px.shape != (4, 2) or not np.isfinite(pts_px).all():
        return False

    area = 0.0
    signs: list[float] = []
    for i in range(4):
        p0 = pts_px[i]
        p1 = pts_px[(i + 1) % 4]
        p2 = pts_px[(i + 2) % 4]
        area += float(p0[0] * p1[1] - p1[0] * p0[1])
        cross = float((p1[0] - p0[0]) * (p2[1] - p1[1]) - (p1[1] - p0[1]) * (p2[0] - p1[0]))
        if abs(cross) < 1e-3:
            return False
        signs.append(cross)

    if abs(area) * 0.5 < min_area:
        return False
    return all(s > 0 for s in signs) or all(s < 0 for s in signs)


def estimate_focal_px(
    pts_m: np.ndarray, pts_px: np.ndarray, width: int, height: int
) -> float:
    """Estimate camera focal length in pixels from a planar floor rectangle homography."""
    centered = pts_px.astype(np.float64).copy()
    centered[:, 0] -= width / 2.0
    centered[:, 1] -= height / 2.0
    try:
        hm, _ = cv2.findHomography(pts_m, centered)
    except cv2.error:
        return width * 0.85

    if hm is None or abs(float(hm[2, 2])) < 1e-9:
        return width * 0.85

    hm /= hm[2, 2]
    h1, h2 = hm[:, 0], hm[:, 1]
    pairs = [
        (abs(h1[2] * h2[2]), -(h1[0] * h2[0] + h1[1] * h2[1]), h1[2] * h2[2]),
        (
            abs(h1[2] ** 2 - h2[2] ** 2),
            -((h1[0] ** 2 + h1[1] ** 2) - (h2[0] ** 2 + h2[1] ** 2)),
            h1[2] ** 2 - h2[2] ** 2,
        ),
    ]
    valid = [
        (w, math.sqrt(num / den))
        for w, num, den in pairs
        if w > 1e-7 and abs(den) > 1e-12 and (num / den) > 0
    ]
    if not valid:
        return width * 0.85

    valid.sort(reverse=True)
    f_min = (height / 2.0) / math.tan(math.radians(45.0))
    f_max = (height / 2.0) / math.tan(math.radians(15.0))
    return float(np.clip(valid[0][1], f_min, f_max))


def basis_to_euler_godot(rot_matrix: np.ndarray) -> tuple[float, float, float]:
    """Convert a 3x3 rotation matrix to Godot Euler angles (pitch, yaw, roll in degrees)."""
    pitch = math.asin(-max(-1.0, min(1.0, float(rot_matrix[1, 2]))))
    if math.cos(pitch) > 1e-6:
        yaw = math.atan2(float(rot_matrix[0, 2]), float(rot_matrix[2, 2]))
        roll = math.atan2(float(rot_matrix[1, 0]), float(rot_matrix[1, 1]))
    else:
        yaw = math.atan2(-float(rot_matrix[2, 0]), float(rot_matrix[0, 0]))
        roll = 0.0
    return (math.degrees(pitch), math.degrees(yaw), math.degrees(roll))


def compute_godot_calibration(
    pts_px: np.ndarray,
    focal_px: float,
    width: int,
    height: int,
    zone_width_m: float,
    zone_length_m: float,
) -> dict | None:
    """Compute Godot camera FOV, position, rotation and 3D bounding box projection."""
    hw = zone_width_m / 2.0
    hd = zone_length_m / 2.0
    pts_3d = np.array(
        [[-hw, hd, 0], [hw, hd, 0], [hw, -hd, 0], [-hw, -hd, 0]],
        dtype=np.float64,
    )
    k_mat = np.array(
        [[focal_px, 0.0, width / 2.0], [0.0, focal_px, height / 2.0], [0.0, 0.0, 1.0]],
        dtype=np.float64,
    )
    dist_coeffs = np.zeros((4, 1), dtype=np.float64)

    try:
        ok, rvec, tvec = cv2.solvePnP(
            pts_3d,
            pts_px.astype(np.float64),
            k_mat,
            dist_coeffs,
            flags=cv2.SOLVEPNP_IPPE,
        )
    except cv2.error:
        return None
    if not ok:
        return None

    r_ippe, _ = cv2.Rodrigues(rvec)
    axis_map = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], dtype=np.float64)
    r_cv = r_ippe @ axis_map.T
    pos = -r_cv.T @ tvec.reshape(3)
    basis = r_cv.T @ np.diag([1.0, -1.0, -1.0])
    rot_deg = basis_to_euler_godot(basis)
    fov = math.degrees(2.0 * math.atan((height / 2.0) / focal_px))

    box_3d = np.array(
        [
            [-hw, hd, 0.0],
            [hw, hd, 0.0],
            [hw, -hd, 0.0],
            [-hw, -hd, 0.0],
            [-hw, hd, CALIB_BOX_HEIGHT_M],
            [hw, hd, CALIB_BOX_HEIGHT_M],
            [hw, -hd, CALIB_BOX_HEIGHT_M],
            [-hw, -hd, CALIB_BOX_HEIGHT_M],
        ],
        dtype=np.float64,
    )
    try:
        proj, _ = cv2.projectPoints(box_3d, rvec, tvec, k_mat, dist_coeffs)
    except cv2.error:
        return None

    proj_2d = proj.reshape(-1, 2)
    if not np.isfinite(proj_2d).all() or np.max(np.abs(proj_2d)) > 10000.0:
        box_pts = None
    else:
        box_pts = proj_2d.astype(np.int32)

    return {
        "fov": fov,
        "pos": pos,
        "rot": rot_deg,
        "box": box_pts,
    }


def send_calibration_udp(
    sock: socket.socket,
    calib_addr: tuple[str, int],
    calib_data: dict,
    zone_width_m: float,
    zone_length_m: float,
) -> dict:
    """Send Godot camera calibration JSON over UDP and return the serialized dict."""
    pos, rot = calib_data["pos"], calib_data["rot"]
    payload_dict = {
        "fov": round(float(calib_data["fov"]), 4),
        "pos": [round(float(pos[0]), 4), round(float(pos[1]), 4), round(float(pos[2]), 4)],
        "rot": [round(float(rot[0]), 4), round(float(rot[1]), 4), round(float(rot[2]), 4)],
        "zone_size": [round(float(zone_width_m), 4), round(float(zone_length_m), 4)],
    }
    sock.sendto(json.dumps(payload_dict).encode("utf-8"), calib_addr)
    print(
        f"[CALIB -> Godot {calib_addr[0]}:{calib_addr[1]}] "
        f"fov={payload_dict['fov']:.3f} | "
        f"pos=Vector3({payload_dict['pos'][0]:.4f}, {payload_dict['pos'][1]:.4f}, {payload_dict['pos'][2]:.4f}) | "
        f"rot=Vector3({payload_dict['rot'][0]:.3f}, {payload_dict['rot'][1]:.3f}, {payload_dict['rot'][2]:.3f}) | "
        f"zone={payload_dict['zone_size']}"
    )
    return payload_dict


class UnifiedARState:
    """Manages fused 4-corner calibration (2D homography + 3D PnP/FOV), UI buttons, and simulated persons."""

    def __init__(
        self,
        width: int,
        height: int,
        zone_width_m: float = DEFAULT_ZONE_WIDTH_M,
        zone_length_m: float = DEFAULT_ZONE_LENGTH_M,
        initial_acto: int = 1,
        zone_filter: bool = True,
        start_empty_calib: bool = True,
        cameras: list[CameraInfo] | None = None,
        camera_index: int = DEFAULT_CAMERA_INDEX,
    ) -> None:
        self.width = width
        self.height = height
        self.zone_width_m = zone_width_m
        self.zone_length_m = zone_length_m
        self.pts_plane = build_zone_plane(zone_width_m, zone_length_m)
        self.acto = initial_acto
        self.zone_filter = zone_filter

        self.cameras: list[CameraInfo] = cameras or []
        self.camera_index = camera_index
        self.pending_switch_camera: int | None = None

        self.show_interface = True
        self.points: list[list[float]] = []
        self.h_matrix: np.ndarray | None = None
        self.dragging_point = -1
        self.hover_pos: tuple[int, int] | None = None

        self.editing_field: str | None = None
        self.edit_buffer: str = ""

        self.focal_px: float | None = None
        self.focal_manual = False
        self.calib_data: dict | None = None
        self.calib_dirty = True
        self.calib_sent_count = 0
        self.last_calib_sent_ts = 0.0
        self.pending_send_calib = False
        self.status_message = ""
        self.status_message_ts = 0.0

        self.simulated_persons: dict[int, dict] = {}
        self.dragging_simulated_pid = -1

        self.buttons = self._build_buttons()
        if not start_empty_calib:
            self.reset_default_points()
        else:
            self.set_status("Picker activo: clic en 4 esquinas del rectangulo en el suelo")

    def _build_buttons(self) -> list[UIButton]:
        """Lay out top toolbar and bottom zone-size buttons."""
        specs = [
            ("toggle_ui", 74),
            ("toggle_acto", 170),
            ("toggle_zone", 138),
            ("send_calib", 148),
            ("recalibrate", 126),
            ("fov_down", 54),
            ("fov_up", 54),
            ("fov_auto", 64),
            ("switch_cam", 156),
        ]
        max_right = max(320, self.width - (MAP_SIZE + 20) - 20)
        buttons: list[UIButton] = []
        x = 10
        y = 10
        btn_h = 32
        gap = 6
        for action, btn_w in specs:
            if x + btn_w > max_right and x > 10:
                x = 10
                y += btn_h + 6
            buttons.append(UIButton(action, x, y, x + btn_w, y + btn_h))
            x += btn_w + gap

        # Bottom-left panel size controls (requires_ui=True)
        panel_x0 = 10
        panel_y0 = self.height - 132 - 10
        row_y1 = panel_y0 + 8
        row_y2 = row_y1 + 28
        buttons.extend(
            [
                UIButton("edit_width", panel_x0 + 10, row_y1, panel_x0 + 168, row_y2, True),
                UIButton("width_down", panel_x0 + 174, row_y1, panel_x0 + 206, row_y2, True),
                UIButton("width_up", panel_x0 + 210, row_y1, panel_x0 + 242, row_y2, True),
                UIButton("edit_length", panel_x0 + 258, row_y1, panel_x0 + 416, row_y2, True),
                UIButton("length_down", panel_x0 + 422, row_y1, panel_x0 + 454, row_y2, True),
                UIButton("length_up", panel_x0 + 458, row_y1, panel_x0 + 490, row_y2, True),
            ]
        )
        return buttons

    def set_status(self, msg: str) -> None:
        self.status_message = msg
        self.status_message_ts = time.monotonic()

    def reset_default_points(self) -> None:
        pts = DEFAULT_SRC_NORM.copy()
        pts[:, 0] *= float(self.width)
        pts[:, 1] *= float(self.height)
        self.points = [[float(p[0]), float(p[1])] for p in pts]
        self.focal_manual = False
        self.focal_px = None
        self.recalculate_calibration()

    def clear_points_for_recalibration(self) -> None:
        self.points.clear()
        self.h_matrix = None
        self.focal_px = None
        self.focal_manual = False
        self.calib_data = None
        self.calib_dirty = True
        self.dragging_point = -1
        self.set_status("Haz clic en las 4 esquinas del rectangulo en el suelo")

    def recalculate_calibration(self) -> None:
        """Recompute both 2D zone homography and 3D Godot PnP pose/FOV from the 4 corners."""
        if len(self.points) != 4:
            self.h_matrix = None
            self.calib_data = None
            return

        pts_32 = np.array(self.points, dtype=np.float32)
        if not is_valid_quad(pts_32):
            return

        try:
            self.h_matrix = cv2.getPerspectiveTransform(pts_32, DST_PTS)
        except cv2.error:
            self.h_matrix = None

        pts_64 = np.array(self.points, dtype=np.float64)
        if not self.focal_manual or self.focal_px is None:
            self.focal_px = estimate_focal_px(
                self.pts_plane, pts_64, self.width, self.height
            )

        self.calib_data = compute_godot_calibration(
            pts_64,
            self.focal_px,
            self.width,
            self.height,
            self.zone_width_m,
            self.zone_length_m,
        )
        self.calib_dirty = True

    def adjust_focal(self, factor: float) -> None:
        if len(self.points) != 4:
            self.set_status("Marca las 4 esquinas antes de ajustar FOV")
            return
        if self.focal_px is None:
            self.recalculate_calibration()
        if self.focal_px is None:
            return
        f_min = (self.height / 2.0) / math.tan(math.radians(55.0))
        f_max = (self.height / 2.0) / math.tan(math.radians(10.0))
        self.focal_px = float(np.clip(self.focal_px * factor, f_min, f_max))
        self.focal_manual = True
        self.recalculate_calibration()

    def reset_auto_focal(self) -> None:
        if len(self.points) != 4:
            return
        self.focal_manual = False
        self.focal_px = None
        self.recalculate_calibration()
        self.set_status("FOV re-estimado automaticamente")

    def set_zone_size(self, width_m: float, length_m: float) -> None:
        """Update physical rectangle dimensions (meters) and recompute calibration."""
        self.zone_width_m = round(float(np.clip(width_m, 0.2, 50.0)), 3)
        self.zone_length_m = round(float(np.clip(length_m, 0.2, 50.0)), 3)
        self.pts_plane = build_zone_plane(self.zone_width_m, self.zone_length_m)
        if len(self.points) == 4:
            self.recalculate_calibration()
        else:
            self.calib_dirty = True
        self.set_status(
            f"Medidas actualizadas: Ancho={self.zone_width_m:.2f}m x Largo={self.zone_length_m:.2f}m"
        )

    def adjust_zone_size(self, dw: float, dl: float) -> None:
        self.set_zone_size(self.zone_width_m + dw, self.zone_length_m + dl)

    def start_edit_field(self, field: str) -> None:
        """Begin inline numeric editing in the OpenCV UI for 'width' or 'length'."""
        self.editing_field = field
        val = self.zone_width_m if field == "width" else self.zone_length_m
        self.edit_buffer = f"{val:.2f}".rstrip("0").rstrip(".") or "1"
        label = "ANCHO" if field == "width" else "LARGO"
        self.set_status(f"Editando {label}: escribe valor y pulsa ENTER (ESC cancela)")

    def handle_edit_key(self, key: int) -> bool:
        """Process a keystroke while inline size editing is active. Returns True if consumed."""
        if self.editing_field is None:
            return False

        if key == 27:  # ESC cancels editing
            self.editing_field = None
            self.edit_buffer = ""
            self.set_status("Edicion cancelada")
            return True

        if key in (10, 13):  # ENTER commits editing
            try:
                val = float(self.edit_buffer.replace(",", "."))
                if val <= 0.0:
                    raise ValueError
            except ValueError:
                self.set_status("Valor invalido (usa un numero > 0)")
                self.editing_field = None
                self.edit_buffer = ""
                return True

            if self.editing_field == "width":
                self.set_zone_size(val, self.zone_length_m)
            else:
                self.set_zone_size(self.zone_width_m, val)
            self.editing_field = None
            self.edit_buffer = ""
            return True

        if key in (8, 127):  # Backspace
            self.edit_buffer = self.edit_buffer[:-1]
            return True

        ch = chr(key) if 32 <= key <= 126 else ""
        if ch.isdigit():
            if len(self.edit_buffer) < 8:
                self.edit_buffer += ch
            return True
        if ch in (".", ",") and "." not in self.edit_buffer:
            self.edit_buffer = (self.edit_buffer or "0") + "."
            return True

        return True

    def request_send_calibration(self) -> None:
        if self.calib_data is None:
            self.set_status("Calibracion incompleta: faltan esquinas validas")
            print("[CALIB] No se pudo enviar: faltan 4 esquinas validas.")
            return
        self.pending_send_calib = True

    def mark_calibration_sent(self) -> None:
        self.calib_dirty = False
        self.calib_sent_count += 1
        self.last_calib_sent_ts = time.monotonic()
        self.pending_send_calib = False
        self.set_status(f"Calibracion enviada a Godot (#{self.calib_sent_count})")

    def pixel_to_map(self, px: float, py: float) -> tuple[float, float] | None:
        if self.h_matrix is None:
            return None
        pt = np.array([[[px, py]]], dtype=np.float32)
        mapped = cv2.perspectiveTransform(pt, self.h_matrix)
        gx, gz = float(mapped[0][0][0]), float(mapped[0][0][1])
        if 0.0 <= gx <= MAP_SIZE and 0.0 <= gz <= MAP_SIZE:
            return gx, gz
        return None

    def map_to_pct(self, gx: float, gz: float) -> tuple[float, float]:
        return (gx / MAP_SIZE) * 100.0, (gz / MAP_SIZE) * 100.0

    def pct_to_pixel(self, pct_x: float, pct_z: float) -> tuple[int, int] | None:
        if self.h_matrix is None:
            return None
        ok, inv_h = cv2.invert(self.h_matrix)
        if not ok:
            return None
        map_x = (pct_x / 100.0) * MAP_SIZE
        map_y = (pct_z / 100.0) * MAP_SIZE
        pt = np.array([[[map_x, map_y]]], dtype=np.float32)
        mapped = cv2.perspectiveTransform(pt, inv_h)
        return int(mapped[0][0][0]), int(mapped[0][0][1])

    def find_nearest_simulated(self, x: int, y: int) -> int | None:
        best_pid = None
        best_dist = float("inf")
        for pid, person in self.simulated_persons.items():
            px_py = self.pct_to_pixel(person["x"], person["z"])
            if px_py is None:
                continue
            px, py = px_py
            dist = float(np.hypot(x - px, y - py))
            if dist < 20.0 and dist < best_dist:
                best_dist = dist
                best_pid = pid
        return best_pid

    def create_simulated(self, pct_x: float, pct_z: float) -> int | None:
        for pid in range(10, 50):
            if pid not in self.simulated_persons:
                for p in self.simulated_persons.values():
                    p["selected"] = False
                self.simulated_persons[pid] = {
                    "x": pct_x,
                    "z": pct_z,
                    "state": STATE_IDLE,
                    "color": POSE_COLORS[(pid - 10) % len(POSE_COLORS)],
                    "selected": True,
                }
                return pid
        return None

    def delete_selected_simulated(self) -> None:
        for pid in list(self.simulated_persons.keys()):
            if self.simulated_persons[pid].get("selected", False):
                del self.simulated_persons[pid]
                break

    def set_selected_state(self, state: str) -> None:
        for person in self.simulated_persons.values():
            if person.get("selected", False):
                person["state"] = state
                break

    def request_switch_next_camera(self) -> None:
        # Mark -1 to trigger live re-scan + cycle to next active camera in run().
        self.pending_switch_camera = -1

    def _handle_button_click(self, action: str) -> None:
        if action == "toggle_ui":
            self.show_interface = not self.show_interface
        elif action == "toggle_acto":
            self.acto = 2 if self.acto == 1 else 1
            print(f"Cambio manual a ACTO {self.acto}")
        elif action == "toggle_zone":
            self.zone_filter = not self.zone_filter
            modo = "SOLO AREA" if self.zone_filter else "TODOS"
            print(f"Filtro de zona: {modo}")
        elif action == "send_calib":
            self.request_send_calibration()
        elif action == "recalibrate":
            if len(self.points) < 4:
                self.reset_default_points()
                self.set_status("Trapecio restaurado a valores por defecto")
            else:
                self.clear_points_for_recalibration()
        elif action == "fov_down":
            self.adjust_focal(0.98)
        elif action == "fov_up":
            self.adjust_focal(1.02)
        elif action == "fov_auto":
            self.reset_auto_focal()
        elif action == "switch_cam":
            self.request_switch_next_camera()
        elif action == "edit_width":
            self.start_edit_field("width")
        elif action == "width_down":
            self.adjust_zone_size(-0.1, 0.0)
        elif action == "width_up":
            self.adjust_zone_size(0.1, 0.0)
        elif action == "edit_length":
            self.start_edit_field("length")
        elif action == "length_down":
            self.adjust_zone_size(0.0, -0.1)
        elif action == "length_up":
            self.adjust_zone_size(0.0, 0.1)

    def on_mouse(self, event: int, x: int, y: int, _flags: int, _param: object) -> None:
        if event == cv2.EVENT_LBUTTONDOWN:
            for btn in self.buttons:
                if btn.contains(x, y) and (not btn.requires_ui or self.show_interface):
                    self._handle_button_click(btn.action)
                    return

            if self.editing_field is not None:
                self.editing_field = None
                self.edit_buffer = ""

            if len(self.points) < 4:
                cx = float(np.clip(x, 0, self.width - 1))
                cy = float(np.clip(y, 0, self.height - 1))
                self.points.append([cx, cy])
                if len(self.points) == 4:
                    self.recalculate_calibration()
                    if self.calib_data is not None:
                        self.set_status("4 esquinas listas. Ajusta si deseas y pulsa ENVIAR CALIB")
                    else:
                        self.set_status("Cuadrilatero invalido: arrastra esquinas o pulsa R")
                return

            sim_pid = self.find_nearest_simulated(x, y)
            if sim_pid is not None:
                for p in self.simulated_persons.values():
                    p["selected"] = False
                self.simulated_persons[sim_pid]["selected"] = True
                self.dragging_simulated_pid = sim_pid
                return

            for i, pt in enumerate(self.points):
                if np.hypot(x - pt[0], y - pt[1]) < DRAG_RADIUS:
                    self.dragging_point = i
                    return

            map_coords = self.pixel_to_map(float(x), float(y))
            if map_coords is not None:
                pct_x, pct_z = self.map_to_pct(*map_coords)
                self.create_simulated(pct_x, pct_z)

        elif event == cv2.EVENT_MOUSEMOVE:
            self.hover_pos = (x, y)
            if self.dragging_simulated_pid >= 0:
                map_coords = self.pixel_to_map(float(x), float(y))
                if (
                    map_coords is not None
                    and self.dragging_simulated_pid in self.simulated_persons
                ):
                    pct_x, pct_z = self.map_to_pct(*map_coords)
                    self.simulated_persons[self.dragging_simulated_pid]["x"] = pct_x
                    self.simulated_persons[self.dragging_simulated_pid]["z"] = pct_z
            elif self.dragging_point >= 0 and self.dragging_point < len(self.points):
                cx = float(np.clip(x, 0, self.width - 1))
                cy = float(np.clip(y, 0, self.height - 1))
                self.points[self.dragging_point] = [cx, cy]
                self.recalculate_calibration()

        elif event == cv2.EVENT_LBUTTONUP:
            self.dragging_point = -1
            self.dragging_simulated_pid = -1

        elif event == cv2.EVENT_RBUTTONDOWN:
            sim_pid = self.find_nearest_simulated(x, y)
            if sim_pid is not None:
                del self.simulated_persons[sim_pid]


def ensure_model(model_path: Path = DEFAULT_MODEL_PATH) -> Path:
    """Download pose_landmarker_lite.task if it does not exist yet."""
    if model_path.exists():
        return model_path

    model_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"Descargando modelo en {model_path}...")
    urllib.request.urlretrieve(MODEL_URL, model_path)
    return model_path


def create_landmarker(model_path: Path, num_poses: int = 5) -> vision.PoseLandmarker:
    """Create a MediaPipe PoseLandmarker with segmentation masks enabled."""
    options = vision.PoseLandmarkerOptions(
        base_options=python.BaseOptions(model_asset_path=str(model_path)),
        running_mode=vision.RunningMode.VIDEO,
        num_poses=num_poses,
        output_segmentation_masks=True,
    )
    return vision.PoseLandmarker.create_from_options(options)


def _query_v4l2_caps(device_path: Path) -> tuple[str, str, bool, bool] | None:
    """Query V4L2 VIDIOC_QUERYCAP directly to distinguish capture, metadata, and loopback nodes."""
    try:
        import fcntl
    except ImportError:
        return None

    vidioc_querycap = 0x80685600
    v4l2_cap_video_capture = 0x00000001
    v4l2_cap_video_output = 0x00000002
    v4l2_cap_device_caps = 0x80000000

    try:
        fd = os.open(str(device_path), os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        return None

    try:
        buf = bytearray(104)
        fcntl.ioctl(fd, vidioc_querycap, buf)
        driver_b, card_b, _bus_b, _ver, caps, dev_caps = struct.unpack(
            "16s32s32sIII", buf[:92]
        )
        eff_caps = dev_caps if (caps & v4l2_cap_device_caps) else caps
        driver = driver_b.split(b"\x00", 1)[0].decode("utf-8", errors="ignore").strip()
        card = card_b.split(b"\x00", 1)[0].decode("utf-8", errors="ignore").strip()
        has_capture = bool(eff_caps & v4l2_cap_video_capture)
        has_output = bool(eff_caps & v4l2_cap_video_output)
        return driver, card, has_capture, has_output
    except OSError:
        return None
    finally:
        os.close(fd)


def _linux_v4l2_devices() -> list[tuple[int, str, str, bool, bool]]:
    """Return sorted V4L2 video devices: (index, driver, card, has_capture, has_output)."""
    devices: list[tuple[int, str, str, bool, bool]] = []
    for entry in Path("/dev").glob("video*"):
        suffix = entry.name.removeprefix("video")
        if not suffix.isdigit():
            continue
        idx = int(suffix)
        caps = _query_v4l2_caps(entry)
        if caps is None:
            continue
        driver, card, has_capture, has_output = caps
        if not has_capture and not has_output:
            # Skip pure UVC metadata nodes (e.g. /dev/video1)
            continue
        devices.append((idx, driver, card or f"Video {idx}", has_capture, has_output))
    devices.sort(key=lambda item: item[0])
    return devices


def _configure_capture(
    cap: cv2.VideoCapture,
    width: int,
    height: int,
    fps: int,
    use_mjpg: bool,
) -> tuple[int, int, float]:
    """Apply MJPG (optional), buffer size, resolution and FPS, returning negotiated values."""
    if use_mjpg:
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    cap.set(cv2.CAP_PROP_FPS, fps)
    actual_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    actual_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    actual_fps = float(cap.get(cv2.CAP_PROP_FPS))
    return actual_w, actual_h, actual_fps


def _open_raw_capture(camera_index: int) -> cv2.VideoCapture:
    if sys.platform.startswith("linux"):
        return cv2.VideoCapture(camera_index, cv2.CAP_V4L2)
    return cv2.VideoCapture(camera_index)


def discover_cameras(
    target_width: int,
    target_height: int,
    target_fps: int,
    use_mjpg: bool = True,
    max_probe: int = 12,
) -> list[CameraInfo]:
    """Probe available capture devices and report capabilities (including idle v4l2loopback)."""
    cameras: list[CameraInfo] = []
    has_logging = hasattr(cv2, "utils") and hasattr(cv2.utils, "logging")
    prev_log_level = cv2.utils.logging.getLogLevel() if has_logging else None
    if has_logging:
        cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_SILENT)
    try:
        if sys.platform.startswith("linux"):
            v4l_devs = _linux_v4l2_devices()
            for idx, driver, card, has_capture, has_output in v4l_devs:
                if not has_capture:
                    if has_output:
                        cameras.append(
                            CameraInfo(
                                index=idx,
                                name=card,
                                width=0,
                                height=0,
                                fps=0.0,
                                supports_mjpg=False,
                                active=False,
                                driver=driver,
                            )
                        )
                    continue

                cap = _open_raw_capture(idx)
                if not cap.isOpened():
                    cap.release()
                    continue
                mjpg_used = use_mjpg
                w, h, fps = _configure_capture(
                    cap, target_width, target_height, target_fps, mjpg_used
                )
                if (w <= 0 or h <= 0) and mjpg_used:
                    cap.release()
                    cap = _open_raw_capture(idx)
                    mjpg_used = False
                    if cap.isOpened():
                        w, h, fps = _configure_capture(
                            cap, target_width, target_height, target_fps, False
                        )
                cap.release()
                if w > 0 and h > 0:
                    cameras.append(
                        CameraInfo(
                            index=idx,
                            name=card,
                            width=w,
                            height=h,
                            fps=fps,
                            supports_mjpg=mjpg_used,
                            active=True,
                            driver=driver,
                        )
                    )
        else:
            for idx in range(max_probe):
                cap = _open_raw_capture(idx)
                if not cap.isOpened():
                    cap.release()
                    continue
                mjpg_used = use_mjpg
                w, h, fps = _configure_capture(
                    cap, target_width, target_height, target_fps, mjpg_used
                )
                cap.release()
                if w > 0 and h > 0:
                    cameras.append(
                        CameraInfo(
                            index=idx,
                            name=f"Camara {idx}",
                            width=w,
                            height=h,
                            fps=fps,
                            supports_mjpg=mjpg_used,
                            active=True,
                        )
                    )
    finally:
        if has_logging and prev_log_level is not None:
            cv2.utils.logging.setLogLevel(prev_log_level)

    return cameras


def prompt_camera_choice(
    cameras: list[CameraInfo],
    default_index: int,
    target_width: int,
    target_height: int,
    target_fps: int,
    use_mjpg: bool,
) -> tuple[int, list[CameraInfo]]:
    """Display detected cameras and let the user pick one (supporting re-scan for loopback cams)."""
    current_cams = cameras
    current_default = default_index

    while True:
        active_cams = [c for c in current_cams if c.active]
        if not current_cams:
            return current_default, current_cams

        print("Camaras disponibles:")
        for cam in current_cams:
            if cam.active:
                tag = " (por defecto)" if cam.index == current_default else ""
                fmt = "MJPG" if cam.supports_mjpg else "RAW"
                print(
                    f"  [{cam.index}] {cam.name} — {cam.width}x{cam.height} @ {cam.fps:.0f}fps ({fmt}){tag}"
                )
            else:
                print(
                    f"  [{cam.index}] {cam.name} (/dev/video{cam.index}) — sin emisor activo "
                    f"(inicia la app/stream y escribe 'r' para reescanear)"
                )

        valid_active = {c.index for c in active_cams}
        valid_inactive = {c.index for c in current_cams if not c.active}
        try:
            raw = input(
                f"Selecciona camara (Enter={current_default}, 'r'=reescanear): "
            ).strip()
        except EOFError:
            return current_default, current_cams

        if raw.lower() == "r":
            current_cams = discover_cameras(
                target_width, target_height, target_fps, use_mjpg=use_mjpg
            )
            active_ids = [c.index for c in current_cams if c.active]
            if active_ids and current_default not in active_ids:
                current_default = active_ids[0]
            continue

        if not raw:
            return current_default, current_cams

        try:
            chosen = int(raw)
        except ValueError:
            print(f"Ingresa un indice valido ({sorted(valid_active)}) o 'r' para reescanear.")
            continue

        if chosen in valid_inactive:
            print(
                f"Aviso: /dev/video{chosen} ({next(c.name for c in current_cams if c.index == chosen)}) "
                "esta en modo salida sin emisor activo. Conecta AndroidCam/DroidCam/scrcpy y escribe 'r'."
            )
            continue

        if chosen in valid_active or chosen >= 0:
            return chosen, current_cams


def open_camera(
    camera_index: int,
    width: int,
    height: int,
    fps: int,
    use_mjpg: bool = True,
) -> cv2.VideoCapture:
    """Open camera configured for its highest supported matching resolution and MJPG when supported."""
    cap = _open_raw_capture(camera_index)
    if not cap.isOpened():
        return cap

    actual_w, actual_h, actual_fps = _configure_capture(cap, width, height, fps, use_mjpg)
    if (actual_w <= 0 or actual_h <= 0) and use_mjpg:
        cap.release()
        cap = _open_raw_capture(camera_index)
        if not cap.isOpened():
            return cap
        actual_w, actual_h, actual_fps = _configure_capture(cap, width, height, fps, False)

    print(
        f"Camara {camera_index} abierta: {actual_w}x{actual_h} @ {actual_fps:.1f} fps "
        f"(objetivo {width}x{height})"
    )
    return cap


def prepare_clean_frame(
    frame: np.ndarray, width: int, height: int, flip: bool
) -> np.ndarray:
    """Normalize frame size with high-quality interpolation and optional mirror flip."""
    src_h, src_w = frame.shape[:2]
    if (src_w, src_h) != (width, height):
        interp = (
            cv2.INTER_AREA
            if (src_w > width or src_h > height)
            else cv2.INTER_LANCZOS4
        )
        frame = cv2.resize(frame, (width, height), interpolation=interp)
    if flip:
        frame = cv2.flip(frame, 1)
    return np.ascontiguousarray(frame)


def get_body_state(landmarks: list) -> tuple[str, bool]:
    """Infer simple body gesture state and whether a hand is raised."""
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
    """Return pixel midpoint of both ankles if landmarks are available."""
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
    """Assign a persistent ID and apply exponential smoothing to zone coordinates."""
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


def build_cutout_rgba(
    rgba_full: np.ndarray,
    segmentation_masks: list | None,
    allowed_indices: list[int],
    threshold: float,
    feather_px: int,
) -> np.ndarray:
    """Build smooth transparent RGBA cutout for the allowed person indices."""
    height, width = rgba_full.shape[:2]
    if not segmentation_masks or not allowed_indices:
        return np.zeros((height, width, 4), dtype=np.uint8)

    selected_masks = [
        np.squeeze(segmentation_masks[i].numpy_view())
        for i in allowed_indices
        if i < len(segmentation_masks)
    ]
    if not selected_masks:
        return np.zeros((height, width, 4), dtype=np.uint8)

    combined = np.maximum.reduce(selected_masks).astype(np.float32)
    if combined.shape[:2] != (height, width):
        combined = cv2.resize(combined, (width, height), interpolation=cv2.INTER_CUBIC)

    if feather_px > 0:
        # Soft ramp preserves MediaPipe probability gradients instead of hard-staircasing edges.
        low = max(0.0, threshold - 0.08)
        high = min(1.0, threshold + 0.08)
        span = max(high - low, 1e-4)
        t = np.clip((combined - low) / span, 0.0, 1.0)
        soft_mask = t * t * (3.0 - 2.0 * t)
        kernel = feather_px * 2 + 1
        alpha_float = cv2.GaussianBlur(soft_mask, (kernel, kernel), 0)
    else:
        alpha_float = (combined >= threshold).astype(np.float32)

    alpha = np.clip(alpha_float * 255.0, 0, 255).astype(np.uint8)
    cutout = rgba_full.copy()
    cutout[alpha == 0, :3] = 0
    cutout[:, :, 3] = alpha
    return cutout


def write_shm_frame(rgba: np.ndarray, shm_raw: Path, shm_tmp: Path) -> None:
    """Write an RGBA frame atomically to /dev/shm."""
    with open(shm_tmp, "wb") as f:
        f.write(rgba.tobytes())
    os.replace(shm_tmp, shm_raw)


def build_person_canvas(
    rgba_cutout: np.ndarray,
    canvas_size: int = PERSON_CANVAS,
    margin: float = PERSON_MARGIN,
) -> tuple[np.ndarray, dict]:
    """Tight-crop the segmented person into a fixed square canvas for Acto 2."""
    canvas = np.zeros((canvas_size, canvas_size, 4), dtype=np.uint8)
    alpha = rgba_cutout[:, :, 3]
    ys, xs = np.nonzero(alpha > 8)
    if ys.size == 0:
        return canvas, {"visible": False, "fill": 0.0, "aspect": 0.0}

    x0, x1 = int(xs.min()), int(xs.max()) + 1
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    crop = rgba_cutout[y0:y1, x0:x1]
    crop_h, crop_w = crop.shape[:2]

    scale = min(
        canvas_size * margin / float(crop_w),
        canvas_size * margin / float(crop_h),
    )
    new_w = max(1, round(crop_w * scale))
    new_h = max(1, round(crop_h * scale))

    rgb = crop[:, :, :3].astype(np.float32)
    a = crop[:, :, 3:4].astype(np.float32) / 255.0
    prem = cv2.resize(rgb * a, (new_w, new_h), interpolation=cv2.INTER_AREA)
    a_small = cv2.resize(a, (new_w, new_h), interpolation=cv2.INTER_AREA)
    if a_small.ndim == 2:
        a_small = a_small[:, :, None]
    rgb_small = prem / np.maximum(a_small, 1e-6)
    rgba_small = np.concatenate(
        [np.clip(rgb_small, 0, 255), np.clip(a_small * 255.0, 0, 255)],
        axis=2,
    ).astype(np.uint8)

    px = (canvas_size - new_w) // 2
    py = canvas_size - new_h
    canvas[py : py + new_h, px : px + new_w] = rgba_small

    meta = {
        "visible": True,
        "fill": round(new_h / float(canvas_size), 4),
        "aspect": round(new_w / float(new_h), 4),
    }
    return canvas, meta


def poll_udp_commands(
    recv_sock: socket.socket, ui: UnifiedARState
) -> None:
    """Read all pending non-blocking UDP commands (ACTO_1, ACTO_2, CALIB)."""
    while True:
        try:
            data, _ = recv_sock.recvfrom(256)
        except BlockingIOError:
            break

        cmd = data.decode("utf-8", errors="ignore").strip().upper()
        if cmd in ("1", "ACTO_1", "ACTO1"):
            if ui.acto != 1:
                print("Cambio a ACTO 1 (camara completa)")
            ui.acto = 1
        elif cmd in ("2", "ACTO_2", "ACTO2"):
            if ui.acto != 2:
                print("Cambio a ACTO 2 (segmentando solo personas en zona)")
            ui.acto = 2
        elif cmd in ("CALIB", "SEND_CALIB"):
            ui.request_send_calibration()


def create_minimap() -> np.ndarray:
    minimap = np.zeros((MAP_SIZE + 40, MAP_SIZE + 20, 3), dtype=np.uint8)
    cv2.rectangle(minimap, (10, 30), (MAP_SIZE + 10, MAP_SIZE + 30), (0, 255, 0), 2)
    cv2.putText(
        minimap,
        "MINIMAPA GODOT",
        (10, 20),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.5,
        (255, 255, 255),
        1,
        cv2.LINE_AA,
    )
    return minimap


def draw_stick_figure(
    frame: np.ndarray, landmarks: list, color: tuple[int, int, int]
) -> None:
    h, w = frame.shape[:2]
    for a, b in POSE_CONNECTIONS:
        if a < len(landmarks) and b < len(landmarks):
            p1 = (int(landmarks[a].x * w), int(landmarks[a].y * h))
            p2 = (int(landmarks[b].x * w), int(landmarks[b].y * h))
            cv2.line(frame, p1, p2, color, 2, cv2.LINE_AA)


def _draw_button(
    frame: np.ndarray,
    btn: UIButton,
    label: str,
    bg_color: tuple[int, int, int],
    border_color: tuple[int, int, int] = (255, 255, 255),
) -> None:
    cv2.rectangle(frame, (btn.x1, btn.y1), (btn.x2, btn.y2), bg_color, -1)
    cv2.rectangle(frame, (btn.x1, btn.y1), (btn.x2, btn.y2), border_color, 1)
    cv2.putText(
        frame,
        label,
        (btn.x1 + 8, btn.y1 + 21),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.46,
        (255, 255, 255),
        1,
        cv2.LINE_AA,
    )


def _draw_toolbar(frame: np.ndarray, ui: UnifiedARState) -> None:
    now = time.monotonic()
    recently_sent = (now - ui.last_calib_sent_ts) < 2.0

    for btn in ui.buttons:
        if btn.action == "toggle_ui":
            label = "UI: ON" if ui.show_interface else "UI: OFF"
            color = (0, 110, 220) if ui.show_interface else (0, 170, 90)
            _draw_button(frame, btn, label, color)
        elif btn.action == "toggle_acto":
            label = "ACTO 1: CAMARA" if ui.acto == 1 else "ACTO 2: RECORTE"
            color = (0, 140, 0) if ui.acto == 1 else (180, 105, 0)
            _draw_button(frame, btn, label, color)
        elif btn.action == "toggle_zone":
            label = "ZONA: SOLO AREA" if ui.zone_filter else "ZONA: TODOS"
            color = (170, 115, 0) if ui.zone_filter else (150, 0, 150)
            _draw_button(frame, btn, label, color)
        elif btn.action == "send_calib":
            if ui.calib_data is None:
                label = "ENVIAR CALIB"
                color = (70, 70, 70)
                border = (140, 140, 140)
            elif recently_sent:
                label = "CALIB ENVIADA!"
                color = (0, 170, 60)
                border = (180, 255, 180)
            elif ui.calib_dirty:
                label = "ENVIAR CALIB *"
                color = (190, 110, 0)
                border = (0, 255, 255)
            else:
                label = "ENVIAR CALIB"
                color = (0, 145, 155)
                border = (255, 255, 255)
            _draw_button(frame, btn, label, color, border)
        elif btn.action == "recalibrate":
            if len(ui.points) < 4:
                _draw_button(frame, btn, "USAR DEFECTO", (95, 95, 160))
            else:
                _draw_button(frame, btn, "RECALIBRAR", (50, 70, 165))
        elif btn.action == "fov_down":
            _draw_button(frame, btn, "FOV -", (65, 65, 65))
        elif btn.action == "fov_up":
            _draw_button(frame, btn, "FOV +", (65, 65, 65))
        elif btn.action == "fov_auto":
            color = (45, 120, 45) if not ui.focal_manual else (110, 90, 40)
            _draw_button(frame, btn, "AUTO", color)
        elif btn.action == "switch_cam":
            cam_info = next((c for c in ui.cameras if c.index == ui.camera_index), None)
            label = cam_info.short_label() if cam_info is not None else f"CAM {ui.camera_index}"
            _draw_button(frame, btn, label, (85, 55, 130), (210, 170, 255))
        elif btn.action == "edit_width":
            if ui.editing_field == "width":
                label = f"Ancho: {ui.edit_buffer}_"
                _draw_button(frame, btn, label, (30, 95, 140), (0, 255, 255))
            else:
                _draw_button(frame, btn, f"Ancho: {ui.zone_width_m:.2f}m", (45, 70, 90), (140, 210, 255))
        elif btn.action == "width_down":
            _draw_button(frame, btn, "-", (65, 65, 85))
        elif btn.action == "width_up":
            _draw_button(frame, btn, "+", (65, 65, 85))
        elif btn.action == "edit_length":
            if ui.editing_field == "length":
                label = f"Largo: {ui.edit_buffer}_"
                _draw_button(frame, btn, label, (30, 95, 140), (0, 255, 255))
            else:
                _draw_button(frame, btn, f"Largo: {ui.zone_length_m:.2f}m", (45, 70, 90), (140, 210, 255))
        elif btn.action == "length_down":
            _draw_button(frame, btn, "-", (65, 65, 85))
        elif btn.action == "length_up":
            _draw_button(frame, btn, "+", (65, 65, 85))


def _draw_telemetry_panel(frame: np.ndarray, ui: UnifiedARState) -> None:
    h, w = frame.shape[:2]
    panel_w = min(690, w - 20)
    panel_h = 132
    x0, y0 = 10, h - panel_h - 10
    x1, y1 = x0 + panel_w, y0 + panel_h

    overlay = frame.copy()
    cv2.rectangle(overlay, (x0, y0), (x1, y1), (0, 0, 0), -1)
    cv2.addWeighted(overlay, 0.65, frame, 0.35, 0, frame)
    cv2.rectangle(frame, (x0, y0), (x1, y1), (90, 90, 90), 1)

    cv2.putText(
        frame,
        "(clic o [W]/[L] editar)" if ui.editing_field is None else "ENTER guarda | ESC cancela",
        (x0 + 498, y0 + 27),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.42,
        (0, 255, 255) if ui.editing_field is not None else (180, 215, 235),
        1,
        cv2.LINE_AA,
    )

    if ui.calib_data is not None:
        pos = ui.calib_data["pos"]
        rot = ui.calib_data["rot"]
        fov = ui.calib_data["fov"]
        fov_mode = "Manual" if ui.focal_manual else "Auto"
        line1 = (
            f"FOV({fov_mode}): {fov:.2f} | "
            f"Pos(m): X={pos[0]:.3f} Y={pos[1]:.3f} Z={pos[2]:.3f} | "
            f"Rot: ({rot[0]:.1f}, {rot[1]:.1f}, {rot[2]:.1f})"
        )
        if ui.calib_sent_count == 0:
            send_status = "SIN ENVIAR (pulsa ENVIAR CALIB o [S])"
            status_color = (0, 220, 255)
        elif ui.calib_dirty:
            send_status = f"MODIFICADA - pulsa ENVIAR CALIB (envios: {ui.calib_sent_count})"
            status_color = (0, 200, 255)
        else:
            send_status = f"ENVIADA a Godot (#{ui.calib_sent_count})"
            status_color = (80, 255, 140)
    else:
        line1 = f"Picker activo ({len(ui.points)}/4 esquinas) | Zona: {ui.zone_width_m:.2f}m x {ui.zone_length_m:.2f}m"
        send_status = "Calibracion pendiente"
        status_color = (0, 200, 255)

    line2 = f"Zona: {ui.zone_width_m:.2f}m x {ui.zone_length_m:.2f}m | {send_status}"
    line3 = "[S] Enviar | [R] Picker 4 pts | [W/L] Tam | [C] Cam | [+/-] FOV | [A] Acto | [H] UI | [Q] Salir"

    cv2.putText(frame, line1, (x0 + 10, y0 + 60), cv2.FONT_HERSHEY_SIMPLEX, 0.47, (0, 255, 190), 1, cv2.LINE_AA)
    cv2.putText(frame, line2, (x0 + 10, y0 + 88), cv2.FONT_HERSHEY_SIMPLEX, 0.47, status_color, 1, cv2.LINE_AA)
    cv2.putText(frame, line3, (x0 + 10, y0 + 115), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (205, 205, 205), 1, cv2.LINE_AA)


def draw_calibration_ui(
    display_frame: np.ndarray,
    minimap: np.ndarray,
    ui: UnifiedARState,
) -> None:
    """Draw 3D calibration box, interactive picker preview, minimap, simulated persons, and toolbar."""
    h, w = display_frame.shape[:2]

    if ui.show_interface:
        if len(ui.points) == 4:
            pts_int = np.array(ui.points, dtype=np.int32)
            cv2.polylines(display_frame, [pts_int], True, (255, 255, 0), 2, cv2.LINE_AA)

            if ui.calib_data is not None and ui.calib_data["box"] is not None:
                box = ui.calib_data["box"]
                cv2.polylines(display_frame, [box[:4]], True, (0, 255, 0), 2, cv2.LINE_AA)
                cv2.polylines(display_frame, [box[4:]], True, (0, 230, 255), 2, cv2.LINE_AA)
                for i in range(4):
                    cv2.line(
                        display_frame,
                        tuple(box[i]),
                        tuple(box[i + 4]),
                        (0, 190, 255),
                        2,
                        cv2.LINE_AA,
                    )
        else:
            next_idx = len(ui.points)
            banner = (
                f"PICKER: Clic esquina {next_idx + 1}/4 ({CORNER_LABELS[next_idx]}) "
                f"| Ancho={ui.zone_width_m:.2f}m Largo={ui.zone_length_m:.2f}m | [T] Defecto"
            )
            cv2.rectangle(display_frame, (10, 52), (min(w - 240, 820), 86), (0, 0, 0), -1)
            cv2.rectangle(display_frame, (10, 52), (min(w - 240, 820), 86), (0, 200, 255), 1)
            cv2.putText(
                display_frame,
                banner,
                (18, 75),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.52,
                (0, 255, 255),
                1,
                cv2.LINE_AA,
            )

            # Draw placed picker edges and live preview to hovered cursor
            placed_int = [(int(p[0]), int(p[1])) for p in ui.points]
            for i in range(len(placed_int) - 1):
                cv2.line(display_frame, placed_int[i], placed_int[i + 1], (0, 255, 255), 2, cv2.LINE_AA)

            if ui.hover_pos is not None:
                hx, hy = ui.hover_pos
                over_button = any(
                    btn.contains(hx, hy) and (not btn.requires_ui or ui.show_interface)
                    for btn in ui.buttons
                )
                if not over_button and 0 <= hx < w and 0 <= hy < h:
                    if placed_int:
                        cv2.line(display_frame, placed_int[-1], (hx, hy), (255, 255, 0), 1, cv2.LINE_AA)
                    if len(placed_int) == 3:
                        cv2.line(display_frame, (hx, hy), placed_int[0], (255, 255, 0), 1, cv2.LINE_AA)
                    cv2.drawMarker(
                        display_frame,
                        (hx, hy),
                        (0, 255, 255),
                        cv2.MARKER_CROSS,
                        18,
                        1,
                        cv2.LINE_AA,
                    )
                    cv2.putText(
                        display_frame,
                        f"{next_idx + 1}:{CORNER_LABELS[next_idx]}",
                        (hx + 12, hy - 10),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.48,
                        (0, 255, 255),
                        1,
                        cv2.LINE_AA,
                    )

        for i, pt in enumerate(ui.points):
            pt_tuple = (int(pt[0]), int(pt[1]))
            color = (0, 255, 255) if i == ui.dragging_point else (0, 0, 255)
            cv2.circle(display_frame, pt_tuple, 8, color, -1)
            cv2.circle(display_frame, pt_tuple, 9, (255, 255, 255), 1)
            label = f"{i + 1}" if len(ui.points) == 4 else f"{i + 1}:{CORNER_LABELS[i]}"
            cv2.putText(
                display_frame,
                label,
                (pt_tuple[0] + 10, pt_tuple[1] - 10),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (255, 255, 255),
                1,
                cv2.LINE_AA,
            )

        for pid, person in ui.simulated_persons.items():
            px_py = ui.pct_to_pixel(person["x"], person["z"])
            color = person["color"]
            if px_py is not None:
                px, py = px_py
                if 0 <= px < w and 0 <= py < h:
                    if person.get("selected", False):
                        cv2.circle(display_frame, (px, py), 12, color, 3)
                    cv2.circle(display_frame, (px, py), 8, color, -1)
                    cv2.putText(
                        display_frame,
                        f"S{pid}:{person['state']}",
                        (px - 30, py - 15),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.45,
                        color,
                        1,
                        cv2.LINE_AA,
                    )

            mx = int(person["x"] / 100.0 * MAP_SIZE) + 10
            my = int(person["z"] / 100.0 * MAP_SIZE) + 30
            cv2.circle(minimap, (mx, my), 7, color, -1)

        if w >= minimap.shape[1] + 20 and h >= minimap.shape[0] + 20:
            display_frame[
                10 : 10 + minimap.shape[0], w - minimap.shape[1] - 10 : w - 10
            ] = minimap

        _draw_telemetry_panel(display_frame, ui)

    _draw_toolbar(display_frame, ui)

    if ui.status_message and (time.monotonic() - ui.status_message_ts) < 2.5:
        cv2.rectangle(display_frame, (10, 50), (540, 80), (20, 60, 20), -1)
        cv2.rectangle(display_frame, (10, 50), (540, 80), (120, 255, 120), 1)
        cv2.putText(
            display_frame,
            ui.status_message,
            (18, 70),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )


def send_udp_payload(
    send_sock: socket.socket,
    godot_addr: tuple[str, int],
    acto: int,
    poses_payload: list[dict],
    udp_format: str,
    person_meta: dict | None = None,
) -> None:
    if udp_format == "binary":
        for pose in poses_payload:
            if pose.get("in_zone") and "zone_pct" in pose:
                pct_x, pct_z = pose["zone_pct"]
                pid = float(pose["id"])
                state_id = float(STATE_TO_ID.get(pose["state"], 0))
                send_sock.sendto(
                    struct.pack("ffff", float(pct_x), float(pct_z), pid, state_id),
                    godot_addr,
                )
        return

    payload: dict = {"acto": acto, "poses": poses_payload}
    if acto == 2 and person_meta is not None:
        payload["person"] = person_meta
    packet = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    send_sock.sendto(packet, godot_addr)


def prompt_zone_size(default_w: float, default_l: float) -> tuple[float, float]:
    """Prompt in console for rectangle width and length in meters (with safe defaults)."""
    while True:
        try:
            raw_line = input(
                f"Medidas del rectangulo en metros (ancho largo, ej: 2.0 1.5 | Enter={default_w:.2f} {default_l:.2f}): "
            )
        except EOFError:
            return default_w, default_l

        tokens = raw_line.replace(",", " ").split()
        if not tokens:
            return default_w, default_l
        try:
            w = float(tokens[0])
            length = float(tokens[1]) if len(tokens) >= 2 else w
            if w <= 0.0 or length <= 0.0:
                raise ValueError
            return float(np.clip(w, 0.2, 50.0)), float(np.clip(length, 0.2, 50.0))
        except ValueError:
            print("Entrada invalida. Ingresa uno o dos numeros positivos (ej: 2.0 1.5).")


def run(args: argparse.Namespace) -> int:
    zone_width_m = (
        args.zone_width if args.zone_width is not None else DEFAULT_ZONE_WIDTH_M
    )
    zone_length_m = (
        args.zone_length if args.zone_length is not None else DEFAULT_ZONE_LENGTH_M
    )
    should_ask = (
        not args.no_ask_zone
        and not args.headless
        and args.zone_width is None
        and args.zone_length is None
    )
    if should_ask:
        zone_width_m, zone_length_m = prompt_zone_size(zone_width_m, zone_length_m)

    cameras = discover_cameras(
        target_width=args.width,
        target_height=args.height,
        target_fps=args.fps,
        use_mjpg=not args.no_mjpg,
    )
    if args.camera is not None:
        camera_index = args.camera
    else:
        available_ids = [c.index for c in cameras if c.active]
        external_ids = [idx for idx in available_ids if idx != 0]
        if DEFAULT_CAMERA_INDEX in available_ids:
            default_cam = DEFAULT_CAMERA_INDEX
        elif external_ids:
            default_cam = external_ids[0]
        elif 0 in available_ids:
            default_cam = 0
        elif available_ids:
            default_cam = available_ids[0]
        else:
            default_cam = DEFAULT_CAMERA_INDEX

        if not args.no_ask_camera and not args.headless and cameras:
            camera_index, cameras = prompt_camera_choice(
                cameras,
                default_cam,
                args.width,
                args.height,
                args.fps,
                use_mjpg=not args.no_mjpg,
            )
        else:
            camera_index = default_cam

    model_path = ensure_model(args.model)

    cap = open_camera(
        camera_index=camera_index,
        width=args.width,
        height=args.height,
        fps=args.fps,
        use_mjpg=not args.no_mjpg,
    )
    if not cap.isOpened():
        print(
            f"Error: no se pudo abrir la camara (indice {camera_index}).",
            file=sys.stderr,
        )
        return 1

    recv_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    recv_sock.bind(("0.0.0.0", args.listen_port))
    recv_sock.setblocking(False)

    send_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    calib_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    godot_addr = (args.godot_ip, args.godot_port)
    calib_addr = (args.godot_ip, args.calib_port)

    shm_raw: Path | None = None if args.no_shm else args.shm_path
    shm_tmp: Path | None = shm_raw.with_suffix(".tmp") if shm_raw is not None else None
    seg_shm_raw: Path | None = None if args.no_seg_shm else args.seg_shm_path
    seg_shm_tmp: Path | None = (
        seg_shm_raw.with_suffix(".tmp") if seg_shm_raw is not None else None
    )
    person_shm_raw: Path | None = None if args.no_person_shm else args.person_shm_path
    person_shm_tmp: Path | None = (
        person_shm_raw.with_suffix(".tmp") if person_shm_raw is not None else None
    )

    ui = UnifiedARState(
        args.width,
        args.height,
        zone_width_m=zone_width_m,
        zone_length_m=zone_length_m,
        initial_acto=args.acto,
        zone_filter=not args.no_zone_filter,
        start_empty_calib=not args.default_calib,
        cameras=cameras,
        camera_index=camera_index,
    )
    window_name = "AR Fusionado - Calibracion y Deteccion"
    if not args.headless:
        cv2.namedWindow(window_name)
        cv2.setMouseCallback(window_name, ui.on_mouse)

    tracked_poses: dict[int, tuple[float, float]] = {}
    start_ns = time.monotonic_ns()
    last_ts_ms = 0

    print(f"Modelo: {model_path}")
    print(f"Zona fisica: {zone_width_m:.2f}m x {zone_length_m:.2f}m")
    print(f"Escuchando ordenes UDP en 0.0.0.0:{args.listen_port} ('1'/'ACTO_1', '2'/'ACTO_2', 'CALIB')")
    print(f"Poses ({args.udp_format.upper()}) -> {godot_addr[0]}:{godot_addr[1]}")
    print(f"Calibracion 3D (boton ENVIAR CALIB o [S]) -> {calib_addr[0]}:{calib_addr[1]}")
    if shm_raw is not None:
        print(f"SHM frame: {args.width}x{args.height} RGBA en {shm_raw}")
    if seg_shm_raw is not None:
        print(f"SHM segmentado: {args.width}x{args.height} RGBA en {seg_shm_raw}")
    if person_shm_raw is not None:
        print(f"SHM recorte Acto 2: {PERSON_CANVAS}x{PERSON_CANVAS} RGBA en {person_shm_raw}")

    try:
        with create_landmarker(model_path, num_poses=args.num_poses) as landmarker:
            while cap.isOpened():
                poll_udp_commands(recv_sock, ui)

                reused_frame = None
                if ui.pending_switch_camera is not None:
                    ui.pending_switch_camera = None
                    ui.cameras = discover_cameras(
                        target_width=args.width,
                        target_height=args.height,
                        target_fps=args.fps,
                        use_mjpg=not args.no_mjpg,
                    )
                    active_ids = [c.index for c in ui.cameras if c.active]
                    inactive_cams = [c for c in ui.cameras if not c.active]
                    if len(active_ids) <= 1:
                        if inactive_cams:
                            names = ", ".join(
                                f"[{c.index}] {c.name}" for c in inactive_cams
                            )
                            ui.set_status(
                                f"Solo 1 cam activa; {names} sin emisor de video aun"
                            )
                        else:
                            ui.set_status(
                                f"Solo hay 1 camara activa (CAM {ui.camera_index})"
                            )
                    else:
                        if ui.camera_index in active_ids:
                            pos = active_ids.index(ui.camera_index)
                            target_idx = active_ids[(pos + 1) % len(active_ids)]
                        else:
                            target_idx = active_ids[0]

                        new_cap = open_camera(
                            camera_index=target_idx,
                            width=args.width,
                            height=args.height,
                            fps=args.fps,
                            use_mjpg=not args.no_mjpg,
                        )
                        ok_new = new_cap.isOpened()
                        test_ret, test_frame = new_cap.read() if ok_new else (False, None)
                        if ok_new and test_ret and test_frame is not None:
                            cap.release()
                            cap = new_cap
                            ui.camera_index = target_idx
                            reused_frame = test_frame
                            cam_info = next(
                                (c for c in ui.cameras if c.index == target_idx), None
                            )
                            cam_name = cam_info.name if cam_info else f"Camara {target_idx}"
                            ui.set_status(
                                f"Camara [{target_idx}] {cam_name} ({test_frame.shape[1]}x{test_frame.shape[0]})"
                            )
                        else:
                            new_cap.release()
                            ui.set_status(
                                f"Camara {target_idx} sin senal (emisor conectado?)"
                            )

                if reused_frame is not None:
                    ret, frame = True, reused_frame
                else:
                    ret, frame = cap.read()
                if not ret:
                    break

                clean_frame = prepare_clean_frame(
                    frame,
                    width=args.width,
                    height=args.height,
                    flip=not args.no_flip,
                )
                rgb = cv2.cvtColor(clean_frame, cv2.COLOR_BGR2RGB)
                mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)

                now_ms = (time.monotonic_ns() - start_ns) // 1_000_000
                if now_ms <= last_ts_ms:
                    now_ms = last_ts_ms + 1
                last_ts_ms = now_ms

                result = landmarker.detect_for_video(mp_image, now_ms)

                display_frame = clean_frame.copy() if not args.headless else None
                minimap = create_minimap() if not args.headless else None

                poses_payload: list[dict] = []
                assigned_pids: set[int] = set()
                in_zone_indices: list[int] = []

                if result.pose_landmarks:
                    for idx, landmarks in enumerate(result.pose_landmarks):
                        color = POSE_COLORS[idx % len(POSE_COLORS)]
                        state, hand_raised = get_body_state(landmarks)
                        feet_px = get_foot_pos(landmarks, args.width, args.height)

                        if display_frame is not None and ui.show_interface:
                            draw_stick_figure(display_frame, landmarks, color)

                        pose_data: dict = {
                            "id": idx,
                            "state": state,
                            "hand_raised": hand_raised,
                            "in_zone": False,
                        }

                        if feet_px is not None:
                            fx, fy = feet_px
                            map_coords = ui.pixel_to_map(float(fx), float(fy))
                            pose_data["feet_px"] = [fx, fy]
                            pose_data["feet_norm"] = [
                                round(fx / float(args.width), 4),
                                round(fy / float(args.height), 4),
                            ]

                            if display_frame is not None and ui.show_interface:
                                cv2.circle(display_frame, (fx, fy), 6, color, -1)

                            if map_coords is not None:
                                pct_x, pct_z = ui.map_to_pct(*map_coords)
                                pid, smoothed = track_pose(
                                    pct_x, pct_z, tracked_poses, assigned_pids
                                )
                                if pid is not None:
                                    pose_data["id"] = pid
                                pose_data["in_zone"] = True
                                pose_data["zone_pct"] = [
                                    round(smoothed[0], 2),
                                    round(smoothed[1], 2),
                                ]
                                if ui.zone_filter:
                                    in_zone_indices.append(idx)

                                if minimap is not None:
                                    mx = int(smoothed[0] / 100.0 * MAP_SIZE) + 10
                                    my = int(smoothed[1] / 100.0 * MAP_SIZE) + 30
                                    cv2.circle(minimap, (mx, my), 8, color, -1)

                                if display_frame is not None and ui.show_interface:
                                    cv2.putText(
                                        display_frame,
                                        f"ID{pose_data['id']} {state.upper()}",
                                        (fx - 30, fy - 18),
                                        cv2.FONT_HERSHEY_SIMPLEX,
                                        0.45,
                                        color,
                                        2,
                                        cv2.LINE_AA,
                                    )

                        if not ui.zone_filter:
                            in_zone_indices.append(idx)

                        poses_payload.append(pose_data)

                for pid in list(tracked_poses.keys()):
                    if pid not in assigned_pids:
                        del tracked_poses[pid]

                for sim_pid, person in ui.simulated_persons.items():
                    poses_payload.append(
                        {
                            "id": sim_pid,
                            "state": person["state"],
                            "hand_raised": person["state"]
                            in (STATE_HAND_RAISED, STATE_BOTH_HANDS_UP),
                            "in_zone": True,
                            "zone_pct": [round(person["x"], 2), round(person["z"], 2)],
                            "simulated": True,
                        }
                    )

                person_meta: dict | None = None
                if (
                    (shm_raw is not None and shm_tmp is not None)
                    or (seg_shm_raw is not None and seg_shm_tmp is not None)
                    or (person_shm_raw is not None and person_shm_tmp is not None)
                ):
                    rgba_full = cv2.cvtColor(clean_frame, cv2.COLOR_BGR2RGBA)
                    need_cutout = (
                        (ui.acto == 2)
                        or (seg_shm_raw is not None)
                        or (person_shm_raw is not None)
                    )
                    rgba_cutout = (
                        build_cutout_rgba(
                            rgba_full=rgba_full,
                            segmentation_masks=result.segmentation_masks,
                            allowed_indices=in_zone_indices,
                            threshold=args.threshold,
                            feather_px=args.feather,
                        )
                        if need_cutout
                        else None
                    )
                    if shm_raw is not None and shm_tmp is not None:
                        out_frame = rgba_full if ui.acto == 1 else rgba_cutout
                        if out_frame is not None:
                            write_shm_frame(out_frame, shm_raw, shm_tmp)
                    if (
                        seg_shm_raw is not None
                        and seg_shm_tmp is not None
                        and rgba_cutout is not None
                    ):
                        write_shm_frame(rgba_cutout, seg_shm_raw, seg_shm_tmp)
                    if ui.acto == 2 and rgba_cutout is not None:
                        canvas, person_meta = build_person_canvas(rgba_cutout)
                        if person_shm_raw is not None and person_shm_tmp is not None:
                            write_shm_frame(canvas, person_shm_raw, person_shm_tmp)

                send_udp_payload(
                    send_sock,
                    godot_addr,
                    ui.acto,
                    poses_payload,
                    args.udp_format,
                    person_meta=person_meta,
                )

                should_send_calib = ui.pending_send_calib or (
                    args.auto_send_calib and ui.calib_dirty and ui.calib_data is not None
                )
                if should_send_calib and ui.calib_data is not None:
                    send_calibration_udp(
                        calib_sock,
                        calib_addr,
                        ui.calib_data,
                        ui.zone_width_m,
                        ui.zone_length_m,
                    )
                    ui.mark_calibration_sent()
                else:
                    ui.pending_send_calib = False

                if display_frame is not None and minimap is not None:
                    draw_calibration_ui(display_frame, minimap, ui)
                    cv2.imshow(window_name, display_frame)

                    key = cv2.waitKey(1) & 0xFF
                    if key != 255 and ui.handle_edit_key(key):
                        continue
                    if key in (27, ord("q"), ord("Q")):
                        break
                    elif key in (ord("h"), ord("H")):
                        ui.show_interface = not ui.show_interface
                    elif key in (ord("a"), ord("A")):
                        ui.acto = 2 if ui.acto == 1 else 1
                        print(f"Cambio manual a ACTO {ui.acto}")
                    elif key in (ord("z"), ord("Z")):
                        ui.zone_filter = not ui.zone_filter
                        modo = "SOLO AREA" if ui.zone_filter else "TODOS"
                        print(f"Filtro de zona: {modo}")
                    elif key in (ord("s"), ord("S")):
                        ui.request_send_calibration()
                    elif key in (ord("r"), ord("R")):
                        ui.clear_points_for_recalibration()
                    elif key in (ord("t"), ord("T")):
                        ui.reset_default_points()
                        ui.set_status("Trapecio restaurado a valores por defecto")
                    elif key in (ord("w"), ord("W")):
                        ui.start_edit_field("width")
                    elif key in (ord("l"), ord("L")):
                        ui.start_edit_field("length")
                    elif key in (ord("f"), ord("F")):
                        ui.reset_auto_focal()
                    elif key in (ord("c"), ord("C")):
                        ui.request_switch_next_camera()
                    elif key in (ord("+"), ord("=")):
                        ui.adjust_focal(1.02)
                    elif key in (ord("-"), ord("_")):
                        ui.adjust_focal(0.98)
                    elif key == ord("1"):
                        ui.set_selected_state(STATE_IDLE)
                    elif key == ord("2"):
                        ui.set_selected_state(STATE_HAND_RAISED)
                    elif key == ord("3"):
                        ui.set_selected_state(STATE_BOTH_HANDS_UP)
                    elif key == ord("4"):
                        ui.set_selected_state(STATE_CROUCHING)
                    elif key == ord("5"):
                        ui.set_selected_state(STATE_WAVING)
                    elif key in (ord("d"), ord("D"), 127):
                        ui.delete_selected_simulated()

    except KeyboardInterrupt:
        print("\nDetenido por el usuario.")
    finally:
        cap.release()
        if not args.headless:
            cv2.destroyAllWindows()
        recv_sock.close()
        send_sock.close()
        calib_sock.close()
        for tmp_path, raw_path in (
            (shm_tmp, shm_raw),
            (seg_shm_tmp, seg_shm_raw),
            (person_shm_tmp, person_shm_raw),
        ):
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)
            if raw_path is not None:
                raw_path.unlink(missing_ok=True)

    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "AR Fusionado: calibracion 3D de camara (FOV/Pos/Rot) + zona de suelo + "
            "PoseLandmarker + segmentacion RGBA en /dev/shm + UDP para Godot."
        )
    )
    parser.add_argument(
        "--camera",
        type=int,
        default=None,
        help="Indice de camara OpenCV (si se omite, abre el picker de camara).",
    )
    parser.add_argument(
        "--no-ask-camera",
        action="store_true",
        help="No preguntar por consola la camara al iniciar (usa la detectada por defecto).",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=DEFAULT_WIDTH,
        help=f"Ancho del frame (por defecto {DEFAULT_WIDTH}).",
    )
    parser.add_argument(
        "--height",
        type=int,
        default=DEFAULT_HEIGHT,
        help=f"Alto del frame (por defecto {DEFAULT_HEIGHT}).",
    )
    parser.add_argument(
        "--fps",
        type=int,
        default=DEFAULT_FPS,
        help=f"FPS objetivo de la camara (por defecto {DEFAULT_FPS}).",
    )
    parser.add_argument(
        "--no-mjpg",
        action="store_true",
        help="No forzar formato MJPG al abrir la camara.",
    )
    parser.add_argument(
        "--zone-width",
        type=float,
        default=None,
        help=f"Ancho fisico del rectangulo en metros (por defecto {DEFAULT_ZONE_WIDTH_M}).",
    )
    parser.add_argument(
        "--zone-length",
        type=float,
        default=None,
        help=f"Largo fisico del rectangulo en metros (por defecto {DEFAULT_ZONE_LENGTH_M}).",
    )
    parser.add_argument(
        "--no-ask-zone",
        action="store_true",
        help="No solicitar medidas del rectangulo por consola al iniciar.",
    )
    parser.add_argument(
        "--default-calib",
        action="store_true",
        help="Iniciar con el trapecio por defecto en vez del picker interactivo.",
    )
    parser.add_argument(
        "--auto-send-calib",
        action="store_true",
        help="Enviar calibracion automaticamente cada vez que cambien las esquinas.",
    )
    parser.add_argument(
        "--num-poses",
        type=int,
        default=5,
        help="Numero maximo de personas a detectar (por defecto 5).",
    )
    parser.add_argument(
        "--acto",
        type=int,
        choices=(1, 2),
        default=1,
        help="Acto inicial: 1=camara normal, 2=recorte en zona (por defecto 1).",
    )
    parser.add_argument(
        "-t",
        "--threshold",
        type=float,
        default=0.5,
        help="Umbral de confianza de la mascara (por defecto 0.5).",
    )
    parser.add_argument(
        "--feather",
        type=int,
        default=3,
        help="Suavizado de bordes en pixeles (0 desactiva, por defecto 3).",
    )
    parser.add_argument(
        "--shm-path",
        type=Path,
        default=DEFAULT_SHM_RAW,
        help=f"Ruta en /dev/shm (por defecto {DEFAULT_SHM_RAW}).",
    )
    parser.add_argument(
        "--no-shm", action="store_true", help="Desactiva la escritura en /dev/shm."
    )
    parser.add_argument(
        "--seg-shm-path",
        type=Path,
        default=DEFAULT_SEG_SHM_RAW,
        help=f"Ruta en /dev/shm para el recorte Sprite3D (por defecto {DEFAULT_SEG_SHM_RAW}).",
    )
    parser.add_argument(
        "--no-seg-shm",
        action="store_true",
        help="Desactiva la escritura del recorte segmentado en /dev/shm/ar_seg.raw.",
    )
    parser.add_argument(
        "--person-shm-path",
        type=Path,
        default=DEFAULT_PERSON_SHM_RAW,
        help=f"Ruta en /dev/shm para el recorte del Acto 2 (por defecto {DEFAULT_PERSON_SHM_RAW}).",
    )
    parser.add_argument(
        "--no-person-shm",
        action="store_true",
        help="Desactiva la escritura del recorte del Acto 2 en /dev/shm/ar_person.raw.",
    )
    parser.add_argument(
        "--no-flip",
        action="store_true",
        help="Desactiva el espejo horizontal de la camara.",
    )
    parser.add_argument(
        "--no-zone-filter",
        action="store_true",
        help="Desactiva el filtro de area de activacion y segmenta a todas las personas.",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Ejecuta sin ventana de calibracion OpenCV.",
    )
    parser.add_argument(
        "--godot-ip",
        default=DEFAULT_GODOT_IP,
        help=f"IP destino de Godot (por defecto {DEFAULT_GODOT_IP}).",
    )
    parser.add_argument(
        "--godot-port",
        type=int,
        default=DEFAULT_GODOT_PORT,
        help=f"Puerto UDP destino para poses en Godot (por defecto {DEFAULT_GODOT_PORT}).",
    )
    parser.add_argument(
        "--calib-port",
        type=int,
        default=DEFAULT_CALIB_PORT,
        help=f"Puerto UDP destino para calibracion 3D en Godot (por defecto {DEFAULT_CALIB_PORT}).",
    )
    parser.add_argument(
        "--listen-port",
        type=int,
        default=DEFAULT_LISTEN_PORT,
        help=f"Puerto UDP para recibir ordenes de Godot (por defecto {DEFAULT_LISTEN_PORT}).",
    )
    parser.add_argument(
        "--udp-format",
        choices=("json", "binary"),
        default="json",
        help="Formato UDP saliente hacia Godot (por defecto json).",
    )
    parser.add_argument(
        "--model",
        type=Path,
        default=DEFAULT_MODEL_PATH,
        help=f"Ruta del modelo .task (por defecto {DEFAULT_MODEL_PATH}).",
    )
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(run(parse_args()))
