"""Shared preprocessing, imported by the Colab notebook AND the laptop runtime.

Parity is the whole point: if training crops and live crops come from two code paths
(PIL vs cv2, BGR vs RGB, bbox vs landmarks), the model scores well offline and fails
live with nothing in the logs to explain it.

Crop rule (DESIGN.md §3). The crop side is derived from the rigid palm
skeleton, never from the hand's bounding box: a box is larger for an open palm than for
a fist, so a box-scaled crop resamples each class by a different factor and the
classifier learns the resulting blur signature instead of the fingers.

    L_palm = max(||lm[0] - lm[9]||, ||lm[5] - lm[17]|| / 0.85)   two orthogonal palm axes
    side   = max(round(2.6 * L_palm), 64)                         pose-stable scale
"""
from __future__ import annotations

import math

import cv2
import numpy as np

PALM_SCALE_K = 2.6
PALM_WIDTH_RATIO = 0.85
MIN_ROI_PX = 64
INPUT_SIZE = 320
PAD_RGB = (114, 114, 114)

IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32).reshape(1, 1, 3)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32).reshape(1, 1, 3)


def palm_length_px(xs: list[float], ys: list[float]) -> float:
    """Rigid palm size in pixels. Orthogonal axes survive pitch/yaw up to ~45 degrees."""
    l_len = math.hypot(xs[9] - xs[0], ys[9] - ys[0])
    l_wid = math.hypot(xs[17] - xs[5], ys[17] - ys[5]) / PALM_WIDTH_RATIO
    return max(l_len, l_wid)


def crop_side_px(landmarks, width: int, height: int) -> int:
    """Square crop side for a MediaPipe hand (21 normalised landmarks)."""
    xs = [lm.x * width for lm in landmarks]
    ys = [lm.y * height for lm in landmarks]
    return max(int(round(PALM_SCALE_K * palm_length_px(xs, ys))), MIN_ROI_PX)


def extract_hand_crop_rgb(rgb: np.ndarray, landmarks, input_size: int = INPUT_SIZE):
    """Return (crop_uint8_rgb[input_size, input_size, 3], side_px).

    `rgb` must already be the frame the landmarks were detected on (mirrored, if the
    runtime mirrors; do not mix flip states, or the CNN sees a mirrored hand while any
    landmark features see an unmirrored one).
    """
    h, w = rgb.shape[:2]
    xs = [lm.x * w for lm in landmarks]
    ys = [lm.y * h for lm in landmarks]

    side = max(int(round(PALM_SCALE_K * palm_length_px(xs, ys))), MIN_ROI_PX)
    x1, x2, y1, y2 = min(xs), max(xs), min(ys), max(ys)
    cx, cy = 0.5 * (x1 + x2), 0.5 * (y1 + y2)

    sx1 = int(round(cx - side * 0.5))
    sy1 = int(round(cy - side * 0.5))
    sx2, sy2 = sx1 + side, sy1 + side

    xa, xb = max(0, sx1), min(w, sx2)
    ya, yb = max(0, sy1), min(h, sy2)
    if xa >= xb or ya >= yb:
        return np.full((input_size, input_size, 3), PAD_RGB, dtype=np.uint8), side

    crop = rgb[ya:yb, xa:xb]
    pad_l, pad_t = xa - sx1, ya - sy1
    pad_r, pad_b = sx2 - xb, sy2 - yb
    if pad_l or pad_t or pad_r or pad_b:
        crop = cv2.copyMakeBorder(crop, pad_t, pad_b, pad_l, pad_r,
                                  cv2.BORDER_CONSTANT, value=PAD_RGB)

    interp = cv2.INTER_AREA if side > input_size else cv2.INTER_LINEAR
    out = cv2.resize(crop, (input_size, input_size), interpolation=interp)
    return out, side


def crop_to_nchw(crop_rgb: np.ndarray) -> np.ndarray:
    """(S, S, 3) uint8 RGB -> (1, 3, S, S) float32 NCHW, ImageNet-normalised."""
    x = crop_rgb.astype(np.float32) * (1.0 / 255.0)
    x = (x - IMAGENET_MEAN) / IMAGENET_STD
    return np.ascontiguousarray(x.transpose(2, 0, 1)[None, ...], dtype=np.float32)


def landmark_features_42(landmarks) -> np.ndarray:
    """Wrist-centred, palm-scaled (x, y) for all 21 landmarks -> (1, 42).

    Same palm basis as the crop so the landmark MLP and the CNN see the same geometry.
    Used by the Colab feature dump and by run_robot.py - keep both on this function or
    the optional fusion silently mixes conventions.
    """
    pts = np.array([[lm.x, lm.y] for lm in landmarks], dtype=np.float32)
    rel = pts - pts[0]
    l_len = float(np.linalg.norm(rel[9]))
    l_wid = float(np.linalg.norm(rel[5] - rel[17])) / PALM_WIDTH_RATIO
    scale = max(l_len, l_wid, 1e-6)
    return (rel / scale).reshape(1, 42)
