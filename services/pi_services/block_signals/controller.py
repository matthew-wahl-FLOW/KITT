"""Controller: read the sensors, compute the aspects, drive the lamps.

Failure rules:
  * If reading the sensors raises, every lamp shows steady red for that cycle.
  * A lamp is written when the light it shows changes, and again every `refresh_every` cycles, so a driver
    that was reset or lost power comes back to the right state.
  * A flashing lamp (power state unknown) is lit on every other cycle, so it blinks at the cycle rate.
  * A write that fails is logged, and the lamp is retried on the next cycle.
  * Stopping the controller (see all_red) leaves every lamp steady red.
"""

from __future__ import annotations

import logging
import threading
from typing import Callable, Dict, Mapping, Tuple

from .layout import Layout, LampRef, LayoutError
from .logic import Aspect, Readings, compute_aspects, lamp_drive
from .outputs import ChannelOutput

LOG = logging.getLogger("kitt.block_signals")


def drive_lamp(outputs: Mapping[str, ChannelOutput], lamp: LampRef, aspect: Aspect, flash_on: bool = True) -> None:
    red_on, green_on = lamp_drive(aspect, flash_on)
    driver = outputs[lamp.driver]
    driver.set_channel(lamp.red, red_on)
    driver.set_channel(lamp.green, green_on)


def darken_lamp(outputs: Mapping[str, ChannelOutput], lamp: LampRef) -> None:
    driver = outputs[lamp.driver]
    driver.set_channel(lamp.red, False)
    driver.set_channel(lamp.green, False)


class Controller:
    def __init__(
        self,
        layout: Layout,
        outputs: Mapping[str, ChannelOutput],
        read: Callable[[], Readings],
        refresh_every: int = 20,
    ) -> None:
        missing = sorted({lamp.driver for lamp in layout.lamps().values()} - set(outputs))
        if missing:
            raise LayoutError(f"no output for driver(s): {', '.join(missing)}")
        self._layout = layout
        self._outputs = outputs
        self._read = read
        self._lamps = layout.lamps()
        self._shown: Dict[str, Tuple[bool, bool]] = {}  # (red channel on, green channel on) last written
        self._refresh_every = max(0, refresh_every)
        self._cycles = 0
        self.aspects: Dict[str, Aspect] = {}

    def cycle(self) -> Dict[str, Aspect]:
        """Read, compute, and write the lamps that need it. Returns the aspect of every lamp."""
        self._cycles += 1
        try:
            wanted = compute_aspects(self._layout, self._read())
        except Exception:
            LOG.exception("reading the sensors failed; every lamp shows red")
            wanted = {}
        refresh = self._refresh_every > 0 and self._cycles % self._refresh_every == 0
        flash_on = self._cycles % 2 == 1
        for name, lamp in self._lamps.items():
            aspect = wanted.get(name, Aspect.RED)
            drive = lamp_drive(aspect, flash_on)
            if not refresh and self._shown.get(name) == drive:
                continue
            try:
                drive_lamp(self._outputs, lamp, aspect, flash_on)
            except Exception:
                LOG.exception("could not drive lamp %s; will retry", name)
                self._shown.pop(name, None)
                continue
            self._shown[name] = drive
        self.aspects = {name: wanted.get(name, Aspect.RED) for name in self._lamps}
        return dict(self.aspects)

    def all_red(self) -> None:
        """Show steady red on every lamp. Used on shutdown and after a fault."""
        for name, lamp in self._lamps.items():
            try:
                drive_lamp(self._outputs, lamp, Aspect.RED)
                self._shown[name] = lamp_drive(Aspect.RED)
            except Exception:
                LOG.exception("could not set lamp %s to red", name)

    def run(self, interval: float, stop: threading.Event) -> None:
        """Cycle until `stop` is set, pausing `interval` seconds between cycles."""
        while not stop.is_set():
            self.cycle()
            stop.wait(interval)
