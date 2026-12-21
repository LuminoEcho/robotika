"""Score the webcam audit set (data/audit) against the trained model.

`scripts/capture_audit.py` writes data/audit/<class>/*.jpg plus data/audit/metadata.csv.
Outputs the webcam number reported next to the HaGRID validation score: 5-class macro-F1,
confusion matrix, per-hand F1, flip consistency and the reject class false-drive rate.

    python scripts/eval_audit.py
    python scripts/eval_audit.py --onnx models/gesture_mobilenetv3.onnx
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from common.preprocess import crop_to_nchw, crop_side_px  # noqa: E402


def load_rows(csv_path: Path) -> list[dict]:
    """Read metadata.csv, header or not.

    A pre-existing empty metadata.csv made capture_audit skip writeheader(), so a whole
    audit set can land on disk with no header row. Rows are positional, so the
    header can be re-attached from the schema; sniff the first cell instead of trusting
    DictReader, which would silently turn frame 0 into the column names.
    """
    fields = (["file", "class_id", "class_name", "hand", "raw_hand", "crop_side", "ts"]
              + [f"lm{i}" for i in range(42)])
    with open(csv_path, newline="", encoding="utf-8") as fh:
        raw = [r for r in csv.reader(fh) if r]
    if not raw:
        return []
    if raw[0][0] == "file":
        header, raw = raw[0], raw[1:]
    else:
        header = fields[: len(raw[0])]
        print(f"note: {csv_path.name} has no header row; reading {len(header)} columns positionally")
    rows = [dict(zip(header, r)) for r in raw]
    # the CSV is appended to across sessions; keep the latest row per file
    latest = {}
    for r in rows:
        latest[r["file"]] = r
    return sorted(latest.values(), key=lambda r: r["file"])


def confusion(y_true, y_pred, labels):
    n = len(labels)
    m = np.zeros((n, n), dtype=int)
    idx = {c: i for i, c in enumerate(labels)}
    for t, p in zip(y_true, y_pred):
        m[idx[t], idx[p]] += 1
    return m


def macro_f1(y_true, y_pred, labels, all_labels):
    # a command frame the model rejects lands in the 'other' column: that is a miss for
    # the command class, so the matrix must cover all classes while F1 is scored over the
    # command classes only. Building the matrix over `labels` alone raises KeyError.
    m = confusion(y_true, y_pred, all_labels)
    idx = {c: i for i, c in enumerate(all_labels)}
    f1s, recalls = [], {}
    for c in labels:
        i = idx[c]
        tp = m[i, i]
        prec = tp / m[:, i].sum() if m[:, i].sum() else 0.0
        rec = tp / m[i, :].sum() if m[i, :].sum() else 0.0
        recalls[c] = rec
        f1s.append(2 * prec * rec / (prec + rec) if prec + rec else 0.0)
    return float(np.mean(f1s)), recalls, m


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audit", default="data/audit")
    ap.add_argument("--meta", default="models/model_meta.json")
    ap.add_argument("--onnx", default=None)
    ap.add_argument("--out", default="data/audit/eval.json")
    args = ap.parse_args()

    import onnxruntime as ort

    meta = json.loads((ROOT / args.meta).read_text(encoding="utf-8"))
    classes, size = meta["class_names"], int(meta["input_size"])
    onnx = args.onnx or meta["onnx"]
    so = ort.SessionOptions()
    so.intra_op_num_threads = 4
    sess = ort.InferenceSession(str(ROOT / "models" / onnx), sess_options=so,
                                providers=["CPUExecutionProvider"])
    iname, oname = sess.get_inputs()[0].name, sess.get_outputs()[0].name

    csv_path = ROOT / args.audit / "metadata.csv"
    rows = load_rows(csv_path)
    if not rows:
        print(f"no rows in {csv_path}; run scripts/capture_audit.py first")
        return 1

    def predict(img_rgb):
        logits = sess.run([oname], {iname: crop_to_nchw(img_rgb)})[0][0]
        e = np.exp(logits - logits.max())
        prob = e / e.sum()
        return classes[int(prob.argmax())], float(prob.max())

    y_true, y_pred, hands, conf = [], [], [], []
    flip_dis, n_flip = 0, 0
    for r in rows:
        path = ROOT / args.audit / r["file"]
        img = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if img is None:
            continue
        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        if rgb.shape[0] != size:
            rgb = cv2.resize(rgb, (size, size), interpolation=cv2.INTER_AREA)
        pred, p = predict(rgb)
        y_true.append(r["class_name"])
        y_pred.append(pred)
        hands.append(r.get("hand", "?"))
        conf.append(p)
        p2, _ = predict(np.ascontiguousarray(rgb[:, ::-1]))
        n_flip += 1
        flip_dis += int(p2 != pred)

    cmd_classes = [c for c in classes if c != "other"]
    mt = [t for t in y_true if t != "other"]
    mp = [p for t, p in zip(y_true, y_pred) if t != "other"]
    f1, recalls, cm5 = macro_f1(mt, mp, cmd_classes, classes)

    oth = [p for t, p in zip(y_true, y_pred) if t == "other"]
    fd = float(np.mean([p != "other" for p in oth])) if oth else 0.0

    per_hand = {}
    for h in sorted(set(hands)):
        ht = [t for t, hh in zip(y_true, hands) if hh == h and t != "other"]
        hp = [p for t, hh, p in zip(y_true, hands, y_pred) if hh == h and t != "other"]
        if ht:
            per_hand[h] = round(macro_f1(ht, hp, cmd_classes, classes)[0], 4)

    cm = confusion(y_true, y_pred, classes)
    print(f"audit frames: {len(y_true)}  (command {len(mt)}, other {len(oth)})")
    print(f"5-class macro-F1: {f1:.4f}")
    print("per-class recall:", {k: round(v, 3) for k, v in recalls.items()})
    print("per-hand macro-F1:", per_hand)
    print(f"other false-drive per frame: {100 * fd:.1f}%")
    print(f"hflip disagreement: {100 * flip_dis / max(1, n_flip):.1f}%")
    print("confusion (rows=true, cols=pred):")
    print(f"{'':>8s}" + "".join(f"{c:>8s}" for c in classes))
    for i, c in enumerate(classes):
        print(f"{c:>8s}" + "".join(f"{int(v):>8d}" for v in cm[i]))

    out = {"n": len(y_true), "macro_f1_5cls": round(f1, 4),
           "per_class_recall": {k: round(v, 4) for k, v in recalls.items()},
           "per_hand_macro_f1": per_hand,
           "other_false_drive_per_frame": round(fd, 4),
           "hflip_disagreement": round(flip_dis / max(1, n_flip), 4),
           "confusion": cm.tolist(), "classes": classes, "onnx": onnx}
    Path(ROOT / args.out).write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"saved {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
