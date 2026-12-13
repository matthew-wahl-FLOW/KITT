"""Cirkitt Designer's virtual oscilloscope (Falstad-style; docs/cirkitt-designer.md 5.2): the data and
the readouts, without GTK. The Simulate panel draws what this returns.

A scope run builds the wiring as a circuit (cirkitt_circuit.build), with every DCC output switching
polarity on a waveform, and steps it in time with the solver (cirkitt_mna.transient). Each channel is
a pin's voltage (to the circuit's reference: the first supply's minus) or a wire's current. For each
channel it reports min, max, peak-to-peak, mean, RMS and frequency (from crossings of the mean), and
picks a volts- or amps-per-division from the 1-2-5 sequence. A trigger finds the first rising crossing
of a level, as a scope does, so a repeating wave stands still.

The DCC signal is a run of "1" bits (58 us half-bits, NMRA S-9.1) or real packets from cirkitt_dcc
(``signal``: one of cirkitt_dcc.SIGNALS). The first voltage channel is decoded back into packets
(``decoded``), as a DCC sniffer would, and the error byte is checked. Advice only: a simulation of
the recorded wiring, not a measurement.

Text only: no GUI toolkit, no device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from services.pi_services import cirkitt_circuit as ccir
from services.pi_services import cirkitt_dcc as dcc
from services.pi_services import cirkitt_model as cm

ONE_HALF_BIT_S = 58e-6                         # NMRA S-9.1 nominal "1" half-bit
WINDOWS_S = (0.5e-3, 1e-3, 2e-3, 5e-3, 10e-3, 20e-3)   # time windows the panel offers
MAX_STEP_S = 2e-6                               # fine enough to time a 58 us half-bit for the decoder
DIVISIONS = 10                                  # across the screen
STEPS_PER_WINDOW = 1000


def ones_wave(t: float) -> float:
    """A DCC run of "1" bits: +1 for one half-bit, -1 for the next (until real packets are built)."""
    return 1.0 if int(t // ONE_HALF_BIT_S) % 2 == 0 else -1.0


@dataclass(frozen=True)
class Channel:
    kind: str           # "v": a pin's voltage; "i": a wire's current
    ref: str            # "place:PIN" or a wire id
    label: str = ""

    @property
    def unit(self) -> str:
        return "V" if self.kind == "v" else "A"


@dataclass
class Readout:
    minimum: float
    maximum: float
    mean: float
    rms: float
    frequency: Optional[float]      # Hz, from rising crossings of the mean; None when it does not repeat

    @property
    def peak_to_peak(self) -> float:
        return self.maximum - self.minimum


@dataclass
class ScopeResult:
    t: List[float]
    series: Dict[str, List[float]]                 # channel label -> values
    channels: List[Channel]
    readouts: Dict[str, Readout] = field(default_factory=dict)
    per_div: Dict[str, float] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)
    error: str = ""
    decoded: List[dcc.Decoded] = field(default_factory=list)      # packets read back from a voltage channel
    signal: str = ""


def measure(values: Sequence[float], t: Sequence[float]) -> Readout:
    if not values:
        return Readout(0.0, 0.0, 0.0, 0.0, None)
    mean = sum(values) / len(values)
    rms = math.sqrt(sum(v * v for v in values) / len(values))
    crossings = [t[i] for i in range(1, len(values)) if values[i - 1] < mean <= values[i]]
    frequency = None
    if len(crossings) >= 2 and max(values) - min(values) > 1e-9:
        frequency = (len(crossings) - 1) / (crossings[-1] - crossings[0])
    return Readout(min(values), max(values), mean, rms, frequency)


def per_division(peak: float) -> float:
    """The smallest 1-2-5 step that fits ``peak`` in 4 divisions either side of the centre line."""
    if peak <= 0:
        return 1.0
    target = peak / 4
    exponent = math.floor(math.log10(target))
    for step in (1, 2, 5, 10):
        value = step * 10 ** exponent
        if value >= target * (1 - 1e-9):
            return value
    return 10 ** (exponent + 1)


def trigger_index(values: Sequence[float], level: float) -> int:
    """The first index where the values rise through ``level`` (0 if they never do)."""
    for i in range(1, len(values)):
        if values[i - 1] < level <= values[i]:
            return i
    return 0


def channels_for(wiring: cm.Wiring) -> List[Channel]:
    """Every wire's current and every wired pin's voltage, for the panel's channel lists."""
    out = [Channel("i", w.id, f"I {w.id}") for w in wiring.wires]
    pins = sorted({ref for w in wiring.wires for ref in (w.a, w.b)})
    out += [Channel("v", f"{place}:{pin}", f"V {wiring.places[place].ref} {pin}") for place, pin in pins]
    return out


