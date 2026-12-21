"""Record the webcam audit set (eval only), both hands.

This is not training data. It shows what the HaGRID-trained model does on this laptop, in
this room, at this distance; the capture count lands in data/audit/metadata.csv (202 frames
for the reported audit).

    python scripts/capture_audit.py

Keys: 0-5 select class, H toggles hand label, SPACE captures (gated), R clears the last
capture, Q quits. A capture is accepted only if 333 ms have passed AND the crop moved, so
holding still cannot pad the set with near-duplicates.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from common.preprocess import extract_hand_crop_rgb, landmark_features_42  # noqa: E402
from common.camera import open_camera  # noqa: E402

TARGET_PER_BUCKET = 20
KEYS = {ord("0"): 0, ord("1"): 1, ord("2"): 2, ord("3"): 3, ord("4"): 4, ord("5"): 5}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--out", default="data/audit")
    ap.add_argument("--meta", default="models/model_meta.json")
    args = ap.parse_args()

    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions
    from mediapipe.tasks.python import vision as V

    meta = json.loads((ROOT / args.meta).read_text(encoding="utf-8"))
    size = int(meta["input_size"])
    classes = meta["class_names"]

    out_dir = ROOT / args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "metadata.csv"
    fields = (["file", "class_id", "class_name", "hand", "raw_hand", "crop_side", "ts"]
              + [f"lm{i}" for i in range(42)])
    new_file = not csv_path.exists() or csv_path.stat().st_size == 0
    fh = open(csv_path, "a", newline="", encoding="utf-8")
    writer = csv.DictWriter(fh, fieldnames=fields)
    if new_file:
        writer.writeheader()

    detector = V.HandLandmarker.create_from_options(V.HandLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(ROOT / "models" / "hand_landmarker.task")),
        running_mode=V.RunningMode.VIDEO, num_hands=1,
        min_hand_detection_confidence=0.5, min_hand_presence_confidence=0.5,
        min_tracking_confidence=0.5))

    try:
        cap, src = open_camera(args.camera)
    except RuntimeError as exc:
        raise SystemExit(str(exc))
    print(f"[CAM] {src}")

    counts = {(c, h): 0 for c in classes for h in ("L", "R")}
    cls_i, hand = 0, "R"
    last_save, prev_crop = 0.0, None
    last_ts = 0
    history: list[Path] = []

    print("keys: 0-5 class | h hand | space capture | r undo | q quit")
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if meta.get("mirror_frame", True):
                frame = cv2.flip(frame, 1)
            rgb = np.ascontiguousarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            ts = max(last_ts + 1, int(time.monotonic() * 1000))
            last_ts = ts
            res = detector.detect_for_video(
                mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)

            hand_lms = res.hand_landmarks[0] if res.hand_landmarks else None
            crop = None
            if hand_lms:
                crop, side = extract_hand_crop_rgb(rgb, hand_lms, size)
                for lm in hand_lms:
                    cv2.circle(frame, (int(lm.x * frame.shape[1]), int(lm.y * frame.shape[0])),
                               2, (0, 220, 0), -1)

            done = counts[(classes[cls_i], hand)]
            hud = f"{cls_i}:{classes[cls_i]} hand={hand} {done}/{TARGET_PER_BUCKET}"
            cv2.putText(frame, hud, (12, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                        (0, 255, 0) if done < TARGET_PER_BUCKET else (0, 200, 255), 2)
            if crop is not None:
                thumb = cv2.resize(crop, (160, 160), interpolation=cv2.INTER_AREA)
                frame[frame.shape[0] - 170:frame.shape[0] - 10,
                      frame.shape[1] - 170:frame.shape[1] - 10] = cv2.cvtColor(thumb, cv2.COLOR_RGB2BGR)
            cv2.imshow("audit capture", frame)

            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            if key in KEYS:
                cls_i = KEYS[key]
            elif key in (ord("h"), ord("H")):
                hand = "L" if hand == "R" else "R"
            elif key in (ord("r"), ord("R")) and history:
                victim = history.pop()
                row = next((r for r in csv_rows(csv_path) if r["file"] == victim.name), None)
                if victim.exists():
                    victim.unlink()
                if row:
                    counts[(row["class_name"], row["hand"])] -= 1
                print("removed", victim.name)
            elif key == ord(" "):
                now = time.monotonic()
                if crop is None:
                    print("no hand - nothing saved")
                    continue
                if now - last_save < 0.333:
                    print("too soon (<333 ms)")
                    continue
                moved = prev_crop is None or float(np.abs(crop.astype(np.int16)
                                                          - prev_crop.astype(np.int16)).mean()) >= 6.0
                if not moved:
                    print("hand not moving - vary position/distance")
                    continue

                cls = classes[cls_i]
                d = out_dir / cls
                d.mkdir(parents=True, exist_ok=True)
                name = f"{cls}_{hand}_{counts[(cls, hand)]:02d}.jpg"
                cv2.imwrite(str(d / name), cv2.cvtColor(crop, cv2.COLOR_RGB2BGR),
                            [cv2.IMWRITE_JPEG_QUALITY, 95])
                feats = landmark_features_42(hand_lms).ravel()
                writer.writerow({
                    "file": f"{cls}/{name}", "class_id": cls_i, "class_name": cls, "hand": hand,
                    "raw_hand": res.handedness[0][0].category_name if res.handedness else "unknown",
                    "crop_side": side, "ts": round(now, 3),
                    **{f"lm{i}": round(float(v), 5) for i, v in enumerate(feats)}})
                fh.flush()
                counts[(cls, hand)] += 1
                last_save, prev_crop = now, crop.copy()
                history.append(d / name)
                print(f"saved {cls}/{name} side={side}")
    finally:
        fh.close()
        cap.release()
        detector.close()
        cv2.destroyAllWindows()

    total = sum(counts.values())
    print(f"\ncaptured {total} frames -> {out_dir}")
    for c in classes:
        print(f"  {c:8s} L={counts[(c, 'L')]:2d} R={counts[(c, 'R')]:2d}")
    short = [k for k, v in counts.items() if v < TARGET_PER_BUCKET]
    if short:
        print("incomplete buckets:", short[:8], "..." if len(short) > 8 else "")
    return 0


def csv_rows(path: Path):
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


if __name__ == "__main__":
    raise SystemExit(main())
