"""Ground-plane homography and 3D camera calibration."""

import json
import math
import os
import socket
from pathlib import Path

import cv2
import numpy as np

from .config import CALIB_BOX_HEIGHT_M

def build_zone_plane(zone_width_m: float, zone_length_m: float) -> np.ndarray:
    hw = zone_width_m / 2.0
    hd = zone_length_m / 2.0
    return np.array([[-hw, hd], [hw, hd], [hw, -hd], [-hw, -hd]], dtype=np.float64)


def is_valid_quad(pts_px: np.ndarray, min_area: float = 100.0) -> bool:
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
    pos, rot = calib_data["pos"], calib_data["rot"]
    payload_dict = {
        "fov": round(float(calib_data["fov"]), 4),
        "pos": [round(float(pos[0]), 4), round(float(pos[1]), 4), round(float(pos[2]), 4)],
        "rot": [round(float(rot[0]), 4), round(float(rot[1]), 4), round(float(rot[2]), 4)],
        "zone_size": [round(float(zone_width_m), 4), round(float(zone_length_m), 4)],
    }
    try:
        sock.sendto(json.dumps(payload_dict).encode("utf-8"), calib_addr)
    except OSError as exc:
        print(f"[CALIB] Error enviando UDP a {calib_addr[0]}:{calib_addr[1]}: {exc}")
        return payload_dict
    print(
        f"[CALIB -> Godot {calib_addr[0]}:{calib_addr[1]}] "
        f"fov={payload_dict['fov']:.3f} | "
        f"pos=Vector3({payload_dict['pos'][0]:.4f}, {payload_dict['pos'][1]:.4f}, {payload_dict['pos'][2]:.4f}) | "
        f"rot=Vector3({payload_dict['rot'][0]:.3f}, {payload_dict['rot'][1]:.3f}, {payload_dict['rot'][2]:.3f}) | "
        f"zone={payload_dict['zone_size']}"
    )
    return payload_dict


def save_calibration_file(
    path: Path,
    points: list[list[float]],
    zone_width_m: float,
    zone_length_m: float,
    focal_px: float | None,
    focal_manual: bool,
    camera_index: int | None = None,
) -> bool:
    """Persist calibration corners, zone size and optional focal/camera to JSON."""
    if len(points) != 4:
        return False
    pts = np.asarray(points, dtype=np.float64)
    if not is_valid_quad(pts):
        return False

    data: dict[str, object] = {
        "points": [[round(float(x), 2), round(float(y), 2)] for x, y in points],
        "zone_width_m": round(float(zone_width_m), 4),
        "zone_length_m": round(float(zone_length_m), 4),
        "focal_manual": bool(focal_manual),
    }
    if focal_px is not None and math.isfinite(focal_px) and focal_px > 0:
        data["focal_px"] = round(float(focal_px), 4)
    if camera_index is not None:
        data["camera_index"] = int(camera_index)

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".json.part")
    tmp_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, path)
    return True


def load_calibration_file(path: Path) -> dict | None:
    """Load and validate saved calibration JSON, returning None if absent or invalid."""
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None

    points = raw.get("points")
    if not isinstance(points, list) or len(points) != 4:
        return None
    parsed_pts: list[list[float]] = []
    for pt in points:
        if not isinstance(pt, list) or len(pt) != 2:
            return None
        try:
            x, y = float(pt[0]), float(pt[1])
        except (TypeError, ValueError):
            return None
        if not (math.isfinite(x) and math.isfinite(y)):
            return None
        parsed_pts.append([x, y])

    if not is_valid_quad(np.asarray(parsed_pts, dtype=np.float64)):
        return None

    try:
        zone_w = float(raw.get("zone_width_m", 0.0))
        zone_l = float(raw.get("zone_length_m", 0.0))
    except (TypeError, ValueError):
        return None
    if not (0.2 <= zone_w <= 50.0 and 0.2 <= zone_l <= 50.0):
        return None

    focal_manual = bool(raw.get("focal_manual", False))
    focal_px_raw = raw.get("focal_px")
    focal_px: float | None = None
    if focal_px_raw is not None:
        try:
            val = float(focal_px_raw)
        except (TypeError, ValueError):
            val = 0.0
        if math.isfinite(val) and val > 0.0:
            focal_px = val

    cam_raw = raw.get("camera_index")
    camera_index: int | None = None
    if isinstance(cam_raw, int) and not isinstance(cam_raw, bool) and cam_raw >= 0:
        camera_index = cam_raw

    return {
        "points": parsed_pts,
        "zone_width_m": zone_w,
        "zone_length_m": zone_l,
        "focal_px": focal_px,
        "focal_manual": focal_manual and focal_px is not None,
        "camera_index": camera_index,
    }
