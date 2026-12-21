"""Live gesture control: webcam -> landmarks -> crop -> ONNX -> FSM -> COM11.

    python run_robot.py                 # uses port/baud from models/model_meta.json
    python run_robot.py --port COM11
    python run_robot.py --dry-run       # print bytes, never open the port
    python run_robot.py --no-window     # headless (no cv2 window, no key handling)

q or ESC quits. Closing the window quits. Every exit path sends '0'.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from common.fsm import GestureFSM  # noqa: E402
from common.camera import open_camera  # noqa: E402
from common.preprocess import crop_to_nchw, extract_hand_crop_rgb, landmark_features_42  # noqa: E402
from common.serial_link import SerialLink  # noqa: E402

WIN = "Gesture Robot"


def softmax(logits: np.ndarray) -> np.ndarray:
    e = np.exp(logits - float(np.max(logits)))
    return e / float(e.sum())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=None)
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--meta", default="models/model_meta.json")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-window", action="store_true")
    args = ap.parse_args()

    import mediapipe as mp
    import onnxruntime as ort
    from mediapipe.tasks.python import BaseOptions
    from mediapipe.tasks.python import vision as V

    meta_path = ROOT / args.meta
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    size = int(meta["input_size"])
    cmd_of_class = meta["cmd_bytes"]
    name_of_class = meta["class_names"]

    so = ort.SessionOptions()
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    so.intra_op_num_threads = 4
    sess = ort.InferenceSession(str(ROOT / "models" / meta["onnx"]), sess_options=so,
                                providers=["CPUExecutionProvider"])
    in_name, out_name = sess.get_inputs()[0].name, sess.get_outputs()[0].name

    mlp_sess = None
    if meta.get("mlp_onnx") and float(meta.get("fusion_alpha") or 0) > 0:
        mlp_sess = ort.InferenceSession(str(ROOT / "models" / meta["mlp_onnx"]),
                                        providers=["CPUExecutionProvider"])

    detector = V.HandLandmarker.create_from_options(
        V.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(ROOT / "models" / "hand_landmarker.task")),
            running_mode=V.RunningMode.VIDEO,
            num_hands=1,
            min_hand_detection_confidence=0.5,
            min_hand_presence_confidence=0.5,
            min_tracking_confidence=0.5,
        )
    )

    try:
        cap, src = open_camera(args.camera)
    except RuntimeError as exc:
        detector.close()
        raise SystemExit(str(exc))
    print(f"[CAM] {src}")

    link = SerialLink(args.port or meta.get("port"), int(meta.get("baud", 115200)),
                      dry_run=args.dry_run, heartbeat_s=float(meta.get("heartbeat_s", 0.10)))
    fsm = GestureFSM(
        stop_conf=meta["stop_conf"], enter_conf=meta["enter_conf"], hold_conf=meta["hold_conf"],
        n_enter=meta["n_enter"], n_stop=meta["n_stop"], n_no_hand=meta["n_no_hand"],
        reverse_deadtime_s=meta["reverse_deadtime_s"],
    )

    last_ts, fps, prev_t = 0, 0.0, time.monotonic()
    try:
        while True:
            loop_t = time.monotonic()
            ok, frame = cap.read()
            if not ok or frame is None:
                link.write("0", loop_t, force=True)
                raise SystemExit("camera frame read failed")
            if meta.get("mirror_frame", True):
                frame = cv2.flip(frame, 1)
            rgb = np.ascontiguousarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))

            ts = max(last_ts + 1, int(loop_t * 1000))
            last_ts = ts
            res = detector.detect_for_video(
                mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)

            pred_cmd, conf, pred_name = None, 0.0, "no_hand"
            if res.hand_landmarks:
                hand = res.hand_landmarks[0]
                crop, _ = extract_hand_crop_rgb(rgb, hand, size)
                logits = sess.run([out_name], {in_name: crop_to_nchw(crop)})[0][0]
                probs = softmax(logits)
                if mlp_sess is not None:
                    alpha = float(meta["fusion_alpha"])
                    feats = landmark_features_42(hand)
                    m_in = mlp_sess.get_inputs()[0].name
                    m_out = mlp_sess.get_outputs()[0].name
                    probs = (1 - alpha) * probs + alpha * softmax(mlp_sess.run([m_out], {m_in: feats})[0][0])
                idx = int(np.argmax(probs))
                conf = float(probs[idx])
                pred_cmd, pred_name = cmd_of_class[idx], name_of_class[idx]
                for lm in hand:
                    cv2.circle(frame, (int(lm.x * frame.shape[1]), int(lm.y * frame.shape[0])),
                               2, (0, 220, 0), -1)

            now = time.monotonic()
            cmd = fsm.update(pred_cmd, conf, now)
            link.write(cmd, now)

            dt = max(now - prev_t, 1e-9)
            prev_t = now
            fps = 1.0 / dt if fps == 0 else 0.9 * fps + 0.1 * (1.0 / dt)

            if not args.no_window:
                color = (0, 0, 255) if cmd == "0" else (0, 200, 0)
                label = name_of_class[cmd_of_class.index(cmd)] if cmd in cmd_of_class else ""
                cv2.putText(frame, f"CMD '{cmd}' ({label})", (12, 34),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.9, color, 2)
                cv2.putText(frame, f"raw={pred_name} p={conf:.2f} {fps:.1f} FPS",
                            (12, 64), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (235, 235, 235), 2)
                cv2.imshow(WIN, frame)
                key = cv2.waitKey(1) & 0xFF
                if key in (ord("q"), 27):
                    break
                try:
                    if cv2.getWindowProperty(WIN, cv2.WND_PROP_VISIBLE) < 1:
                        break
                except cv2.error:
                    break
    except KeyboardInterrupt:
        pass
    finally:
        link.close()
        cap.release()
        detector.close()
        if not args.no_window:
            cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