def run(wiring: cm.Wiring, channels: Sequence[Channel], window_s: float = 1e-3,
        wave: Optional[Callable[[float], float]] = None, steps: Optional[int] = None,
        signal: str = "1 bits only") -> ScopeResult:
    """``signal``: a name from cirkitt_dcc.SIGNALS (ignored when ``wave`` is given)."""
    if wave is None:
        packets = dcc.SIGNALS.get(signal)
        wave = ones_wave if packets is None else dcc.waveform(packets)
    if steps is None:
        steps = max(STEPS_PER_WINDOW, math.ceil(window_s / MAX_STEP_S))
    try:
        built = ccir.build(wiring, dcc_wave=wave)
    except ccir.SOLVE_ERRORS as exc:
        return ScopeResult([], {}, list(channels), signal=signal, error=f"cannot be built into a circuit: {exc}")
    result = ScopeResult([], {}, list(channels), notes=list(built.notes), signal=signal)
    probes = []
    for ch in channels:
        if ch.kind == "i":
            element = built.wire_element.get(ch.ref)
            if element is None:
                result.notes.append(f"{ch.label or ch.ref}: that wire is not in the circuit.")
            else:
                probes.append(element)
        else:
            place, _, pin = ch.ref.partition(":")
            node = built.node_of.get((place, pin))
            if node is None or (node != "0" and node not in built.circuit.nodes):
                result.notes.append(f"{ch.label or ch.ref}: that pin is not in the circuit.")
            elif node != "0":
                probes.append(node)
    try:
        trace = built.circuit.transient(window_s, window_s / steps, method="trap", start="dc", probes=probes)
    except ccir.SOLVE_ERRORS as exc:
        result.error = str(exc)
        return result
    result.t = trace.t
    tried_decode = False
    for ch in channels:
        label = ch.label or ch.ref
        values: Optional[List[float]] = None
        if ch.kind == "i":
            element = built.wire_element.get(ch.ref)
            values = trace.currents.get(element) if element else None
        else:
            place, _, pin = ch.ref.partition(":")
            node = built.node_of.get((place, pin))
            if node == "0":
                values = [0.0] * len(trace.t)
            elif node is not None:
                values = trace.voltages.get(node)
        if values is None:
            continue
        result.series[label] = list(values)
        result.readouts[label] = measure(values, trace.t)
        peak = max(abs(result.readouts[label].minimum), abs(result.readouts[label].maximum))
        result.per_div[label] = per_division(peak)
        if ch.kind == "v" and not tried_decode and result.readouts[label].peak_to_peak > 1.0:
            tried_decode = True
            r = result.readouts[label]
            result.decoded = dcc.decode_edges(dcc.edges_of(values, trace.t, (r.minimum + r.maximum) / 2))
            if not result.decoded and signal != "1 bits only":
                result.notes.append(f"No DCC packet could be read back from {label} (sliced at the middle of "
                                    "its swing): the window may be too short for a whole packet.")
    return result


SI_PREFIXES = ((1.0, ""), (1e-3, "m"), (1e-6, "u"), (1e-9, "n"), (1e-12, "p"))
TINY = 1e-15          # below this a reading is shown as about zero (solver leakage, not a signal)


def format_value(value: float, unit: str) -> str:
    """Three significant figures with an SI prefix down to pico; never e-notation."""
    magnitude = abs(value)
    if magnitude >= 1 or magnitude == 0:
        return f"{value:.3g} {unit}"
    if magnitude < TINY:
        return f"~0 {unit}"
    for scale, prefix in SI_PREFIXES[1:]:
        if magnitude >= scale:
            return f"{value / scale:.3g} {prefix}{unit}"
    return f"{value / 1e-12:.3g} p{unit}"


def readout_text(result: ScopeResult) -> List[str]:
    lines = []
    if result.decoded:
        lines.append("Decoded: " + "; ".join(f"{p.start_s * 1e3:.2f} ms {p.text()}" for p in result.decoded))
    for ch in result.channels:
        label = ch.label or ch.ref
        r = result.readouts.get(label)
        if r is None:
            continue
        freq = f"{r.frequency / 1e3:.2f} kHz" if r.frequency else "no repeat"
        lines.append(f"{label}: {format_value(result.per_div[label], ch.unit)}/div, min {format_value(r.minimum, ch.unit)}, "
                     f"max {format_value(r.maximum, ch.unit)}, p-p {format_value(r.peak_to_peak, ch.unit)}, "
                     f"RMS {format_value(r.rms, ch.unit)}, {freq}")
    return lines
