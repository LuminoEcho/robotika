# Design notes

Hand gestures shown to a laptop webcam steer the iMCLab differential-drive robot. This file
records the design decisions, the measured results and the limits of the final model. The
short version and the file table are in `README.md`.

## 1. Goal and setting

The robot sits on a stand, so the demo is judged on the correct wheel turning for the correct
gesture. The host laptop sees a hand, classifies it into one of five commands or a reject class,
filters the decision over time and sends a single ASCII byte to the ESP32. Everything except
training runs on the laptop CPU; there is no GPU at run time and no extra sensor.

Fail-safe order of importance: a wrong byte must not drive the robot; a missed gesture should
fall back to stop; a stop must happen within a few frames.

## 2. Environment

| Item | Value |
| :--- | :--- |
| Robot | ESP32 iMCLab kit, L298N-class driver, differential drive, on a stand |
| Link | USB serial COM11, 115200 baud, one ASCII byte per command |
| Camera | laptop webcam, 640x480 at 31 fps (MSMF index 1 on this laptop) |
| Host | Windows 11, Ryzen 7 6800H, CPU-only inference |
| Runtime | Python, MediaPipe HandLandmarker (tasks API), onnxruntime CPU |
| Export | ONNX opset 17, `dynamo=False` |
| Training | Google Colab, free T4 GPU, dataset downloaded in the notebook |

Camera selection (`common/camera.py`) scores candidate backends by resolution and measured
frame rate. On this laptop DSHOW gives 720p at 15 fps and DSHOW index 0 is a virtual camera that
fails to open, so the scoring picks MSMF index 1 at 640x480, 31 fps.

## 3. Pipeline and crop rule

```
webcam -> mirror -> HandLandmarker (21 landmarks) -> palm-scaled crop 320x320
       -> MobileNetV3-Large ONNX -> softmax -> FSM -> 1 byte -> ESP32 -> L298N -> wheels
```

* The frame is mirrored once at source for both training crops and live inference. Steering
  then feels like a mirror. MediaPipe handedness output is inverted on mirrored input, so the
  physical hand is tracked separately (the dataset CSV stores `physical_hand_hint`).
* `L_palm = max(||lm0-lm9||, ||lm5-lm17|| / 0.85)`: two orthogonal palm axes, so the estimate
  stays near the true palm length up to roughly 45 degrees of tilt.
* Crop side `s = max(round(2.6 * L_palm), 64)`, square, centred on the landmark bounding box.
  Pads with grey `(114, 114, 114)` when the box leaves the frame, resizes to 320x320 with
  `INTER_AREA` when downsampling and `INTER_LINEAR` when upsampling. No rotation warp: a
  rotation-normalised crop would blur left and right pointing together, and with it `ok` and
  `rock`.
* Input is 320x320 RGB normalised with ImageNet mean and std. 320 keeps sensor detail that 224
  would discard; inference cost at 320 was measured, not assumed.
* Crops come from the landmarker, never from the annotation box: box size varies with pose,
  which would leak class-correlated zoom into the crop scale. `L_palm` and `s` are computed by
  one function in `common/preprocess.py`, imported by both the notebook and the runtime.
* On the 9,783 training crops the crop side ranges from 64 to 526 px (median 126), and the
  landmark box overlaps the annotated box with median IoU 0.64, minimum 0.25.

## 4. Vocabulary and byte map

HaGRID has no left or right pointing class. Commands are mapped onto distinct HaGRID gestures
instead of inventing poses; the `*_inverted` pairs are excluded (same silhouette, no direction).

| byte | command | gesture | HaGRID labels |
| :--- | :--- | :--- | :--- |
| `'0'` | stop | open palm | `palm`, `stop` (merged) |
| `'1'` | forward | peace / V | `peace` |
| `'2'` | left | OK sign | `ok` |
| `'3'` | right | rock / horns | `rock` |
| `'4'` | back | thumbs down | `dislike` |
| `'0'` | reject | any other shape | `other`: fist, like, one, call, three, three2, four, mute, no_gesture |

`other` exists so everyday hand shapes terminate in the safe byte instead of being forced into
a command. `palm` and `stop` are merged because the FSM treats both as the same command. `rock`
is the only right-hand shape with two clear upright fingers, so it is paired with `peace`; the
confusion is defended by the 5-frame entry rule, not by the vocabulary.

