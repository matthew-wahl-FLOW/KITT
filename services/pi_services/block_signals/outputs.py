"""LED output: channel drivers for the signal lamps. Standard library only.

A lamp is a bicolour LED on two channels of one driver board: the red channel and the green
channel. Red alone is red, green alone is green, both together is yellow.

The shipped driver is the PCA9685, a 16-channel PWM board with an I2C address set by its solder
jumpers. It is written through Linux /dev/i2c-N with os.write, so no smbus2 package is needed.
Channels are driven fully on or fully off. No PWM dimming is used.

Polarity: whether a channel's "on" register lights the LED depends on how the LED is wired. Set
`invert = true` on a driver in the layout if its lamps are dark when commanded on. Settle this on the
bench with the `selftest` command before anything else.
"""

from __future__ import annotations

import os
import time
from typing import Dict, List, Optional, Protocol, Tuple

from .layout import Layout


class ChannelOutput(Protocol):
    """One driver board. set_channel(c, True) lights channel c; False darkens it."""

    def set_channel(self, channel: int, on: bool) -> None: ...

    def close(self) -> None: ...


class ByteWriter(Protocol):
    """Writes raw bytes to one device address on a bus."""

    def write(self, address: int, data: bytes) -> None: ...

    def close(self) -> None: ...


class LinuxI2C:
    """An I2C bus through /dev/i2c-N. Linux only."""

    _I2C_SLAVE = 0x0703

    def __init__(self, bus: int) -> None:
        self._fd = os.open(f"/dev/i2c-{bus}", os.O_RDWR)
        self._selected: Optional[int] = None

    def write(self, address: int, data: bytes) -> None:
        import fcntl  # Linux only; imported here so the module loads anywhere

        if address != self._selected:
            fcntl.ioctl(self._fd, self._I2C_SLAVE, address)
            self._selected = address
        if os.write(self._fd, data) != len(data):
            self._selected = None
            raise OSError(f"short write to I2C address 0x{address:02x}")

    def close(self) -> None:
        os.close(self._fd)


class Pca9685:
    """One PCA9685 board. Each channel is set with four single-byte register writes.

    Single-byte writes avoid depending on the register auto-increment setting.
    """

    CHANNELS = 16
    _MODE1 = 0x00
    _LED0_ON_L = 0x06  # each channel has four registers: ON_L, ON_H, OFF_L, OFF_H
    _SLEEP = 0x10
    _FULL = 0x10  # bit 4 of ON_H forces full on; bit 4 of OFF_H forces full off

    def __init__(self, writer: ByteWriter, address: int, invert: bool = False) -> None:
        self._writer = writer
        self._address = address
        self._invert = invert
        self._write(self._MODE1, self._SLEEP)
        self._write(self._MODE1, 0x00)  # wake; the default 200 Hz prescale is kept
        time.sleep(0.001)  # the oscillator needs about 500 microseconds after wake

    def _write(self, register: int, value: int) -> None:
        self._writer.write(self._address, bytes((register, value)))

    def set_channel(self, channel: int, on: bool) -> None:
        if not 0 <= channel < self.CHANNELS:
            raise ValueError(f"channel {channel} is outside 0..{self.CHANNELS - 1}")
        if self._invert:
            on = not on  # the chip's "on" register then darkens the LED
        base = self._LED0_ON_L + 4 * channel
        if on:
            self._write(base, 0x00)
            self._write(base + 1, self._FULL)
            self._write(base + 2, 0x00)
            self._write(base + 3, 0x00)
        else:
            self._write(base, 0x00)
            self._write(base + 1, 0x00)
            self._write(base + 2, 0x00)
            self._write(base + 3, self._FULL)

    def close(self) -> None:
        """Darken every channel. The writer belongs to the caller and is not closed here."""
        for channel in range(self.CHANNELS):
            self.set_channel(channel, False)


class RecordingOutput:
    """A channel output that remembers what it was told. Used by simulate and by tests."""

    def __init__(self) -> None:
        self.lit: Dict[int, bool] = {}
        self.writes: List[Tuple[int, bool]] = []

    def set_channel(self, channel: int, on: bool) -> None:
        self.lit[channel] = on
        self.writes.append((channel, on))

    def close(self) -> None:
        pass


def open_outputs(layout: Layout) -> Tuple[Dict[str, ChannelOutput], List[ByteWriter]]:
    """Open each bus used by the layout and build one output per driver.

    Returns (outputs by driver name, writers). The caller closes the writers when finished.
    """
    writers: Dict[int, ByteWriter] = {}
    outputs: Dict[str, ChannelOutput] = {}
    try:
        for driver in layout.drivers.values():
            if driver.kind != "pca9685":
                raise ValueError(f"driver '{driver.name}': unsupported kind {driver.kind!r}")
            if driver.bus not in writers:
                writers[driver.bus] = LinuxI2C(driver.bus)
            outputs[driver.name] = Pca9685(writers[driver.bus], driver.address, driver.invert)
    except Exception:
        for writer in writers.values():
            writer.close()
        raise
    return outputs, list(writers.values())
