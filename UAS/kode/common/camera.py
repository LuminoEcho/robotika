"""Open the first webcam that delivers the requested size at a usable frame rate.

Measured on this laptop: the naive `VideoCapture(0, CAP_DSHOW)` is
wrong here in three separate ways:

    DSHOW idx0  -> 1280x720 @ 15 fps (ignores the 640x480 request, refuses to go faster)
    MSMF  idx0  -> 1280x720 @ 30 fps (still ignores the size request)
    MSMF  idx1  ->  640x480 @ 30-31 fps  <- the one we want

So candidates are tried in order and scored on two things: exact requested size, then a
*measured* frame rate over 15 reads (driver-claimed FPS is not trustworthy). The first
candidate passing both wins; the best near-miss is returned with a warning instead of
failing, because a working camera at the wrong size still runs the pipeline.
"""
from __future__ import annotations

import time

import cv2

_BACKENDS = (("MSMF", cv2.CAP_MSMF), ("DSHOW", cv2.CAP_DSHOW), ("ANY", cv2.CAP_ANY))


def _open(idx: int, be: int, width: int, height: int):
    cap = cv2.VideoCapture(idx, be)
    if not cap.isOpened():
        cap.release()
        return None
    # props must be set BEFORE the first read: after the stream starts DSHOW ignores them
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    cap.set(cv2.CAP_PROP_FPS, 30)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    ok, frame = cap.read()
    if not ok or frame is None:
        cap.release()
        return None
    return cap, frame


def _measured_fps(cap, n: int = 15) -> float:
    t0, got = time.perf_counter(), 0
    for _ in range(n):
        ok, _ = cap.read()
        got += bool(ok)
    return got / max(time.perf_counter() - t0, 1e-6)


def open_camera(preferred: int = 0, width: int = 640, height: int = 480,
                min_fps: float = 24.0):
    order = [preferred] + [i for i in range(4) if i != preferred]
    fallback = None
    tried = []

    for idx in order:
        for name, be in _BACKENDS:
            r = _open(idx, be, width, height)
            if r is None:
                tried.append(f"{name}:{idx}=closed")
                continue
            cap, frame = r
            got = f"{frame.shape[1]}x{frame.shape[0]}"
            if (frame.shape[1], frame.shape[0]) != (width, height):
                tried.append(f"{name}:{idx}={got}(size)")
                if fallback is None:
                    fallback = (cap, f"index={idx} backend={name} got={got} "
                                      f"(size mismatch, requested {width}x{height}) [FALLBACK]")
                else:
                    cap.release()
                continue
            fps = _measured_fps(cap)
            if fps >= min_fps:
                if fallback is not None:
                    fallback[0].release()
                return cap, f"index={idx} backend={name} requested={width}x{height} got={got} fps={fps:.0f}"
            tried.append(f"{name}:{idx}={got}@{fps:.0f}fps")
            if fallback is None:
                fallback = (cap, f"index={idx} backend={name} got={got} fps={fps:.0f} (slow) [FALLBACK]")
            else:
                cap.release()

    if fallback is not None:
        return fallback
    raise RuntimeError("no usable webcam. Tried: " + ", ".join(tried))
