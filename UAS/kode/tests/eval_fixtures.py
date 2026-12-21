"""Score a model on the saved fixture crops (tests/fixtures/crops/<class>/*.jpg).

Tiny (19 crops) but real: it is the fastest way to confirm an exported model predicts
the right class on images it has never seen, before touching the webcam.

    python tests/eval_fixtures.py --onnx models/gesture_mobilenetv3.onnx
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import onnxruntime as ort  # noqa: E402

from common.preprocess import crop_to_nchw  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--onnx", default="models/gesture_mobilenetv3.onnx")
    ap.add_argument("--meta", default="models/model_meta.json")
    args = ap.parse_args()

    meta = json.loads((ROOT / args.meta).read_text(encoding="utf-8"))
    classes = meta["class_names"]
    size = int(meta["input_size"])

    so = ort.SessionOptions()
    so.intra_op_num_threads = 4
    sess = ort.InferenceSession(str(ROOT / args.onnx), sess_options=so,
                                providers=["CPUExecutionProvider"])
    iname, oname = sess.get_inputs()[0].name, sess.get_outputs()[0].name

    files = sorted((ROOT / "tests" / "fixtures" / "crops").rglob("*.jpg"))
    right = 0
    conf = Counter()
    for f in files:
        true_cls = f.parent.name
        bgr = cv2.imread(str(f), cv2.IMREAD_COLOR)
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        if rgb.shape[0] != size:
            rgb = cv2.resize(rgb, (size, size), interpolation=cv2.INTER_AREA)
        logits = sess.run([oname], {iname: crop_to_nchw(rgb)})[0][0]
        p = np.exp(logits - logits.max())
        p /= p.sum()
        pred = classes[int(p.argmax())]
        conf[pred] += 1
        ok = pred == true_cls
        right += ok
        print(f"{'OK ' if ok else 'BAD'} {f.name:28s} true={true_cls:8s} "
              f"pred={pred:8s} p={p.max():.3f}")
    n = len(files)
    print(f"\nfixture accuracy: {right}/{n} = {100 * right / max(1, n):.1f}%")
    print("predictions:", dict(conf))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
