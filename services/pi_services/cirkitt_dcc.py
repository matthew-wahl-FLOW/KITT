"""Cirkitt Designer: DCC packets as a track waveform, and a decoder that reads them back, for the
scope (docs/cirkitt-designer.md 5.2). From the NMRA standards, not from any command station's code:

- S-9.1 (electrical): a "1" bit is two half-bits of 58 us nominal (52-64 us received); a "0" bit two
  half-bits of 100 us nominal (90-10,000 us received, the long end for "stretched" zeros);
- S-9.2 (communications): a preamble of at least 14 "1" bits (a decoder needs 10), then per byte a
  "0" start bit and 8 data bits, most significant first; an error byte, the XOR of all the bytes
  before it; and a "1" end bit;
- S-9.2.1 (extended packets): 128-step speed (0x3F then direction and speed), function group one
  (F0-F4), long addresses (two bytes: 0xC0 | high six bits, then the low byte).

``waveform(packets)`` gives a function of time (+1 / -1, repeating) for the circuit builder;
``decode(durations)`` turns measured half-bit durations back into packets, checking the error byte.
Simulation only: nothing here talks to a command station.

Text only: no GUI toolkit, no device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence, Tuple

ONE_HALF_S = 58e-6
ZERO_HALF_S = 100e-6
ONE_RANGE_S = (52e-6, 64e-6)          # received "1" half-bit (S-9.1)
ZERO_RANGE_S = (90e-6, 10_000e-6)     # received "0" half-bit
PREAMBLE_BITS = 14                    # sent (S-9.2 minimum)
PREAMBLE_NEEDED = 10                  # a decoder needs at least this many "1" bits before the start bit


class PacketError(ValueError):
    """A packet that cannot be built (address or speed out of range)."""


def with_error_byte(data: Sequence[int]) -> List[int]:
    check = 0
    for byte in data:
        check ^= byte
    return list(data) + [check]


def address_bytes(address: int) -> List[int]:
    if 1 <= address <= 127:
        return [address]
    if 128 <= address <= 10239:
        return [0xC0 | (address >> 8), address & 0xFF]
    raise PacketError("a loco address is 1-127 (short) or 128-10239 (long)")


def idle() -> List[int]:
    return with_error_byte([0xFF, 0x00])


def speed128(address: int, step: int, forward: bool = True) -> List[int]:
    """128-step speed: step 0 is stop, 1-126 speed steps (sent as 2-127). Emergency stop is 'estop'."""
    if not 0 <= step <= 126:
        raise PacketError("a 128-step speed is 0 (stop) to 126")
    value = 0 if step == 0 else step + 1
    return with_error_byte(address_bytes(address) + [0x3F, (0x80 if forward else 0) | value])


def functions_f0_f4(address: int, on: Sequence[int] = ()) -> List[int]:
    bits = 0
    for f in on:
        if f == 0:
            bits |= 0x10
        elif 1 <= f <= 4:
            bits |= 1 << (f - 1)
        else:
            raise PacketError("function group one is F0-F4")
    return with_error_byte(address_bytes(address) + [0x80 | bits])


def bits(packet: Sequence[int], preamble: int = PREAMBLE_BITS) -> List[int]:
    out = [1] * preamble
    for byte in packet:
        out.append(0)
        out += [(byte >> (7 - i)) & 1 for i in range(8)]
    out.append(1)
    return out


def half_bits(packets: Sequence[Sequence[int]]) -> List[float]:
    """Half-bit durations, in order, for a stream of packets (each bit: two equal halves)."""
    out: List[float] = []
    for packet in packets:
        for bit in bits(packet):
            half = ONE_HALF_S if bit else ZERO_HALF_S
            out += [half, half]
    return out


def waveform(packets: Sequence[Sequence[int]]) -> Callable[[float], float]:
    """+1 / -1 as a function of time: the first half of each bit positive, the second negative,
    repeating the packets for ever."""
    durations = half_bits(packets) or [ONE_HALF_S, ONE_HALF_S]
    edges = []
    t = 0.0
    for d in durations:
        t += d
        edges.append(t)
    period = edges[-1]

    def wave(time: float) -> float:
        index = bisect.bisect_right(edges, time % period)
        return 1.0 if index % 2 == 0 else -1.0
    return wave


def stream_seconds(packets: Sequence[Sequence[int]]) -> float:
    return sum(half_bits(packets))


def edges_of(values: Sequence[float], t: Sequence[float], level: float = 0.0) -> List[float]:
    """Times where the signal crosses `level` (linear interpolation between samples). The scope passes
    the middle of the swing, so one rail against ground (0 to 24 V, never crossing 0) still slices."""
    out = []
    for i in range(1, len(values)):
        a, b = values[i - 1] - level, values[i] - level
        if (a < 0 <= b) or (a >= 0 > b):
            frac = a / (a - b) if a != b else 0.0
            out.append(t[i - 1] + frac * (t[i] - t[i - 1]))
    return out


@dataclass
class Decoded:
    start_s: float             # when its start bit began (seconds into the trace)
    data: List[int]            # the bytes, error byte included
    ok: bool                   # the error byte checks out

    def text(self) -> str:
        return describe(self.data) + ("" if self.ok else " (ERROR BYTE WRONG)")


def _bit_of(first: float, second: float) -> Optional[int]:
    if ONE_RANGE_S[0] <= first <= ONE_RANGE_S[1] and ONE_RANGE_S[0] <= second <= ONE_RANGE_S[1]:
        return 1
    if ZERO_RANGE_S[0] <= first <= ZERO_RANGE_S[1] and ZERO_RANGE_S[0] <= second <= ZERO_RANGE_S[1]:
        return 0
    return None


def decode_edges(edges: Sequence[float]) -> List[Decoded]:
    """Packets in a run of zero-crossing times. The pairing of half-bits into bits is tried both ways
    (the trace may start in the middle of a bit) and the one that reads more packets wins."""
    best: List[Decoded] = []
    for offset in (0, 1):
        found = _decode_from(edges, offset)
        if len(found) > len(best):
            best = found
    return best


def _decode_from(edges: Sequence[float], offset: int) -> List[Decoded]:
    out: List[Decoded] = []
    bit_list: List[Tuple[int, float]] = []
    i = offset
    while i + 2 < len(edges):
        bit = _bit_of(edges[i + 1] - edges[i], edges[i + 2] - edges[i + 1])
        bit_list.append((bit if bit is not None else -1, edges[i]))
        i += 2
    ones = 0
    k = 0
    while k < len(bit_list):
        bit, start = bit_list[k]
        if bit == 1:
            ones += 1
            k += 1
            continue
        if bit == 0 and ones >= PREAMBLE_NEEDED:
            data, k2, good = [], k, True
            while True:
                if k2 + 9 > len(bit_list) or bit_list[k2][0] != 0:
                    good = False
                    break
                byte_bits = [b for b, _ in bit_list[k2 + 1:k2 + 9]]
                if -1 in byte_bits:
                    good = False
                    break
                data.append(int("".join(map(str, byte_bits)), 2))
                k2 += 9
                if k2 < len(bit_list) and bit_list[k2][0] == 1:     # the end bit
                    break
            if good and len(data) >= 2:
                check = 0
                for byte in data[:-1]:
                    check ^= byte
                out.append(Decoded(start, data, check == data[-1]))
                k = k2
                ones = 0
                continue
        ones = 0
        k += 1
    return out


def describe(data: Sequence[int]) -> str:
    """A packet in words: 'idle', 'loco 6313: forward speed 28 of 126', 'loco 3: F0 on, F1-F4 off'."""
    body = list(data[:-1]) if len(data) >= 2 else list(data)
    if body == [0xFF, 0x00]:
        return "idle"
    if body == [0x00, 0x00]:
        return "reset (all decoders)"
    if not body:
        return "empty"
    if 1 <= body[0] <= 127:
        address, rest = body[0], body[1:]
    elif 0xC0 <= body[0] <= 0xE7 and len(body) >= 2:
        address, rest = ((body[0] & 0x3F) << 8) | body[1], body[2:]
    else:
        return "packet " + " ".join(f"{b:02X}" for b in data)
    if len(rest) == 2 and rest[0] == 0x3F:
        direction = "forward" if rest[1] & 0x80 else "reverse"
        value = rest[1] & 0x7F
        what = "stop" if value == 0 else "EMERGENCY STOP" if value == 1 else f"speed {value - 1} of 126"
        return f"loco {address}: {direction} {what}"
    if len(rest) == 1 and rest[0] & 0xE0 == 0x80:
        on = [f"F{f}" for f, bit in ((0, 0x10), (1, 0x01), (2, 0x02), (3, 0x04), (4, 0x08)) if rest[0] & bit]
        return f"loco {address}: " + (", ".join(on) + " on" if on else "F0-F4 off")
    return f"loco {address}: " + " ".join(f"{b:02X}" for b in rest)


# The signals the scope offers.
SIGNALS = {
    "1 bits only": None,
    "idle packets": [idle()],
    "loco 3, forward speed 28": [speed128(3, 28), idle()],
    "loco 6313, forward speed 28": [speed128(6313, 28), idle()],
    "loco 6313, F0 on": [functions_f0_f4(6313, [0]), idle()],
}
