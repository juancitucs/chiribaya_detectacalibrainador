import argparse
import json
import os
from pathlib import Path
import socket
import struct
import sys
import time
import urllib.request

import cv2
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision
import numpy as np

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

DEFAULT_GODOT_IP = "127.0.0.1"
DEFAULT_GODOT_PORT = 9999
DEFAULT_LISTEN_PORT = 9998

MAP_SIZE = 200
DRAG_RADIUS = 20
SMOOTH_ALPHA = 0.3
MAX_TRACK_DIST_PCT = 80.0

# Puntos por defecto del trapecio en coordenadas normalizadas (0.0 - 1.0)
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


class CalibrationUIState:
    """Holds interactive trapezoid calibration, minimap and simulated-person state."""

    def __init__(
        self, width: int, height: int, initial_acto: int = 1, zone_filter: bool = True
    ) -> None:
        self.width = width
        self.height = height
        self.acto = initial_acto
        self.zone_filter = zone_filter
        self.src_pts = DEFAULT_SRC_NORM.copy()
        self.src_pts[:, 0] *= float(width)
        self.src_pts[:, 1] *= float(height)
        self.h_matrix: np.ndarray = cv2.getPerspectiveTransform(self.src_pts, DST_PTS)
        self.dragging_point = -1
        self.show_interface = True

        self.simulated_persons: dict[int, dict] = {}
        self.dragging_simulated_pid = -1

    def recalculate_h(self) -> None:
        self.h_matrix = cv2.getPerspectiveTransform(self.src_pts, DST_PTS)

    def pixel_to_map(self, px: float, py: float) -> tuple[float, float] | None:
        pt = np.array([[[px, py]]], dtype=np.float32)
        mapped = cv2.perspectiveTransform(pt, self.h_matrix)
        gx, gz = float(mapped[0][0][0]), float(mapped[0][0][1])
        if 0.0 <= gx <= MAP_SIZE and 0.0 <= gz <= MAP_SIZE:
            return gx, gz
        return None

    def map_to_pct(self, gx: float, gz: float) -> tuple[float, float]:
        return (gx / MAP_SIZE) * 100.0, (gz / MAP_SIZE) * 100.0

    def pct_to_pixel(self, pct_x: float, pct_z: float) -> tuple[int, int]:
        inv_h = cv2.invert(self.h_matrix)[1]
        map_x = (pct_x / 100.0) * MAP_SIZE
        map_y = (pct_z / 100.0) * MAP_SIZE
        pt = np.array([[[map_x, map_y]]], dtype=np.float32)
        mapped = cv2.perspectiveTransform(pt, inv_h)
        return int(mapped[0][0][0]), int(mapped[0][0][1])

    def find_nearest_simulated(self, x: int, y: int) -> int | None:
        best_pid = None
        best_dist = float("inf")
        for pid, person in self.simulated_persons.items():
            px, py = self.pct_to_pixel(person["x"], person["z"])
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

    def on_mouse(self, event: int, x: int, y: int, _flags: int, _param: object) -> None:
        if event == cv2.EVENT_LBUTTONDOWN:
            if 10 <= x <= 80 and 10 <= y <= 40:
                self.show_interface = not self.show_interface
                return
            if 90 <= x <= 345 and 10 <= y <= 40:
                self.acto = 2 if self.acto == 1 else 1
                print(f"Cambio manual a ACTO {self.acto}")
                return
            if 355 <= x <= 525 and 10 <= y <= 40:
                self.zone_filter = not self.zone_filter
                modo = "SOLO AREA" if self.zone_filter else "TODOS"
                print(f"Filtro de zona: {modo}")
                return

            sim_pid = self.find_nearest_simulated(x, y)
            if sim_pid is not None:
                for p in self.simulated_persons.values():
                    p["selected"] = False
                self.simulated_persons[sim_pid]["selected"] = True
                self.dragging_simulated_pid = sim_pid
                return

            for i, pt in enumerate(self.src_pts):
                if np.hypot(x - pt[0], y - pt[1]) < DRAG_RADIUS:
                    self.dragging_point = i
                    return

            map_coords = self.pixel_to_map(float(x), float(y))
            if map_coords is not None:
                pct_x, pct_z = self.map_to_pct(*map_coords)
                self.create_simulated(pct_x, pct_z)

        elif event == cv2.EVENT_MOUSEMOVE:
            if self.dragging_simulated_pid >= 0:
                map_coords = self.pixel_to_map(float(x), float(y))
                if (
                    map_coords is not None
                    and self.dragging_simulated_pid in self.simulated_persons
                ):
                    pct_x, pct_z = self.map_to_pct(*map_coords)
                    self.simulated_persons[self.dragging_simulated_pid]["x"] = pct_x
                    self.simulated_persons[self.dragging_simulated_pid]["z"] = pct_z
            elif self.dragging_point >= 0:
                self.src_pts[self.dragging_point] = np.array([x, y], dtype=np.float32)
                self.recalculate_h()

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
    """Build transparent RGBA cutout for the allowed person indices."""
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

    combined = np.maximum.reduce(selected_masks)
    if combined.shape[:2] != (height, width):
        combined = cv2.resize(combined, (width, height), interpolation=cv2.INTER_LINEAR)

    binary_mask = (combined >= threshold).astype(np.float32)
    if feather_px > 0:
        kernel = feather_px * 2 + 1
        alpha_float = cv2.GaussianBlur(binary_mask, (kernel, kernel), 0)
    else:
        alpha_float = binary_mask

    alpha = np.clip(alpha_float * 255.0, 0, 255).astype(np.uint8)
    cutout = rgba_full.copy()
    # Zero out RGB on transparent pixels to avoid color halos in Godot.
    cutout[alpha == 0, :3] = 0
    cutout[:, :, 3] = alpha
    return cutout


