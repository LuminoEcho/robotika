"""Idempotent serial link with a heartbeat, shared by the smoke test and the runtime.

Why a heartbeat: the ESP32 sketch stops the motors if it has not heard a valid byte in
450 ms. Sending only on state change would leave the robot to coast-stall on every crash,
freeze or unplug - and a host that has crashed cannot send its own stop byte.
"""
from __future__ import annotations

import sys
import time

import serial


class SerialLink:
    def __init__(self, port: str | None, baud: int = 115200, dry_run: bool = False,
                 heartbeat_s: float = 0.10):
        self.dry_run = dry_run
        self.heartbeat_s = heartbeat_s
        self.ser: serial.Serial | None = None
        self._last_cmd: str | None = None
        self._last_tx = 0.0

        if dry_run:
            return
        if not port:
            raise ValueError("a serial port is required unless --dry-run is set")
        self.ser = serial.Serial(port=port, baudrate=baud, timeout=0.1, write_timeout=0.05)
        time.sleep(2.0)                      # ESP32 auto-reset window (DTR/RTS assert)
        self.ser.reset_input_buffer()
        self.ser.reset_output_buffer()
        self.write("0", 0.0, force=True)

    def write(self, cmd: str, now: float, force: bool = False) -> bool:
        """Send `cmd` if it changed, or if the heartbeat is due. Returns True if bytes went out."""
        changed = cmd != self._last_cmd
        due = (now - self._last_tx) >= self.heartbeat_s
        if not (force or changed or due):
            return False
        payload = cmd.encode("ascii")
        if self.dry_run:
            label = "DRY-RUN" if changed else "DRY-RUN hb"
            print(f"[SER] {label} wrote={payload!r} tx_ok=True")
        else:
            assert self.ser is not None
            self.ser.write(payload)
            print(f"[SER] port={self.ser.port} wrote={payload!r} tx_ok=True")
        self._last_cmd, self._last_tx = cmd, now
        return True

    def close(self) -> None:
        if self.ser is None:
            return
        try:
            for _ in range(2):
                self.ser.write(b"0")
                time.sleep(0.02)
        except Exception as exc:  # noqa: BLE001 - shutdown must never raise
            print(f"[SER] stop-on-close failed: {exc}", file=sys.stderr)
        finally:
            try:
                self.ser.close()
            except Exception:  # noqa: BLE001
                pass
