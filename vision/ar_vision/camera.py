"""Camera discovery, selection and frame normalization."""

import os
import struct
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

@dataclass(frozen=True)
class CameraInfo:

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

def _query_v4l2_caps(device_path: Path) -> tuple[str, str, bool, bool] | None:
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


def _probe_camera_index(
    idx: int,
    target_width: int,
    target_height: int,
    target_fps: int,
    use_mjpg: bool,
) -> tuple[int, int, float, bool] | None:
    cap = _open_raw_capture(idx)
    if not cap.isOpened():
        cap.release()
        return None
    mjpg_used = use_mjpg
    w, h, fps = _configure_capture(cap, target_width, target_height, target_fps, mjpg_used)
    if (w <= 0 or h <= 0) and mjpg_used:
        cap.release()
        cap = _open_raw_capture(idx)
        mjpg_used = False
        if cap.isOpened():
            w, h, fps = _configure_capture(cap, target_width, target_height, target_fps, False)
    cap.release()
    if w > 0 and h > 0:
        return w, h, fps, mjpg_used
    return None


def discover_cameras(
    target_width: int,
    target_height: int,
    target_fps: int,
    use_mjpg: bool = True,
    max_probe: int = 12,
) -> list[CameraInfo]:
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

                probed = _probe_camera_index(
                    idx, target_width, target_height, target_fps, use_mjpg
                )
                if probed is not None:
                    w, h, fps, mjpg_used = probed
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
                probed = _probe_camera_index(
                    idx, target_width, target_height, target_fps, use_mjpg
                )
                if probed is not None:
                    w, h, fps, mjpg_used = probed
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


def prepare_inference_frame(frame: np.ndarray, scale: float) -> np.ndarray:
    """Downscale a camera frame for vision inference without changing its source."""
    if scale >= 1.0:
        return frame

    height, width = frame.shape[:2]
    target_size = (max(1, round(width * scale)), max(1, round(height * scale)))
    return cv2.resize(frame, target_size, interpolation=cv2.INTER_AREA)


class SimCameraCapture:
    """Synthetic frame generator for camera-less development (--sim)."""

    def __init__(self, width: int, height: int, fps: int = 30) -> None:
        self._opened = True
        self._interval = 1.0 / max(1, fps)
        self._last_ts = 0.0
        bg = np.full((height, width, 3), (32, 34, 38), dtype=np.uint8)
        step = 80
        bg[::step, :, :] = (46, 48, 54)
        bg[:, ::step, :] = (46, 48, 54)
        self._frame = bg

    def isOpened(self) -> bool:
        return self._opened

    def read(self) -> tuple[bool, np.ndarray | None]:
        if not self._opened:
            return False, None
        now = time.monotonic()
        elapsed = now - self._last_ts
        if self._last_ts > 0.0 and elapsed < self._interval:
            time.sleep(self._interval - elapsed)
        self._last_ts = time.monotonic()
        return True, self._frame.copy()

    def release(self) -> None:
        self._opened = False


class VideoFileCapture:
    """Looping video file capture for testing without a live webcam (--video)."""

    def __init__(self, path: Path, fallback_fps: int = 30) -> None:
        self._cap = cv2.VideoCapture(str(path))
        fps = float(self._cap.get(cv2.CAP_PROP_FPS)) if self._cap.isOpened() else 0.0
        self._interval = 1.0 / (fps if fps > 1.0 else float(max(1, fallback_fps)))
        self._last_ts = 0.0

    def isOpened(self) -> bool:
        return self._cap.isOpened()

    def get(self, prop: int) -> float:
        return float(self._cap.get(prop))

    def read(self) -> tuple[bool, np.ndarray | None]:
        if not self._cap.isOpened():
            return False, None
        now = time.monotonic()
        elapsed = now - self._last_ts
        if self._last_ts > 0.0 and elapsed < self._interval:
            time.sleep(self._interval - elapsed)

        ret, frame = self._cap.read()
        if not ret:
            self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ret, frame = self._cap.read()
        self._last_ts = time.monotonic()
        return ret, frame

    def release(self) -> None:
        self._cap.release()
