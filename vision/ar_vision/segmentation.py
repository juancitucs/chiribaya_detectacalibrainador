"""Segmentation cutouts, person canvas and shared-memory output."""

import os
from pathlib import Path

import cv2
import numpy as np

from .config import PERSON_CANVAS, PERSON_MARGIN


def _combine_masks(
    segmentation_masks: list | None, allowed_indices: list[int]
) -> np.ndarray | None:
    if not segmentation_masks or not allowed_indices:
        return None

    selected = [
        np.squeeze(segmentation_masks[i].numpy_view())
        for i in allowed_indices
        if i < len(segmentation_masks)
    ]
    if not selected:
        return None
    return np.maximum.reduce(selected).astype(np.float32)


def _mask_to_alpha(combined: np.ndarray, threshold: float, feather_px: int) -> np.ndarray:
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
    return np.clip(alpha_float * 255.0, 0, 255).astype(np.uint8)


def build_cutout_rgba(
    rgba_full: np.ndarray,
    segmentation_masks: list | None,
    allowed_indices: list[int],
    threshold: float,
    feather_px: int,
    inplace: bool = False,
) -> np.ndarray:
    height, width = rgba_full.shape[:2]
    combined = _combine_masks(segmentation_masks, allowed_indices)
    if combined is None:
        if inplace:
            rgba_full.fill(0)
            return rgba_full
        return np.zeros((height, width, 4), dtype=np.uint8)
    if combined.shape[:2] != (height, width):
        combined = cv2.resize(combined, (width, height), interpolation=cv2.INTER_CUBIC)
    alpha = _mask_to_alpha(combined, threshold, feather_px)
    cutout = rgba_full if inplace else rgba_full.copy()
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


def build_person_canvas_from_frame(
    frame_bgr: np.ndarray,
    segmentation_masks: list | None,
    allowed_indices: list[int],
    threshold: float,
    feather_px: int,
    canvas_size: int = PERSON_CANVAS,
    margin: float = PERSON_MARGIN,
) -> tuple[np.ndarray, dict]:
    """Build the Act 2 sprite directly from the source ROI and its mask."""
    canvas = np.zeros((canvas_size, canvas_size, 4), dtype=np.uint8)
    combined = _combine_masks(segmentation_masks, allowed_indices)
    if combined is None:
        return canvas, {"visible": False, "fill": 0.0, "aspect": 0.0}

    frame_h, frame_w = frame_bgr.shape[:2]
    mask_h, mask_w = combined.shape[:2]
    feather_scale = min(mask_w / frame_w, mask_h / frame_h)
    mask_feather = round(feather_px * feather_scale) if feather_px > 0 else 0
    if feather_px > 0:
        mask_feather = max(mask_feather, 1)
    alpha_mask = _mask_to_alpha(combined, threshold, mask_feather)
    ys, xs = np.nonzero(alpha_mask > 8)
    if ys.size == 0:
        return canvas, {"visible": False, "fill": 0.0, "aspect": 0.0}

    mx0, mx1 = int(xs.min()), int(xs.max()) + 1
    my0, my1 = int(ys.min()), int(ys.max()) + 1
    x0 = max(0, int(np.floor(mx0 * frame_w / mask_w)))
    x1 = min(frame_w, int(np.ceil(mx1 * frame_w / mask_w)))
    y0 = max(0, int(np.floor(my0 * frame_h / mask_h)))
    y1 = min(frame_h, int(np.ceil(my1 * frame_h / mask_h)))

    crop_w, crop_h = x1 - x0, y1 - y0
    scale = min(canvas_size * margin / float(crop_w), canvas_size * margin / float(crop_h))
    new_w = max(1, round(crop_w * scale))
    new_h = max(1, round(crop_h * scale))

    rgb_crop = cv2.cvtColor(frame_bgr[y0:y1, x0:x1], cv2.COLOR_BGR2RGB)
    rgb = cv2.resize(rgb_crop, (new_w, new_h), interpolation=cv2.INTER_AREA)
    mask_crop = alpha_mask[my0:my1, mx0:mx1]
    alpha = cv2.resize(mask_crop, (new_w, new_h), interpolation=cv2.INTER_AREA)

    alpha_float = alpha.astype(np.float32)[:, :, None] / 255.0
    premultiplied = rgb.astype(np.float32) * alpha_float
    rgb_small = premultiplied / np.maximum(alpha_float, 1e-6)
    rgba_small = np.concatenate(
        [np.clip(rgb_small, 0, 255), alpha_float * 255.0], axis=2
    ).astype(np.uint8)

    px = (canvas_size - new_w) // 2
    py = canvas_size - new_h
    canvas[py : py + new_h, px : px + new_w] = rgba_small
    return canvas, {
        "visible": True,
        "fill": round(new_h / float(canvas_size), 4),
        "aspect": round(new_w / float(new_h), 4),
    }
