"""Debounce + hysteresis state machine between the classifier and the serial byte.

Rules that matter more than the thresholds:
  - Asymmetric: slow to enter a drive command, fast to stop.
  - Fail-safe: no hand, low confidence, or a bad frame resolves to the SAFE command,
    never to "keep the previous one".
  - Reversal dead-time: never jump straight between opposing pairs (1<->4, 2<->3); the
    L298N sees a reverse-current spike that can brown out the ESP32.
"""
from __future__ import annotations

from dataclasses import dataclass, field

OPPOSING = {("1", "4"), ("4", "1"), ("2", "3"), ("3", "2")}


@dataclass
class GestureFSM:
    safe_cmd: str = "0"
    enter_conf: float = 0.80
    hold_conf: float = 0.65
    stop_conf: float = 0.70
    n_enter: int = 5
    n_stop: int = 2
    n_no_hand: int = 3
    reverse_deadtime_s: float = 0.15

    active_cmd: str = field(init=False, default="0")
    _candidate: str | None = field(init=False, default=None)
    _cand_streak: int = field(init=False, default=0)
    _no_hand_streak: int = field(init=False, default=0)
    _deadline: float = field(init=False, default=0.0)
    _pending: str | None = field(init=False, default=None)

    def reset(self) -> None:
        self.active_cmd = self.safe_cmd
        self._candidate = None
        self._cand_streak = 0
        self._no_hand_streak = 0
        self._deadline = 0.0
        self._pending = None

    def update(self, pred_cmd: str | None, conf: float, now: float) -> str:
        """pred_cmd is a command byte ('0'..'4'), or None when no hand was found."""
        # Finish a mandatory reversal dead-time first.
        if self._pending is not None:
            if now < self._deadline:
                self.active_cmd = self.safe_cmd
                return self.active_cmd
            target = self._pending
            self._pending = None
            self.active_cmd = target if (pred_cmd == target and conf >= self.hold_conf) else self.safe_cmd
            return self.active_cmd

        # No hand -> fast fail-safe.
        if pred_cmd is None:
            self._candidate = None
            self._cand_streak = 0
            self._no_hand_streak += 1
            if self._no_hand_streak >= self.n_no_hand:
                self.active_cmd = self.safe_cmd
            return self.active_cmd

        # Already driving and still seeing it above the lower hold threshold.
        if pred_cmd == self.active_cmd and self.active_cmd != self.safe_cmd:
            if conf >= self.hold_conf:
                self._no_hand_streak = 0
                self._candidate = None
                self._cand_streak = 0
                return self.active_cmd
            self._no_hand_streak += 1
            if self._no_hand_streak >= self.n_no_hand:
                self.active_cmd = self.safe_cmd
            return self.active_cmd

        req_conf, req_n = ((self.stop_conf, self.n_stop) if pred_cmd == self.safe_cmd
                           else (self.enter_conf, self.n_enter))

        if conf < req_conf:
            self._candidate = None
            self._cand_streak = 0
            self._no_hand_streak += 1
            if self._no_hand_streak >= self.n_no_hand:
                self.active_cmd = self.safe_cmd
            return self.active_cmd

        self._no_hand_streak = 0
        if pred_cmd == self._candidate:
            self._cand_streak += 1
        else:
            self._candidate = pred_cmd
            self._cand_streak = 1

        if self._cand_streak >= req_n:
            prev = self.active_cmd
            self._candidate = None
            self._cand_streak = 0
            if (prev, pred_cmd) in OPPOSING:
                self.active_cmd = self.safe_cmd
                self._pending = pred_cmd
                self._deadline = now + self.reverse_deadtime_s
            else:
                self.active_cmd = pred_cmd
        return self.active_cmd