## 5. Dataset

HaGRID v1 (Kapitanov et al., WACV 2024, CC BY-SA 4.0), read from the 384p sample archive
`cj-mills/hagrid-sample-120k-384p`: 3.49 GB, 127,331 images, per-class annotation JSON with
`bboxes`, `labels`, `leading_hand`, `user_id`. Only crops are kept after processing.

Selection rules (`common/hagrid.py`; the notebook passes `min_norm_side=80/512` and
`per_user_cap=2`):

* One box per image. A command-labelled box is preferred; a `no_gesture` box is used only when
  the image has no command box.
* Size filter: longest side of the normalised box at least `80/512` (about 0.156 of the image
  side). Smaller boxes crop to a heavy upscale of noise.
* At most 2 images per (class, user), so single users cannot dominate a class.
* Split by `user_id`, disjoint users asserted, so nobody appears in two splits.
* A candidate survives only if the landmark box reaches IoU 0.25 against the annotated box.
  Misses are dropped rather than box-cropped, because at run time a missed hand never reaches
  the CNN.

| split | crops | users |
| :--- | ---: | ---: |
| train | 7,120 | 4,615 |
| validation | 1,321 | 908 |
| test (locked) | 1,342 | 894 |
| total | 9,783 | 6,417 |

Right hands 5,146, left hands 4,637. All six classes appear in each split. The test split was
never scored; the validation split chose the checkpoint.

## 6. Training

Two-phase transfer learning in `notebooks/hagrid_gesture_training.ipynb`, batch 64, FP16 AMP:

1. 3 epochs: `features` frozen, `mobilenet_v3_large` head `Dropout(0.3)` + `Linear(1280, 6)`,
   `AdamW(lr=1e-3, wd=1e-2)`.
2. 15 epochs: `features[7:]` at `lr=1e-4`, head at `lr=5e-4`,
   `CosineAnnealingLR(T_max=15, eta_min=1e-6)`, early stop patience 5 on validation 5-class
   macro-F1. Loss `CrossEntropyLoss(label_smoothing=0.05)`.

Backbone starts from `IMAGENET1K_V2` weights. Model: 4.21 M parameters.

Augmentations on the 320x320 crop, with no resize afterwards so train and inference interpolate
identically:

* hflip p=0.5, no label swap (none of the six classes is left/right asymmetric)
* affine: rotation +-20 degrees, scale 0.85 to 1.20, translate +-6%, p=0.8
* colour jitter: brightness 0.35, contrast 0.35, saturation 0.3, hue 0.03, p=0.8
* Gaussian blur kernel 3, sigma 0.1 to 1.0, p=0.10
* sharpness factor 1.5, p=0.35
* random erasing 2 to 8% of the crop, p=0.20

Blur is kept light and sharpness added because HaGRID 384p crops are softer than the webcam at
desk distance; heavy blur widens the domain gap instead of closing it.

**Fusion gate.** A 42-dimensional landmark MLP (wrist-centred, palm-scaled, same basis as the
crop) was trained as an optional second opinion and gated in advance: it had to reach
macro-F1 >= max(0.85, CNN - 0.08); a blend had to beat the CNN by >= 0.010; a McNemar test
needed b - c >= 4; and `other` false-drive had to rise by <= 0.005. A single global alpha only,
never per class. The gate failed, so `fusion_alpha` stays 0.0 and only the CNN is exported.

**Export.** Best-validation checkpoint to ONNX opset 17, 16.8 MB (16,776,035 bytes), input
`[batch, 3, 320, 320]`, parity against PyTorch asserted below 1e-3 maximum absolute difference
before the file is written.

## 7. Runtime control

FSM (`common/fsm.py`), one `update(pred_cmd, conf, now)` per frame:

| rule | value |
| :--- | :--- |
| enter a drive command | same command 5 frames in a row at p >= 0.80 |
| stay in it | p >= 0.65 per frame (hysteresis) |
| stop | command `'0'` 2 frames at p >= 0.70 |
| no hand | 3 frames without a hand |
| reversal (`1<->4`, `2<->3`) | coast for 150 ms before the new direction engages |
| low confidence, other class | treated as a vote for safe, never "keep previous" |

Asymmetry is deliberate: slow to start moving, fast to stop.

Serial contract (`common/serial_link.py`, `firmware/esp32_diff_drive_watchdog.ino`):

