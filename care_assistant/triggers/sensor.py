"""Raspberry Pi hardware sensor trigger adapter (PIR / ultrasonic) with injectable backend.

All GPIO imports (`gpiozero`) are deferred to runtime so Arch Linux dev machines
and tests run with zero Raspberry Pi packages installed.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Protocol

from care_assistant.core.events import SessionEvent, SessionEventType
from care_assistant.triggers.base import EventEmitter

logger = logging.getLogger(__name__)

CallbackFn = Callable[[], None]


class SensorDependencyError(RuntimeError):
    """Raised when optional Raspberry Pi GPIO dependencies (`gpiozero`) are missing."""


class SensorBackend(Protocol):
    """Minimal hardware abstraction so PIR/ultrasonic logic is unit-testable without GPIO."""

    def start(self, on_motion: CallbackFn, on_clear: CallbackFn) -> None:
        """Start monitoring sensor state and invoke callbacks on rising/falling transitions."""
        ...

    def stop(self) -> None:
        """Release GPIO pins and background threads."""
        ...


class GpioZeroSensorBackend:
    """Lazy `gpiozero` backend supporting PIR motion sensors and HC-SR04 ultrasonic sensors."""

    def __init__(
        self,
        *,
        sensor_type: str,
        gpio_pin: int,
        echo_pin: int | None = None,
        distance_threshold_m: float = 1.2,
    ) -> None:
        self.sensor_type = sensor_type.strip().lower()
        self.gpio_pin = gpio_pin
        self.echo_pin = echo_pin
        self.distance_threshold_m = distance_threshold_m
        self._device: object | None = None

    def start(self, on_motion: CallbackFn, on_clear: CallbackFn) -> None:
        try:
            import gpiozero
        except ImportError as exc:
            raise SensorDependencyError(
                "Missing optional Raspberry Pi GPIO dependency 'gpiozero'. "
                "Install it on Raspberry Pi OS with `uv sync --extra rpi`."
            ) from exc

        if self.sensor_type == "pir":
            device = gpiozero.MotionSensor(self.gpio_pin)
            device.when_motion = on_motion
            device.when_no_motion = on_clear
        elif self.sensor_type == "ultrasonic":
            if self.echo_pin is None:
                raise ValueError(
                    "SENSOR_ECHO_PIN must be set when SENSOR_TYPE='ultrasonic'."
                )
            device = gpiozero.DistanceSensor(
                echo=self.echo_pin,
                trigger=self.gpio_pin,
                threshold_distance=self.distance_threshold_m,
            )
            device.when_in_range = on_motion
            device.when_out_of_range = on_clear
        else:
            raise ValueError(
                f"Unsupported SENSOR_TYPE: {self.sensor_type!r} (expected 'pir' or 'ultrasonic')."
            )
        self._device = device
        logger.info(
            "Started %s sensor on GPIO pin %d (echo=%s, threshold=%.2fm)",
            self.sensor_type,
            self.gpio_pin,
            self.echo_pin,
            self.distance_threshold_m,
        )

    def stop(self) -> None:
        device = self._device
        self._device = None
        if device is not None and hasattr(device, "close"):
            try:
                device.close()
            except Exception:
                logger.exception("Error while closing %s sensor", self.sensor_type)


class SensorTriggerAdapter:
    """Emits `START_SESSION` on presence detection with cooldown debouncing.

    Optionally emits `END_SESSION` after `end_after_absence_s` seconds of continuous
    absence when configured (> 0). Conforms to `TriggerAdapter`.
    """

    def __init__(
        self,
        *,
        sensor_type: str = "pir",
        gpio_pin: int = 17,
        echo_pin: int | None = 24,
        distance_threshold_m: float = 1.2,
        cooldown_s: float = 15.0,
        end_after_absence_s: float = 0.0,
        backend: SensorBackend | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        normalized_type = sensor_type.strip().lower()
        if normalized_type not in {"pir", "ultrasonic"}:
            raise ValueError(
                f"Unsupported SENSOR_TYPE: {sensor_type!r} (expected 'pir' or 'ultrasonic')."
            )
        self.sensor_type = normalized_type
        self.gpio_pin = gpio_pin
        self.echo_pin = echo_pin
        self.distance_threshold_m = distance_threshold_m
        self.cooldown_s = max(0.0, cooldown_s)
        self.end_after_absence_s = max(0.0, end_after_absence_s)
        self._backend: SensorBackend = backend or GpioZeroSensorBackend(
            sensor_type=normalized_type,
            gpio_pin=gpio_pin,
            echo_pin=echo_pin,
            distance_threshold_m=distance_threshold_m,
        )
        self._clock = clock

        self._loop: asyncio.AbstractEventLoop | None = None
        self._emit: EventEmitter | None = None
        self._running = False
        self._paused = False
        self._last_trigger_at: float | None = None
        self._absence_task: asyncio.Task[None] | None = None
        self._pending_tasks: set[asyncio.Task[None]] = set()

    @property
    def source_name(self) -> str:
        return f"sensor_{self.sensor_type}"

    async def start(self, emit: EventEmitter) -> None:
        if self._running:
            return
        self._loop = asyncio.get_running_loop()
        self._emit = emit
        self._running = True
        self._paused = False

        try:
            self._backend.start(self._on_motion_threadsafe, self._on_clear_threadsafe)
        except Exception:
            self._running = False
            self._loop = None
            self._emit = None
            raise

    async def pause(self) -> None:
        """Suppress new presence start triggers while a voice session is active."""
        self._paused = True

    async def resume(self) -> None:
        """Re-enable presence start triggers after a voice session ends."""
        self._paused = False

    async def stop(self) -> None:
        self._running = False
        self._paused = False
        self._cancel_absence_timer()

        for task in list(self._pending_tasks):
            if not task.done():
                task.cancel()
        if self._pending_tasks:
            await asyncio.gather(*self._pending_tasks, return_exceptions=True)
        self._pending_tasks.clear()

        self._backend.stop()
        self._loop = None
        self._emit = None

    def _on_motion_threadsafe(self) -> None:
        loop = self._loop
        if not self._running or loop is None:
            return
        loop.call_soon_threadsafe(self._handle_motion)

    def _on_clear_threadsafe(self) -> None:
        loop = self._loop
        if not self._running or loop is None:
            return
        loop.call_soon_threadsafe(self._handle_clear)

    def _handle_motion(self) -> None:
        if not self._running or self._emit is None:
            return
        self._cancel_absence_timer()

        if self._paused:
            return

        now = self._clock()
        if self._last_trigger_at is not None and (now - self._last_trigger_at) < self.cooldown_s:
            logger.debug(
                "Ignoring %s trigger within cooldown (%.2fs remaining)",
                self.source_name,
                self.cooldown_s - (now - self._last_trigger_at),
            )
            return

        self._last_trigger_at = now
        event = SessionEvent(
            event_type=SessionEventType.START_SESSION,
            source=self.source_name,
            metadata={"sensor_type": self.sensor_type, "gpio_pin": self.gpio_pin},
        )
        self._schedule_emit(event)

    def _handle_clear(self) -> None:
        if not self._running or self.end_after_absence_s <= 0:
            return
        self._cancel_absence_timer()
        self._absence_task = asyncio.create_task(self._emit_end_after_absence())

    async def _emit_end_after_absence(self) -> None:
        try:
            await asyncio.sleep(self.end_after_absence_s)
            if self._running and self._emit is not None:
                await self._emit(
                    SessionEvent(
                        event_type=SessionEventType.END_SESSION,
                        source=f"{self.source_name}_absence",
                        metadata={"sensor_type": self.sensor_type},
                    )
                )
        except asyncio.CancelledError:
            raise

    def _cancel_absence_timer(self) -> None:
        task = self._absence_task
        self._absence_task = None
        if task is not None and not task.done():
            task.cancel()

    def _schedule_emit(self, event: SessionEvent) -> None:
        emit = self._emit
        if emit is None:
            return
        task = asyncio.create_task(emit(event))
        self._pending_tasks.add(task)
        task.add_done_callback(self._pending_tasks.discard)
