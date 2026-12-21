"""Behaviour checks for common/fsm.py (stdlib only).

    python tests/test_fsm.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common.fsm import GestureFSM

DT = 1 / 30


def run(fsm, pred, conf, n, t):
    out = fsm.active_cmd
    for _ in range(n):
        t += DT
        out = fsm.update(pred, conf, t)
    return out, t


def test_enter_needs_five_frames():
    f = GestureFSM()
    t = 0.0
    cmd, t = run(f, "1", 0.90, 4, t)
    assert cmd == "0", cmd
    cmd, t = run(f, "1", 0.90, 1, t)
    assert cmd == "1", cmd


def test_exact_enter_threshold():
    f, t = GestureFSM(), 0.0
    cmd, t = run(f, "2", 0.79, 10, t)
    assert cmd == "0", cmd
    cmd, t = run(f, "2", 0.80, 5, t)
    assert cmd == "2", cmd


def test_hold_keeps_command_between_thresholds():
    f, t = GestureFSM(), 0.0
    cmd, t = run(f, "1", 0.90, 5, t)
    assert cmd == "1"
    cmd, t = run(f, "1", 0.66, 20, t)
    assert cmd == "1", cmd


def test_low_confidence_times_out_fast_safe():
    f, t = GestureFSM(), 0.0
    cmd, t = run(f, "3", 0.90, 5, t)
    assert cmd == "3"
    cmd, t = run(f, "3", 0.50, 2, t)
    assert cmd == "3", cmd
    cmd, t = run(f, "3", 0.50, 1, t)
    assert cmd == "0", cmd


def test_stop_takes_two_frames_and_no_hand_three():
    f, t = GestureFSM(), 0.0
    cmd, t = run(f, "4", 0.90, 5, t)
    assert cmd == "4"
    cmd, t = run(f, "0", 0.70, 1, t)
    assert cmd == "4", cmd
    cmd, t = run(f, "0", 0.70, 1, t)
    assert cmd == "0", cmd

    f, t = GestureFSM(), 0.0
    cmd, t = run(f, "4", 0.90, 5, t)
    cmd, t = run(f, None, 0.0, 2, t)
    assert cmd == "4", cmd
    cmd, t = run(f, None, 0.0, 1, t)
    assert cmd == "0", cmd


def test_reverse_waits_for_deadtime():
    f, t = GestureFSM(), 0.0
    cmd, t = run(f, "1", 0.90, 5, t)
    assert cmd == "1"
    cmd, t = run(f, "4", 0.90, 5, t)
    assert cmd == "0", cmd          # coasts while the reversal is pending
    cmd = f.update("4", 0.90, t + 0.10)
    assert cmd == "0", cmd          # inside the 150 ms window
    cmd = f.update("4", 0.90, t + 0.16)
    assert cmd == "4", cmd          # after the window, still sees the gesture


TESTS = [v for k, v in sorted(globals().items()) if k.startswith("test_")]

if __name__ == "__main__":
    bad = 0
    for fn in TESTS:
        try:
            fn()
            print("PASS", fn.__name__)
        except AssertionError as e:
            bad += 1
            print("FAIL", fn.__name__, e)
    print(f"{len(TESTS) - bad}/{len(TESTS)} passed")
    raise SystemExit(1 if bad else 0)