* One idempotent byte per state; repeating the same byte refreshes the watchdog without
  restarting a ramp or a turn.
* The host sends a heartbeat every 0.10 s, even when the command does not change, so a crash
  or an unplugged cable stops the robot through the firmware watchdog rather than leaving the
  last command latched.
* Firmware drains all queued bytes each loop and acts on the latest valid byte, ignores
  non-command bytes without refreshing the watchdog, coasts on a 150 ms dead-time in reverse
  pairs, and coasts when 450 ms pass without a valid byte. The watchdog is evaluated outside
  the serial-read branch; inside it the check would be unreachable exactly when the host dies.
* Drive PWM 180, turn PWM 150. Byte `'0'` coasts.

## 8. Measured results

Validation on the HaGRID split the checkpoint was chosen on (1,321 crops from 908 users):

| metric | value |
| :--- | ---: |
| macro-F1, 5 command classes | 0.9971 |
| worst-class recall | 0.9872 |
| `other` false-drive per frame | 1.02% (295 `other` samples) |

Because the same split picked the checkpoint, this is an optimistic estimate.

Webcam audit: 202 frames, never seen in training, recorded with a motion gate (the hand had to
move between frames, so the set includes real motion blur):

| metric | value |
| :--- | ---: |
| macro-F1, 5 command classes | 0.9269 |
| frame accuracy | 180/202 (0.8911) |
| recall: stop / forward / left / right / back | 0.833 / 0.950 / 1.000 / 0.775 / 0.900 |
| macro-F1 by hand: left / right | 0.9157 / 0.9347 |
| hflip disagreement | 3.96% (8/202) |

Errors (22 frames): 16 land in `other`, which sends byte `'0'`, so the robot stops. Six are
`right` read as `forward`, the only errors that would drive the robot in a wrong direction. No
`stop`, `forward`, `left` or `back` frame was read as another class. The wrong frames carry
lower confidence: median top softmax 0.639 against 0.938 on correct frames, and only 6 of the 22
reach p >= 0.80. Four inspected wrong frames were all blurred (a rock silhouette in motion reads
as peace), which is why the FSM entry rule and not the classifier is the defence.

Frame time on the laptop CPU, 640x480 in, 320x320 CNN:

| stage | p50 | p95 |
| :--- | ---: | ---: |
| HandLandmarker, 640x480 | 13.3 ms | 14.1 ms |
| CNN 320, 4 threads | 4.8 ms | 7.0 ms |
| CNN 320, 1 thread | 14.0 ms | 15.3 ms |

The sum of the two p95 values is 21.1 ms, inside the 33.3 ms budget of 30 fps. The live loop
runs at about 30 FPS, limited by the camera's 31 fps rather than by inference.

## 9. Verification

| check | result |
| :--- | :--- |
| `tests/test_hagrid.py`: box selection, size filter, label map, per-user cap, disjoint user split, balanced slice, IoU | 8/8 pass |
| `tests/test_fsm.py`: enter, hold, stop, no-hand, reversal dead-time, confidence floors | 6/6 pass |
| `tests/eval_fixtures.py`: 19 saved webcam crops through the exported ONNX | 19/19 correct |
| ONNX parity against PyTorch | max abs diff below 1e-3 |
| `scripts/smoke_e2e.py`: camera, landmarker, crop, ONNX, FSM, byte output on one tagged line per stage | passes, about 30 FPS |

## 10. Limits and next steps

* The serial link and the firmware were not exercised on the physical robot: protocol,
  thresholds and watchdog are implemented and unit-tested, but wheels have not been driven by
  gestures yet. Next: flash `firmware/esp32_diff_drive_watchdog.ino`, run `run_robot.py` on
  COM11.
* The locked HaGRID test split (1,342 crops, 894 users) was not scored. Next: score it once,
  after the model is final.
* `other` was not audited on the webcam; the 1.02% false-drive figure belongs to HaGRID
  validation only. Next: record a distractor clip that includes other gestures.
* FSM filtering of motion-blur errors is a design argument from per-frame confidences, not a
  measured video result. Next: measure frame-level and post-FSM macro-F1 on a continuous clip.
* If live recall on `right` stays weak, fine-tune with HaGRID replay plus a share of webcam
  frames, evaluating only on held-out audit clips.
