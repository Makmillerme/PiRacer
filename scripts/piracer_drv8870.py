#!/usr/bin/env python3
"""PiRacer motor/servo driver matching Waveshare schematic (DRV8870).

Schematic:
- PCA2 @ 0x40 LED0 → steering servo
- PCA1 @ 0x60: LED3=S3, LED4=S4 → both DRV8870 (mirrored L/R)
- DRV1: IN1=S4, IN2=S3 ; DRV2: IN1=S3, IN2=S4

PCA9685 hardware PWM max ≈ 1526 Hz — higher values are clamped.
"""
from __future__ import annotations

import time

from adafruit_pca9685 import PCA9685
from board import SCL, SDA
import busio

PWM_MAX = 0xFFFF
# Absolute max for PCA9685 (~24–1526 Hz). Higher = quieter / smoother for DRV8870.
MOTOR_PWM_HZ = 1500
# Full stop before reversing direction (FWD↔REV). Prevents one-wheel spin / throw.
REVERSE_BRAKE_S = 0.42
# Soft ramp into new direction after brake (avoids slam).
SOFT_START_S = 0.28
SOFT_START_MIN = 0.28  # fraction of |cmd| at ramp start


class PiRacerDRV8870:
    STEER_ADDR = 0x40
    MOTOR_ADDR = 0x60
    # Waveshare docs/Donkey configs disagree on 0 vs 1 — drive both headers.
    STEER_CHANNELS = (0, 1)
    CH_S3 = 3
    CH_S4 = 4

    def __init__(
        self,
        *,
        init_steering: bool = True,
        motors_only: bool = False,
        i2c=None,
    ) -> None:
        self.i2c = i2c if i2c is not None else busio.I2C(SCL, SDA)
        self.motors_only = bool(motors_only)
        self.steer = None
        if not self.motors_only:
            self.steer = PCA9685(self.i2c, address=self.STEER_ADDR)
            self.steer.frequency = 50

        self.motor = PCA9685(self.i2c, address=self.MOTOR_ADDR)
        self.motor.frequency = MOTOR_PWM_HZ
        # clear any leftover channel states from older TB6612 tests
        for ch in range(16):
            self.motor.channels[ch].duty_cycle = 0

        self._drive_sign = 0  # last applied non-zero direction (+1 / -1)
        self._brake_until = 0.0
        self._soft_until = 0.0
        self._soft_sign = 0
        self._last_motor_cmd = None  # float duty, or "brake" / "coast"
        if self.steer is not None:
            # Re-assert servo PCA settings after motor chip init on shared I2C.
            self.steer.frequency = 50
            if init_steering:
                self.set_steering_percent(0.0)
        self.set_throttle_percent(0.0)
        time.sleep(0.05)

    # Software endstops (fraction of command before pulse map).
    # +value = left (A), -value = right (D). Left was overshooting mechanically.
    STEER_LEFT_MAX = 0.72
    STEER_RIGHT_MAX = 0.90
    # Neutral trim: +left / -right. Negative = servo right to straighten
    # wheels that sit mechanically a bit left at "center".
    STEER_TRIM = -0.08
    # Pulse half-span (s). 0.0005 → full 1.0–2.0 ms; smaller = gentler rack travel.
    STEER_PULSE_SPAN = 0.00042

    @classmethod
    def clip_steer(cls, value: float) -> float:
        v = float(value)
        if v > 0:
            return min(v, cls.STEER_LEFT_MAX)
        if v < 0:
            return max(v, -cls.STEER_RIGHT_MAX)
        return 0.0

    @classmethod
    def _servo_pulse_s(cls, value: float) -> float:
        # Center 1.5 ms; sign flips left/right vs wheel.
        return 0.0015 + (-value) * cls.STEER_PULSE_SPAN

    def set_steering_percent(self, value: float) -> None:
        """Steering is independent of motor brake/coast — always safe to call."""
        if self.steer is None:
            return
        # Apply trim then re-clip so endstop % stay unchanged
        value = self.clip_steer(float(value) + self.STEER_TRIM)
        pulse = self._servo_pulse_s(value)
        # 50 Hz → 20 ms period
        duty = int(PWM_MAX * (pulse / 0.02))
        # Keep within ~1.08–1.92 ms soft window (not hard 1.0–2.0 endpoints)
        duty = max(int(PWM_MAX * 0.054), min(int(PWM_MAX * 0.096), duty))
        try:
            for ch in self.STEER_CHANNELS:
                self.steer.channels[ch].duty_cycle = duty
        except Exception:
            # Recover after I2C glitches from heavy motor traffic
            try:
                self.steer.frequency = 50
                for ch in self.STEER_CHANNELS:
                    self.steer.channels[ch].duty_cycle = duty
            except Exception:
                pass

    def _apply_motor_pwm(self, signed: float) -> None:
        mag = abs(float(signed))
        if mag < 0.02:
            self._pwm_brake()
            return
        raw = int(PWM_MAX * min(1.0, mag))
        if signed > 0:
            self.motor.channels[self.CH_S4].duty_cycle = 0
            self.motor.channels[self.CH_S3].duty_cycle = raw
        else:
            self.motor.channels[self.CH_S3].duty_cycle = 0
            self.motor.channels[self.CH_S4].duty_cycle = raw

    def _pwm_brake(self) -> None:
        self.motor.channels[self.CH_S3].duty_cycle = PWM_MAX
        self.motor.channels[self.CH_S4].duty_cycle = PWM_MAX
        self._last_motor_cmd = "brake"

    def _motor_cmd_unchanged(self, cmd) -> bool:
        last = self._last_motor_cmd
        if last is None or type(last) is not type(cmd):
            return False
        if isinstance(cmd, float) and isinstance(last, float):
            return abs(last - cmd) < 0.02
        return last == cmd

    def set_throttle_percent(self, value: float, *, raw: bool = False) -> None:
        """value -1..+1. Release = hold brake; FWD↔REV = full stop then soft start.

        raw=True: direct PWM for motor-as-speaker dither (no reverse interlock).
        Skips redundant I2C PWM writes (50Hz spam caused motor tick-tick).
        """
        value = max(-1.0, min(1.0, float(value)))
        if raw:
            # Speaker / test tones — must flip FWD↔REV at audio rates.
            self._brake_until = 0.0
            self._soft_until = 0.0
            self._soft_sign = 0
            self._drive_sign = 0
            if abs(value) < 0.02:
                self.coast()
            else:
                self._apply_motor_pwm(value)
                self._last_motor_cmd = float(value)
            return

        now = time.monotonic()
        sign = 0 if abs(value) < 0.02 else (1 if value > 0 else -1)

        # Mandatory brake window (direction change) — ignore drive until done
        if now < self._brake_until:
            if not self._motor_cmd_unchanged("brake"):
                self._pwm_brake()
            self._drive_sign = 0
            return

        # Opposite direction → lock wheels, then soft-enter new direction
        if sign != 0 and self._drive_sign != 0 and sign != self._drive_sign:
            self._pwm_brake()
            self._brake_until = now + REVERSE_BRAKE_S
            # Soft ramp starts only AFTER brake window ends
            self._soft_until = self._brake_until + SOFT_START_S
            self._soft_sign = sign
            self._drive_sign = 0
            return

        # Idle / release W|S — short-brake once (do not re-write every control tick)
        if sign == 0:
            if not self._motor_cmd_unchanged("brake"):
                self._pwm_brake()
            self._drive_sign = 0
            self._soft_until = 0.0
            self._soft_sign = 0
            return

        mag = abs(value)
        # Soft ramp after reverse brake
        if self._soft_until > now and self._soft_sign == sign:
            t0 = self._soft_until - SOFT_START_S
            u = (now - t0) / max(SOFT_START_S, 1e-3)
            u = max(0.0, min(1.0, u))
            mag *= SOFT_START_MIN + (1.0 - SOFT_START_MIN) * u
        elif self._soft_until > 0 and now >= self._soft_until:
            self._soft_until = 0.0
            self._soft_sign = 0

        applied = float(sign * mag)
        if self._motor_cmd_unchanged(applied):
            self._drive_sign = sign
            return
        self._apply_motor_pwm(applied)
        self._last_motor_cmd = applied
        self._drive_sign = sign

    def coast(self) -> None:
        """Both INx low → coast (freewheel)."""
        self.motor.channels[self.CH_S3].duty_cycle = 0
        self.motor.channels[self.CH_S4].duty_cycle = 0
        self._last_motor_cmd = "coast"

    def hard_brake(self) -> None:
        """Both INx high on DRV8870 → short-brake / lock wheels."""
        if not self._motor_cmd_unchanged("brake"):
            self._pwm_brake()
        self._drive_sign = 0
        self._soft_until = 0.0
        self._soft_sign = 0

    def stop(self) -> None:
        self.hard_brake()
        self._brake_until = time.monotonic() + 0.05
        time.sleep(0.05)
        self.coast()
        self.set_steering_percent(0.0)
