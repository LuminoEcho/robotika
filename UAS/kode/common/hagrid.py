"""HaGRID annotation handling, shared by the Colab pipeline and local checks.

Kept dependency-light (stdlib only) so it can be unit-tested without torch, mediapipe
or a 3.5 GB download, and then injected verbatim into the Colab notebook from this file
(one source of truth - see notebooks/build_notebook.py).

Annotation shape, per image id, in ann_train_val/<label>.json:
    {"bboxes": [[x, y, w, h], ...],          normalised 0..1
     "labels": ["palm", "no_gesture", ...],  one per bbox
     "leading_hand": "left" | "right",
     "leading_conf": 1.0,
     "user_id": "<sha256>"}

Image members are hagrid-sample-120k-384p/hagrid_120k/train_val_<label>/<image_id>.jpg
"""
from __future__ import annotations

import random

# Command classes and the HaGRID labels that feed them. `palm` and `stop` are merged
# because the FSM does not care which of the two open-palm variants the user shows.
TARGET_LABELS: dict[str, set[str]] = {
    "stop": {"palm", "stop"},
    "forward": {"peace"},
    "left": {"ok"},
    "right": {"rock"},
    "back": {"dislike"},
    # Active non-command shapes plus the passive second hand. Excludes the *_inverted
    # near-duplicates of peace/stop and two_up*, which would add label noise for no gain.
    "other": {"fist", "like", "one", "call", "three", "three2", "four", "mute", "no_gesture"},
}

CLASS_ORDER = ["stop", "forward", "left", "right", "back", "other"]
LABEL_TO_CLASS = {lab: cls for cls, labs in TARGET_LABELS.items() for lab in labs}


def bbox_px(bbox, width: int, height: int) -> tuple[float, float, float, float]:
    """Normalised (x, y, w, h) -> pixel (x, y, w, h). Four elements: iou() needs a box."""
    return bbox[0] * width, bbox[1] * height, bbox[2] * width, bbox[3] * height


def bbox_max_side_px(bbox, width: int, height: int) -> float:
    """Longest side of a normalised box in pixels - the size filter's quantity."""
    return max(bbox[2] * width, bbox[3] * height)


def iou(a, b) -> float:
    """IoU of two pixel-space (x, y, w, h) boxes."""
    ax2, ay2 = a[0] + a[2], a[1] + a[3]
    bx2, by2 = b[0] + b[2], b[1] + b[3]
    ix, iy = max(0.0, min(ax2, bx2) - max(a[0], b[0])), max(0.0, min(ay2, by2) - max(a[1], b[1]))
    inter = ix * iy
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union > 0 else 0.0


def landmarks_bbox_px(landmarks, width: int, height: int):
    """Axis-aligned pixel box around a MediaPipe hand."""
    xs = [lm.x * width for lm in landmarks]
    ys = [lm.y * height for lm in landmarks]
    return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)


def collect_candidates(ann: dict, min_norm_side: float = 0.15,
                       per_user_cap: int = 2) -> list[dict]:
    """Turn one annotation dict into crop candidates.

    Only one box per image is taken: the box whose label maps to a target class. A
    `no_gesture` box is only taken when the image carries no command-class label, so a
    command image is never used as an `other` sample of its own second hand.
    """
    out: list[dict] = []
    per_user: dict[tuple[str, str], int] = {}

    for image_id, entry in ann.items():
        labels = entry.get("labels") or []
        boxes = entry.get("bboxes") or []
        if not labels or not boxes or len(labels) != len(boxes):
            continue

        # Prefer a command-class box; otherwise fall back to the passive no_gesture hand.
        pick = None
        for lab, box in zip(labels, boxes):
            if lab in LABEL_TO_CLASS and lab != "no_gesture" and max(box[2], box[3]) >= min_norm_side:
                pick = (lab, box)
                break
        if pick is None:
            for lab, box in zip(labels, boxes):
                if lab == "no_gesture" and max(box[2], box[3]) >= min_norm_side:
                    pick = (lab, box)
                    break
        if pick is None:
            continue

        label, box = pick
        cls = LABEL_TO_CLASS[label]
        user = entry.get("user_id") or "unknown"
        key = (cls, user)
        if per_user.get(key, 0) >= per_user_cap:
            continue
        per_user[key] = per_user.get(key, 0) + 1

        out.append({
            "class_name": cls,
            "image_id": image_id,
            "ha_label": label,
            "bbox": [float(v) for v in box],
            "user_id": user,
            "leading_hand": entry.get("leading_hand", "unknown"),
        })
    return out


def split_by_user(records: list[dict], seed: int = 42,
                  fracs: tuple[float, float, float] = (0.70, 0.15, 0.15)) -> dict[str, list[dict]]:
    """Split by subject, never by image.

    Frame-level (or image-level) splitting puts the same person, room and camera into
    train and test, which is how a 0.99 validation score happens with a model that fails
    in a new room.
    """
    users = sorted({r["user_id"] for r in records})
    rng = random.Random(seed)
    rng.shuffle(users)

    n = len(users)
    n_train = int(round(n * fracs[0]))
    n_val = int(round(n * fracs[1]))
    train_u = set(users[:n_train])
    val_u = set(users[n_train:n_train + n_val])
    test_u = set(users[n_train + n_val:])

    assert not (train_u & val_u) and not (train_u & test_u) and not (val_u & test_u)
    assert len(train_u) + len(val_u) + len(test_u) == n

    splits = {"train": [], "val": [], "test": []}
    for r in records:
        if r["user_id"] in train_u:
            splits["train"].append(r)
        elif r["user_id"] in val_u:
            splits["val"].append(r)
        else:
            splits["test"].append(r)
    return splits


def balanced_slice(records: list[dict], per_class: int, seed: int = 0) -> list[dict]:
    """Take up to per_class records per class, spread over as many users as possible."""
    rng = random.Random(seed)
    out: list[dict] = []
    for cls in CLASS_ORDER:
        pool = [r for r in records if r["class_name"] == cls]
        rng.shuffle(pool)
        seen: dict[str, int] = {}
        picked = []
        # first pass: one per user for subject diversity, then fill round-robin
        for r in pool:
            if len(picked) >= per_class:
                break
            if seen.get(r["user_id"], 0) == 0:
                seen[r["user_id"]] = 1
                picked.append(r)
        for r in pool:
            if len(picked) >= per_class:
                break
            if r not in picked and seen.get(r["user_id"], 0) < 2:
                seen[r["user_id"]] = seen.get(r["user_id"], 0) + 1
                picked.append(r)
        out.extend(picked)
    return out
