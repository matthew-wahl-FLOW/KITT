"""Sensor inputs: block occupancy and track power, read from pins and turned into readings.

Each block detector output (the BD20 or any other current-sensing detector) and the track-power
sense go through an optocoupler to a Pi GPIO pin. The pin level is converted to a condition using
the sensor's `active` level. A sensor that is not wired, or that fails to read, gives an unknown
reading. It is never reported as clear.

Pi pins need gpiozero, which is imported only when a real pin is opened, so the rest of the package
(and its tests) runs on any machine.
"""

from __future__ import annotations

import logging
from typing import Callable, Dict, List, Mapping, Optional, Protocol, Tuple

from .layout import Layout, LayoutError, Sensor
from .logic import Occupancy, PowerReading, Readings
from .mega import MegaOccupancy, SensorUnavailable

LOG = logging.getLogger("kitt.block_signals")


class PinReader(Protocol):
    def read(self) -> bool: ...  # the raw level: True is high

    def close(self) -> None: ...


# (BCM pin number, pull_up) -> reader
ReaderFactory = Callable[[int, bool], PinReader]


def pull_up_for(active: str) -> bool:
    """An optocoupler that pulls its output low when the condition holds needs a pull-up resistor."""
    return active == "low"


def is_active(level: bool, active: str) -> bool:
    """True when the raw pin level means the sensor's condition holds."""
    return (not level) if active == "low" else level


class GpioPin:
    """One Pi GPIO input, read through gpiozero. Pi only."""

    def __init__(self, pin: int, pull_up: bool) -> None:
        try:
            from gpiozero import DigitalInputDevice
        except ImportError as exc:
            raise RuntimeError("gpiozero is needed to read Pi GPIO pins (install python3-gpiozero)") from exc
        self._device = DigitalInputDevice(pin, pull_up=pull_up)

    def read(self) -> bool:
        return bool(self._device.value)

    def close(self) -> None:
        self._device.close()


class FixedPin:
    """A pin whose level you set. For simulation and tests."""

    def __init__(self, level: bool) -> None:
        self.level = level

    def read(self) -> bool:
        return self.level

    def close(self) -> None:
        pass


def mega_ports(layout: Layout) -> List[str]:
    """Every Mega serial port that the layout reads block occupancy from, each listed once."""
    ports: List[str] = []
    for block in layout.blocks.values():
        port = block.occupancy.port
        if block.occupancy.kind == "mega" and port is not None and port not in ports:
            ports.append(port)
    return ports


class SensorBank:
    """Opens every wired sensor in the layout and reads them all into one Readings value.

    megas maps each Mega serial port in the layout to the MegaOccupancy that its reader thread feeds.
    """

    def __init__(
        self,
        layout: Layout,
        reader_for: ReaderFactory,
        megas: Optional[Mapping[str, MegaOccupancy]] = None,
    ) -> None:
        self._layout = layout
        self._megas: Mapping[str, MegaOccupancy] = dict(megas or {})
        self._blocks: Dict[str, Tuple[PinReader, str]] = {}
        for block in layout.blocks.values():
            wired = self._open(block.occupancy, reader_for)
            if wired is not None:
                self._blocks[block.id] = wired
        self._track = self._open(layout.power.track, reader_for)
        self._short = self._open(layout.power.short, reader_for)

    def _open(self, sensor: Sensor, reader_for: ReaderFactory) -> Optional[Tuple[PinReader, str]]:
        if sensor.kind == "mega":
            source = self._megas.get(sensor.port or "")
            if source is None:
                raise LayoutError(f"no Mega feed for {sensor.port}: the reader for that port was not given")
            return source.channel(sensor.name or ""), "high"
        if sensor.kind != "gpio":
            return None
        return reader_for(sensor.pin, pull_up_for(sensor.active)), sensor.active

    @staticmethod
    def _condition(wired: Optional[Tuple[PinReader, str]], label: str) -> Optional[bool]:
        """True or False for the sensor's condition, or None when it is not wired or cannot be read."""
        if wired is None:
            return None
        reader, active = wired
        try:
            return is_active(reader.read(), active)
        except SensorUnavailable:
            return None  # the Mega source has already logged that its report went stale
        except Exception:
            LOG.exception("could not read %s; treating it as unknown", label)
            return None

    def read(self, turnouts: Mapping[str, Optional[str]]) -> Readings:
        occupancy: Dict[str, Occupancy] = {}
        for block_id in self._layout.blocks:
            condition = self._condition(self._blocks.get(block_id), f"block {block_id}")
            if condition is None:
                occupancy[block_id] = Occupancy.UNKNOWN
            else:
                occupancy[block_id] = Occupancy.OCCUPIED if condition else Occupancy.CLEAR
        power = PowerReading(
            track=self._condition(self._track, "track power"),
            short=self._condition(self._short, "short detection"),
        )
        return Readings(occupancy=occupancy, power=power, turnouts=dict(turnouts))

    def close(self) -> None:
        for reader, _ in list(self._blocks.values()) + [w for w in (self._track, self._short) if w]:
            try:
                reader.close()
            except Exception:
                LOG.exception("error closing a sensor pin")