def build_rgba_frame(
    frame_bgr: np.ndarray,
    segmentation_masks: list | None,
    allowed_indices: list[int],
    acto: int,
    threshold: float,
    feather_px: int,
) -> np.ndarray:
    """Build RGBA frame: full opaque camera in Acto 1, zone-filtered person cutout in Acto 2."""
    rgba = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGBA)
    if acto == 1:
        return rgba
    return build_cutout_rgba(
        rgba, segmentation_masks, allowed_indices, threshold, feather_px
    )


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
    """Tight-crop the segmented person into a fixed square canvas for Acto 2.

    The person is scaled preserving aspect, centered horizontally and pasted
    with the feet on the bottom edge. Returns the canvas plus the metadata Godot
    needs to size the Sprite3D: fill = person height / canvas_size and
    aspect = width / height of the scaled crop.
    """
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
    new_w = max(1, int(round(crop_w * scale)))
    new_h = max(1, int(round(crop_h * scale)))

    # Resize premultiplied so the feathered edges don't get dark fringes.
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


def poll_udp_acto(recv_sock: socket.socket, current_acto: int) -> int:
    """Read all pending non-blocking UDP commands and return the updated act (1 or 2)."""
    acto = current_acto
    while True:
        try:
            data, _ = recv_sock.recvfrom(256)
        except BlockingIOError:
            break

        cmd = data.decode("utf-8", errors="ignore").strip().upper()
        if cmd in ("1", "ACTO_1", "ACTO1"):
            if acto != 1:
                print("Cambio a ACTO 1 (cámara completa)")
            acto = 1
        elif cmd in ("2", "ACTO_2", "ACTO2"):
            if acto != 2:
                print("Cambio a ACTO 2 (segmentando solo personas en zona)")
            acto = 2
    return acto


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
            cv2.line(frame, p1, p2, color, 2)


