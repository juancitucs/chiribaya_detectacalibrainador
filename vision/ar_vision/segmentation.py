"""Segmentation cutouts, person canvas and shared-memory output."""

import os
from pathlib import Path

import cv2
import numpy as np

from .config import PERSON_CANVAS, PERSON_MARGIN

def build_cutout_rgba(
    rgba_full: np.ndarray,
    segmentation_masks: list | None,
    allowed_indices: list[int],
    threshold: float,
    feather_px: int,
) -> np.ndarray:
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
    contiguous = np.ascontiguousarray(rgba)
    with open(shm_tmp, "wb") as f:
        f.write(memoryview(contiguous))
    os.replace(shm_tmp, shm_raw)


def build_person_canvas(
    rgba_cutout: np.ndarray,
    canvas_size: int = PERSON_CANVAS,
    margin: float = PERSON_MARGIN,
) -> tuple[np.ndarray, dict]:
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
