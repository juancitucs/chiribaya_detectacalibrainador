"""OpenCV calibration UI, interaction and drawing."""

import math
import time
from dataclasses import dataclass

import cv2
import numpy as np

from .calibration import (
    build_zone_plane,
    compute_godot_calibration,
    estimate_focal_px,
    is_valid_quad,
)
from .camera import CameraInfo
from .config import (
    CORNER_LABELS,
    DEFAULT_CAMERA_INDEX,
    DEFAULT_SRC_NORM,
    DEFAULT_ZONE_LENGTH_M,
    DEFAULT_ZONE_WIDTH_M,
    DRAG_RADIUS,
    DST_PTS,
    MAP_SIZE,
    POSE_COLORS,
    POSE_CONNECTIONS,
    STATE_IDLE,
)

@dataclass(frozen=True)
class UIButton:

    action: str
    x1: int
    y1: int
    x2: int
    y2: int
    requires_ui: bool = False

    def contains(self, x: int, y: int) -> bool:
        return self.x1 <= x <= self.x2 and self.y1 <= y <= self.y2

class UnifiedARState:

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
        self._inv_h_matrix: np.ndarray | None = None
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

        self.buttons, self._toolbar_bottom = self._build_buttons()
        if not start_empty_calib:
            self.reset_default_points()
        else:
            self.set_status("Picker activo: clic en 4 esquinas del rectangulo en el suelo")

    def _build_buttons(self) -> tuple[list[UIButton], int]:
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
        toolbar_bottom = y + btn_h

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
        return buttons, toolbar_bottom

    def set_status(self, msg: str) -> None:
        self.status_message = msg
        self.status_message_ts = time.monotonic()

    def set_frame_size(self, width: int, height: int) -> None:
        if width <= 0 or height <= 0 or (width, height) == (self.width, self.height):
            return
        scale_x = width / self.width
        scale_y = height / self.height
        self.points = [[x * scale_x, y * scale_y] for x, y in self.points]
        if self.focal_manual and self.focal_px is not None:
            self.focal_px *= scale_x
        self.width, self.height = width, height
        self.recalculate_calibration()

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
        self._inv_h_matrix = None
        self.focal_px = None
        self.focal_manual = False
        self.calib_data = None
        self.calib_dirty = True
        self.dragging_point = -1
        self.set_status("Haz clic en las 4 esquinas del rectangulo en el suelo")

    def apply_saved_calibration(self, saved: dict) -> None:
        self.zone_width_m = float(saved["zone_width_m"])
        self.zone_length_m = float(saved["zone_length_m"])
        self.pts_plane = build_zone_plane(self.zone_width_m, self.zone_length_m)
        self.points = [[float(p[0]), float(p[1])] for p in saved["points"]]
        self.focal_manual = bool(saved.get("focal_manual", False))
        self.focal_px = saved.get("focal_px") if self.focal_manual else None
        self.recalculate_calibration()
        self.set_status("Calibracion previa cargada (arrastra esquinas o [S] para enviar)")

    def recalculate_calibration(self) -> None:
        if len(self.points) != 4:
            self.h_matrix = None
            self._inv_h_matrix = None
            self.calib_data = None
            return

        pts_32 = np.array(self.points, dtype=np.float32)
        if not is_valid_quad(pts_32):
            self.h_matrix = None
            self._inv_h_matrix = None
            self.calib_data = None
            self.calib_dirty = True
            return

        try:
            self.h_matrix = cv2.getPerspectiveTransform(pts_32, DST_PTS)
            ok_inv, inv_h = cv2.invert(self.h_matrix)
            self._inv_h_matrix = inv_h if ok_inv else None
        except cv2.error:
            self.h_matrix = None
            self._inv_h_matrix = None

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
        self.editing_field = field
        val = self.zone_width_m if field == "width" else self.zone_length_m
        self.edit_buffer = f"{val:.2f}".rstrip("0").rstrip(".") or "1"
        label = "ANCHO" if field == "width" else "LARGO"
        self.set_status(f"Editando {label}: escribe valor y pulsa ENTER (ESC cancela)")

    def handle_edit_key(self, key: int) -> bool:
        if self.editing_field is None:
            return False

        if key == 27:
            self.editing_field = None
            self.edit_buffer = ""
            self.set_status("Edicion cancelada")
            return True

        if key in (10, 13):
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

        if key in (8, 127):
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
        if self._inv_h_matrix is None:
            return None
        map_x = (pct_x / 100.0) * MAP_SIZE
        map_y = (pct_z / 100.0) * MAP_SIZE
        pt = np.array([[[map_x, map_y]]], dtype=np.float32)
        mapped = cv2.perspectiveTransform(pt, self._inv_h_matrix)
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
        if btn.requires_ui and not ui.show_interface:
            continue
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
        banner_y = ui._toolbar_bottom + (44 if ui.show_interface and len(ui.points) < 4 else 8)
        banner_right = min(w - (MAP_SIZE + 30), 600)
        cv2.rectangle(display_frame, (10, banner_y), (banner_right, banner_y + 30), (20, 60, 20), -1)
        cv2.rectangle(display_frame, (10, banner_y), (banner_right, banner_y + 30), (120, 255, 120), 1)
        cv2.putText(
            display_frame,
            ui.status_message,
            (18, banner_y + 20),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )

def prompt_zone_size(default_w: float, default_l: float) -> tuple[float, float]:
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
