"""End-to-end smoke test of the runtime chain.

Camera -> mirror -> HandLandmarker -> anatomical crop -> ONNX -> FSM -> serial byte,
with one tagged line printed per link and a short FPS/latency report at the end.

    python scripts/smoke_e2e.py --dry-run            # no robot, prints bytes
    python scripts/smoke_e2e.py --port COM11         # writes to the robot
    python scripts/smoke_e2e.py --fake-camera        # no webcam: exercises every link except detection

The first 30 detected frames also settle handedness: the runtime mirrors the frame, and
mediapipe's Tasks API documents that "passing a horizontally mirrored image will invert
these outputs". The result is written back into models/model_meta.json.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from common.preprocess import crop_to_nchw, extract_hand_crop_rgb  # noqa: E402
from common.fsm import GestureFSM  # noqa: E402
from common.camera import open_camera  # noqa: E402
from common.serial_link import SerialLink  # noqa: E402


def load_meta(path: Path) -> dict:
    meta = json.loads(path.read_text(encoding="utf-8"))
    need = ("input_size", "class_names", "cmd_bytes")
    missing = [k for k in need if k not in meta]
    if missing:
        raise SystemExit(f"model_meta.json missing keys: {missing}")
    if len(meta["class_names"]) != len(meta["cmd_bytes"]):
        raise SystemExit("class_names and cmd_bytes length mismatch")
    return meta


def build_ort(path: Path):
    import onnxruntime as ort

    so = ort.SessionOptions()
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    so.intra_op_num_threads = 4
    sess = ort.InferenceSession(str(path), sess_options=so,
                                providers=["CPUExecutionProvider"])
    return sess, sess.get_inputs()[0].name, sess.get_outputs()[0].name


def build_detector(task_path: Path):
    from mediapipe.tasks.python import BaseOptions
    from mediapipe.tasks.python import vision as V

    return V.HandLandmarker.create_from_options(
        V.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(task_path)),
            running_mode=V.RunningMode.VIDEO,
            num_hands=1,
            min_hand_detection_confidence=0.5,
            min_hand_presence_confidence=0.5,
            min_tracking_confidence=0.5,
        )
    )


class FakeCamera:
    """No webcam: a moving gradient so the loop, not the detector, is under test."""

    def __init__(self, w: int = 640, h: int = 480):
        self.w, self.h, self.i = w, h, 0

    def isOpened(self) -> bool:
        return True

    def read(self):
        self.i += 1
        img = np.zeros((self.h, self.w, 3), dtype=np.uint8)
        img[:, :, 1] = (self.i * 3) % 255
        return True, img

    def set(self, *_):
        return True

    def release(self):
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=None)
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--onnx", default="models/gesture_mobilenetv3.onnx")
    ap.add_argument("--meta", default="models/model_meta.json")
    ap.add_argument("--task", default="models/hand_landmarker.task")
    ap.add_argument("--frames", type=int, default=120)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--fake-camera", action="store_true")
    args = ap.parse_args()

    import mediapipe as mp  # imported late so --help works without it

    meta_path = ROOT / args.meta
    meta = load_meta(meta_path)
    onnx_path = ROOT / args.onnx
    if not onnx_path.exists():
        raise SystemExit(f"missing {onnx_path}: export the model from the training notebook")

    sess, in_name, out_name = build_ort(onnx_path)
    detector = build_detector(ROOT / args.task)

    if args.fake_camera:
        cap = FakeCamera()
        src = "fake"
    else:
        cap, src = open_camera(args.camera)
    if not cap.isOpened():
        raise SystemExit("camera did not open")

    link = SerialLink(args.port or meta.get("port"), args.baud, args.dry_run,
                      meta.get("heartbeat_s", 0.10))
    fsm = GestureFSM(
        stop_conf=meta["stop_conf"], enter_conf=meta["enter_conf"],
        hold_conf=meta["hold_conf"], n_enter=meta["n_enter"],
        n_stop=meta["n_stop"], n_no_hand=meta["n_no_hand"],
        reverse_deadtime_s=meta["reverse_deadtime_s"],
    )

    print(f"[BOOT] onnx={onnx_path.name} classes={meta['class_names']} "
          f"bytes={meta['cmd_bytes']} input={meta['input_size']} src={src}")

    last_ts, hand_labels, mirror_oks = 0, [], []
    t_first = time.monotonic()
    fps = 0.0
    prev_t = t_first
    try:
        for i in range(args.frames):
            ok, frame = cap.read()
            if not ok:
                link.write("0", time.monotonic(), force=True)
                raise SystemExit("[CAM] frame read failed")
            if i == 0:
                print(f"[CAM] {frame.shape[1]}x{frame.shape[0]} BGR fps=~30.0 ({src})")

            if meta.get("mirror_frame", True):
                frame = cv2.flip(frame, 1)
            rgb = np.ascontiguousarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))

            t0 = time.perf_counter()
            ts = max(last_ts + 1, int(t0 * 1000))
            last_ts = ts
            res = detector.detect_for_video(
                mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)
            lm_ms = (time.perf_counter() - t0) * 1000

            pred_cmd, conf = None, 0.0
            if res.hand_landmarks:
                hand = res.hand_landmarks[0]
                xs = [lm.x for lm in hand]
                # physical right hand, palm to camera: thumb sits left of the pinky on screen
                mirror_oks.append(xs[4] < xs[20])
                if res.handedness:
                    hand_labels.append(res.handedness[0][0].category_name)
                crop, side = extract_hand_crop_rgb(rgb, hand, meta["input_size"])
                if i < 3 or lm_ms > 30:
                    print(f"[LM] hands=1 raw_hand={hand_labels[-1] if hand_labels else '?'} "
                          f"lm_ms={lm_ms:.1f}")
                    print(f"[CROP] shape={crop.shape} dtype={crop.dtype} side_px={side} "
                          f"pad_ok={crop.shape[0] == meta['input_size']}")

                t1 = time.perf_counter()
                logits = sess.run([out_name], {in_name: crop_to_nchw(crop)})[0][0]
                ort_ms = (time.perf_counter() - t1) * 1000
                probs = np.exp(logits - logits.max())
                probs /= probs.sum()
                idx = int(np.argmax(probs))
                conf = float(probs[idx])
                pred_cmd = meta["cmd_bytes"][idx]
                if i < 3:
                    print(f"[ONNX] logits_shape={logits.shape} argmax={idx} "
                          f"class={meta['class_names'][idx]} p={conf:.3f} "
                          f"ort_ms={ort_ms:.1f} finite={bool(np.isfinite(logits).all())}")

            now = time.monotonic()
            cmd = fsm.update(pred_cmd, conf, now)
            link.write(cmd, now)
            if i < 3 or (pred_cmd is None and i % 20 == 0):
                print(f"[FSM] stable_cmd={cmd} streak={fsm._cand_streak}/{fsm.n_enter} "
                      f"deadtime={fsm._pending is not None}")

            dt = max(now - prev_t, 1e-9)
            prev_t = now
            fps = 1.0 / dt if fps == 0 else 0.9 * fps + 0.1 * (1.0 / dt)
            if i and i % 20 == 0:
                print(f"[PERF] frames={i} fps={fps:.1f} lm_ms={lm_ms:.1f}")
    finally:
        link.close()
        cap.release()
        detector.close()

    if hand_labels and not args.fake_camera:
        raw_mode = Counter(hand_labels).most_common(1)[0][0]
        phys_right = sum(mirror_oks) >= (len(mirror_oks) / 2) if mirror_oks else None
        inverted = (raw_mode == "Left") if phys_right else None
        meta["handedness_inverted"] = inverted
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        print(f"[HAND] most_common_raw_label={raw_mode} invert_assumption={'Right' if phys_right else 'Left'}"
              f" -> handedness_inverted={inverted} (saved)")
    print("[OK] smoke complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