def draw_calibration_ui(
    display_frame: np.ndarray,
    minimap: np.ndarray,
    ui: CalibrationUIState,
) -> None:
    """Draw trapezoid calibration points, minimap, simulated persons and Acto badge."""
    h, w = display_frame.shape[:2]

    if ui.show_interface:
        cv2.polylines(
            display_frame, [ui.src_pts.astype(np.int32)], True, (255, 255, 0), 2
        )
        for i, pt in enumerate(ui.src_pts):
            pt_tuple = (int(pt[0]), int(pt[1]))
            color = (0, 255, 255) if i == ui.dragging_point else (0, 255, 0)
            cv2.circle(display_frame, pt_tuple, 8, color, -1)
            cv2.putText(
                display_frame,
                str(i + 1),
                (pt_tuple[0] - 5, pt_tuple[1] - 12),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.45,
                (255, 255, 255),
                1,
            )

        for pid, person in ui.simulated_persons.items():
            px, py = ui.pct_to_pixel(person["x"], person["z"])
            color = person["color"]
            if 0 <= px < w and 0 <= py < h:
                if person.get("selected", False):
                    cv2.circle(display_frame, (px, py), 12, color, 3)
                cv2.circle(display_frame, (px, py), 8, color, -1)
                cv2.putText(
                    display_frame,
                    f"S{pid}:{person['state']}",
                    (px - 30, py - 15),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.4,
                    color,
                    1,
                )

            mx = int(person["x"] / 100.0 * MAP_SIZE) + 10
            my = int(person["z"] / 100.0 * MAP_SIZE) + 30
            cv2.circle(minimap, (mx, my), 7, color, -1)

        display_frame[
            10 : 10 + minimap.shape[0], w - minimap.shape[1] - 10 : w - 10
        ] = minimap

    btn_color = (0, 100, 255) if ui.show_interface else (0, 200, 100)
    cv2.rectangle(display_frame, (10, 10), (80, 40), btn_color, -1)
    cv2.rectangle(display_frame, (10, 10), (80, 40), (255, 255, 255), 1)
    cv2.putText(
        display_frame,
        "UI: ON" if ui.show_interface else "UI: OFF",
        (15, 30),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.4,
        (255, 255, 255),
        1,
    )

    acto_label = (
        "ACTO 1: CAMARA COMPLETA" if ui.acto == 1 else "ACTO 2: RECORTE EN ZONA"
    )
    acto_bg = (0, 150, 0) if ui.acto == 1 else (180, 110, 0)
    cv2.rectangle(display_frame, (90, 10), (345, 40), acto_bg, -1)
    cv2.rectangle(display_frame, (90, 10), (345, 40), (255, 255, 255), 1)
    cv2.putText(
        display_frame,
        acto_label,
        (98, 30),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.5,
        (255, 255, 255),
        1,
    )

    zone_label = "ZONA: SOLO AREA" if ui.zone_filter else "ZONA: TODOS"
    zone_bg = (180, 120, 0) if ui.zone_filter else (160, 0, 160)
    cv2.rectangle(display_frame, (355, 10), (525, 40), zone_bg, -1)
    cv2.rectangle(display_frame, (355, 10), (525, 40), (255, 255, 255), 1)
    cv2.putText(
        display_frame,
        zone_label,
        (363, 30),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.5,
        (255, 255, 255),
        1,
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
    packet = json.dumps(
        payload,
        separators=(",", ":"),
    ).encode("utf-8")
    send_sock.sendto(packet, godot_addr)


def run(args: argparse.Namespace) -> int:
    model_path = ensure_model(args.model)

    # cap = cv2.VideoCapture(args.camera)
    cap = cv2.VideoCapture(2, cv2.CAP_V4L2)
    if not cap.isOpened():
        print(
            f"Error: no se pudo abrir la cámara (índice {args.camera}).",
            file=sys.stderr,
        )
        return 1

    recv_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    recv_sock.bind(("0.0.0.0", args.listen_port))
    recv_sock.setblocking(False)

    send_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    godot_addr = (args.godot_ip, args.godot_port)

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

    ui = CalibrationUIState(
        args.width,
        args.height,
        initial_acto=args.acto,
        zone_filter=not args.no_zone_filter,
    )
    window_name = "AR Unificado - Calibracion"
    if not args.headless:
        cv2.namedWindow(window_name)
        cv2.setMouseCallback(window_name, ui.on_mouse)

    tracked_poses: dict[int, tuple[float, float]] = {}
    start_ns = time.monotonic_ns()
    last_ts_ms = 0

    print(f"Modelo: {model_path}")
    print(
        f"Escuchando órdenes UDP en 0.0.0.0:{args.listen_port} ('1'/'ACTO_1', '2'/'ACTO_2')"
    )
    print(f"Enviando {args.udp_format.upper()} UDP a {godot_addr[0]}:{godot_addr[1]}")
    if shm_raw is not None:
        print(f"Escribiendo {args.width}x{args.height} RGBA limpio en {shm_raw}")
    if seg_shm_raw is not None:
        print(
            f"Escribiendo {args.width}x{args.height} RGBA segmentado (Sprite3D) en {seg_shm_raw}"
        )
    if person_shm_raw is not None:
        print(
            f"Escribiendo {PERSON_CANVAS}x{PERSON_CANVAS} RGBA recorte Acto 2 en {person_shm_raw}"
        )
    if not args.headless:
        print(
            "Teclas UI: [H] mostrar/ocultar UI | [A] alternar Acto 1/2 | [1-5] estado sim | [Q/ESC] salir"
        )

    try:
        with create_landmarker(model_path, num_poses=args.num_poses) as landmarker:
            while cap.isOpened():
                ui.acto = poll_udp_acto(recv_sock, ui.acto)

                ret, frame = cap.read()
                if not ret:
                    break

                # Frame limpio para MediaPipe y /dev/shm (sin UI encima).
                clean_frame = cv2.resize(frame, (args.width, args.height))
                if not args.no_flip:
                    clean_frame = cv2.flip(clean_frame, 1)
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

                if display_frame is not None and minimap is not None:
                    draw_calibration_ui(display_frame, minimap, ui)
                    cv2.imshow(window_name, display_frame)

                    key = cv2.waitKey(1) & 0xFF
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
        if shm_tmp is not None:
            shm_tmp.unlink(missing_ok=True)
        if shm_raw is not None:
            shm_raw.unlink(missing_ok=True)
        if seg_shm_tmp is not None:
            seg_shm_tmp.unlink(missing_ok=True)
        if seg_shm_raw is not None:
            seg_shm_raw.unlink(missing_ok=True)
        if person_shm_tmp is not None:
            person_shm_tmp.unlink(missing_ok=True)
        if person_shm_raw is not None:
            person_shm_raw.unlink(missing_ok=True)

    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="PoseLandmarker + calibración de zona + segmentación selectiva en Acto 2 + /dev/shm + UDP."
    )
    parser.add_argument(
        "--camera", type=int, default=0, help="Índice de cámara OpenCV (por defecto 0)."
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
        "--num-poses",
        type=int,
        default=5,
        help="Número máximo de personas a detectar (por defecto 5).",
    )
    parser.add_argument(
        "--acto",
        type=int,
        choices=(1, 2),
        default=1,
        help="Acto inicial: 1=cámara normal, 2=recorte en zona (por defecto 1).",
    )
    parser.add_argument(
        "-t",
        "--threshold",
        type=float,
        default=0.5,
        help="Umbral de confianza de la máscara (por defecto 0.5).",
    )
    parser.add_argument(
        "--feather",
        type=int,
        default=3,
        help="Suavizado de bordes en píxeles (0 desactiva, por defecto 3).",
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
        help=f"Ruta en /dev/shm para el recorte Sprite3D siempre activo (por defecto {DEFAULT_SEG_SHM_RAW}).",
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
        help="Desactiva el espejo horizontal de la cámara.",
    )
    parser.add_argument(
        "--no-zone-filter",
        action="store_true",
        help="Desactiva el filtro de área de activación y segmenta a todas las personas.",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Ejecuta sin ventana de calibración OpenCV.",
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
        help=f"Puerto UDP destino en Godot (por defecto {DEFAULT_GODOT_PORT}).",
    )
    parser.add_argument(
        "--listen-port",
        type=int,
        default=DEFAULT_LISTEN_PORT,
        help=f"Puerto UDP para recibir órdenes de Godot (por defecto {DEFAULT_LISTEN_PORT}).",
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
