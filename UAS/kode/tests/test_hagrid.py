"""Checks for common/hagrid.py, runnable without torch, mediapipe or the dataset.

    python tests/test_hagrid.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common.hagrid import (CLASS_ORDER, balanced_slice, bbox_max_side_px, bbox_px,
                           collect_candidates, iou, split_by_user)


def _entry(boxes, labels, user, hand="right"):
    return {"bboxes": boxes, "labels": labels, "user_id": user,
            "leading_hand": hand, "leading_conf": 1.0}


def test_picks_command_box_over_no_gesture():
    ann = {"a": _entry([[0.5, 0.5, 0.3, 0.3], [0.1, 0.1, 0.2, 0.2]], ["no_gesture", "palm"], "u1")}
    cands = collect_candidates(ann)
    assert len(cands) == 1, cands
    assert cands[0]["ha_label"] == "palm" and cands[0]["class_name"] == "stop"


def test_rejects_small_boxes():
    ann = {"a": _entry([[0.1, 0.1, 0.05, 0.05]], ["peace"], "u1")}
    assert collect_candidates(ann) == []


def test_no_gesture_only_image_becomes_other():
    ann = {"a": _entry([[0.2, 0.2, 0.3, 0.3]], ["no_gesture"], "u1")}
    cands = collect_candidates(ann)
    assert len(cands) == 1 and cands[0]["class_name"] == "other"


def test_unused_label_is_dropped():
    # two_up is deliberately excluded: a near-duplicate of peace adds label noise.
    ann = {"a": _entry([[0.2, 0.2, 0.3, 0.3]], ["two_up"], "u1")}
    assert collect_candidates(ann) == []


def test_per_user_cap():
    ann = {f"i{i}": _entry([[0.2, 0.2, 0.3, 0.3]], ["ok"], "same_user") for i in range(10)}
    assert len(collect_candidates(ann, per_user_cap=2)) == 2


def test_split_is_disjoint_and_complete():
    records = [{"class_name": "stop", "user_id": f"u{i}", "image_id": str(i)} for i in range(100)]
    sp = split_by_user(records)
    assert sum(len(v) for v in sp.values()) == 100
    tu = {r["user_id"] for r in sp["train"]}
    vu = {r["user_id"] for r in sp["val"]}
    te = {r["user_id"] for r in sp["test"]}
    assert not (tu & vu) and not (tu & te) and not (vu & te)
    assert len(tu) == 70 and len(vu) == 15 and len(te) == 15


def test_balanced_slice_prefers_distinct_users():
    pool = [{"class_name": c, "user_id": f"u{i}", "image_id": f"{c}{i}"}
            for c in ("stop", "forward") for i in range(50)]
    picked = balanced_slice(pool, per_class=10)
    assert len(picked) == 20
    for c in ("stop", "forward"):
        rows = [r for r in picked if r["class_name"] == c]
        assert len(rows) == 10
        assert len({r["user_id"] for r in rows}) >= 9


def test_bbox_and_iou():
    assert bbox_px([0.5, 0.25, 0.5, 0.25], 400, 800) == (200.0, 200.0, 200.0, 200.0)
    assert bbox_max_side_px([0.5, 0.25, 0.5, 0.25], 400, 800) == 200.0
    assert iou([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0
    assert iou([0, 0, 10, 10], [10, 0, 10, 10]) == 0.0
    assert 0.30 < iou([0, 0, 10, 10], [5, 0, 10, 10]) < 0.35
    # the box iou() receives must be the 4-tuple, not the two sides
    tb = bbox_px([0.2, 0.3, 0.4, 0.5], 1000, 1000)
    assert len(tb) == 4 and tb == (200.0, 300.0, 400.0, 500.0)


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except AssertionError as exc:
                fails += 1
                print(f"FAIL {name}: {exc}")
    print("classes:", CLASS_ORDER)
    print("FAILURES:", fails)
    raise SystemExit(1 if fails else 0)
