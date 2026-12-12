"""Cirkitt Designer's circuit solver: modified nodal analysis (MNA), written for KITT from the textbook
method (docs/cirkitt-designer.md 6.2). No code from Falstad, SPICE or any other simulator.

Each element "stamps" its conductances and sources into a matrix; solving the matrix gives every node
voltage and every voltage-source current. Elements:

- resistor, voltage source, current source (a source's value may be a function of time);
- switch (open or closed, or a function of time: on- and off-resistance);
- capacitor and inductor (companion models: trapezoidal by default, or backward Euler);
- diode and LED (Shockley model, solved by Newton-Raphson with the step limited, so it converges).

``dc()`` finds the operating point (capacitors open, inductors shorted). ``transient()`` steps in time
from it. For a linear circuit the matrix is factorised once (LU) and reused while the switches stay as
they are, so a step is only a back-substitution. Every node also has a tiny conductance to ground
(GMIN), so a floating node gives 0 V instead of a failure.

Sign conventions: an element's current is from its first node to its second, through the element. For
a voltage source that is the current going INTO its + terminal, so a source that delivers power shows
a negative current (``Solution.delivered`` gives it the other way round).

Text only: no GUI toolkit, no device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple, Union

GROUND = ("0", "gnd", "GND")
GMIN = 1e-12                  # siemens from every node to ground
VT = 0.025852                 # thermal voltage at 27 degC
Value = Union[float, Callable[[float], float]]


class SolverError(ValueError):
    """The circuit cannot be solved (singular: two sources fighting, a loop of voltage sources, ...)."""


def _at(value: Value, t: float) -> float:
    return float(value(t)) if callable(value) else float(value)


@dataclass
class Element:
    name: str
    kind: str                 # R V I C L D S
    a: int                    # node indices; -1 is ground
    b: int
    value: Value = 0.0        # ohms, volts, amps, farads, henries; for S: closed (bool or function)
    params: Dict[str, float] = field(default_factory=dict)
    branch: int = -1          # extra MNA row for V (and L at DC)
    state_v: float = 0.0      # companion models: voltage and current at the previous step
    state_i: float = 0.0
    vd: float = 0.0           # diodes: last junction voltage (Newton-Raphson)


@dataclass
class Solution:
    t: float
    voltages: Dict[str, float]
    currents: Dict[str, float]          # element name -> current, first node to second, through it

    def v(self, node: str) -> float:
        return 0.0 if node in GROUND else self.voltages[node]

    def delivered(self, source: str) -> float:
        """The current a voltage source pushes out of its + terminal into the circuit."""
        return -self.currents[source]


@dataclass
class Trace:
    t: List[float]
    voltages: Dict[str, List[float]]
    currents: Dict[str, List[float]]


class Circuit:
    def __init__(self) -> None:
        self.nodes: Dict[str, int] = {}
        self.elements: List[Element] = []
        self._names: Dict[str, Element] = {}

    # -- building --------------------------------------------------------------------------------

    def node(self, name: str) -> int:
        if name in GROUND:
            return -1
        if name not in self.nodes:
            self.nodes[name] = len(self.nodes)
        return self.nodes[name]

    def _add(self, name: str, kind: str, a: str, b: str, value: Value, **params: float) -> Element:
        if name in self._names:
            raise SolverError(f"element {name!r} is defined twice")
        if a == b or (a in GROUND and b in GROUND):
            raise SolverError(f"{name}: both ends on the same node")
        element = Element(name, kind, self.node(a), self.node(b), value, dict(params))
        self.elements.append(element)
        self._names[name] = element
        return element

    def resistor(self, name: str, a: str, b: str, ohms: float) -> Element:
        if not ohms > 0:
            raise SolverError(f"{name}: a resistance must be above 0 ohm")
        return self._add(name, "R", a, b, ohms)

    def vsource(self, name: str, plus: str, minus: str, volts: Value) -> Element:
        return self._add(name, "V", plus, minus, volts)

    def isource(self, name: str, a: str, b: str, amps: Value) -> Element:
        """``amps`` flows from a, through the source, to b (out of the source into b)."""
        return self._add(name, "I", a, b, amps)

    def capacitor(self, name: str, a: str, b: str, farads: float, v0: Optional[float] = None) -> Element:
        if not farads > 0:
            raise SolverError(f"{name}: a capacitance must be above 0")
        return self._add(name, "C", a, b, farads, **({"v0": v0} if v0 is not None else {}))

    def inductor(self, name: str, a: str, b: str, henries: float, i0: Optional[float] = None) -> Element:
        if not henries > 0:
            raise SolverError(f"{name}: an inductance must be above 0")
        return self._add(name, "L", a, b, henries, **({"i0": i0} if i0 is not None else {}))

    def diode(self, name: str, anode: str, cathode: str, i_s: float = 1e-14, n: float = 1.0) -> Element:
        return self._add(name, "D", anode, cathode, 0.0, i_s=i_s, n=n)

    def led(self, name: str, anode: str, cathode: str, vf: float = 2.0, if_a: float = 0.020, n: float = 2.0) -> Element:
        """An LED that drops ``vf`` at ``if_a`` (from its datasheet), as a diode with n = 2."""
        i_s = if_a / (math.exp(vf / (n * VT)) - 1)
        return self._add(name, "D", anode, cathode, 0.0, i_s=i_s, n=n)

    def switch(self, name: str, a: str, b: str, closed: Union[bool, Callable[[float], bool]],
               r_on: float = 1e-3, r_off: float = 1e9) -> Element:
        return self._add(name, "S", a, b, closed, r_on=r_on, r_off=r_off)

    # -- solving ---------------------------------------------------------------------------------

    def _size(self, dc: bool) -> int:
        n = len(self.nodes)
        for e in self.elements:
            if e.kind == "V" or (e.kind == "L" and dc):
                e.branch = n
                n += 1
            else:
                e.branch = -1
        return n

    def _stamp(self, t: float, dt: Optional[float], method: str, dc: bool, matrix: bool = True
               ) -> Tuple[Optional[List[List[float]]], List[float], bool]:
        """The MNA matrix A and right-hand side z. ``matrix=False``: only z (A is reused, factorised)."""
        size = self._size(dc)
        A = [[0.0] * size for _ in range(size)] if matrix else None
        z = [0.0] * size
        nonlinear = False

        def g(a: int, b: int, value: float) -> None:
            if A is None:
                return
            if a >= 0:
                A[a][a] += value
            if b >= 0:
                A[b][b] += value
            if a >= 0 and b >= 0:
                A[a][b] -= value
                A[b][a] -= value

        def i_out(a: int, b: int, value: float) -> None:
            """``value`` amps leave node a and enter node b through the element (a known current)."""
            if a >= 0:
                z[a] -= value
            if b >= 0:
                z[b] += value

        def branch(e: Element, volts: float) -> None:
            k = e.branch
            z[k] = volts
            if A is None:
                return
            if e.a >= 0:
                A[e.a][k] += 1
                A[k][e.a] += 1
            if e.b >= 0:
                A[e.b][k] -= 1
                A[k][e.b] -= 1

        if A is not None:
            for i in range(len(self.nodes)):
                A[i][i] += GMIN
        for e in self.elements:
            if e.kind == "R":
                g(e.a, e.b, 1.0 / float(e.value))
            elif e.kind == "V":
                branch(e, _at(e.value, t))
            elif e.kind == "I":
                i_out(e.a, e.b, _at(e.value, t))
            elif e.kind == "S":
                closed = bool(e.value(t)) if callable(e.value) else bool(e.value)
                g(e.a, e.b, 1.0 / (e.params["r_on"] if closed else e.params["r_off"]))
            elif e.kind == "C":
                if dc:
                    continue                                  # open at DC (GMIN keeps the nodes defined)
                geq = (2.0 if method == "trap" else 1.0) * float(e.value) / dt
                j = geq * e.state_v + (e.state_i if method == "trap" else 0.0)
                g(e.a, e.b, geq)
                i_out(e.a, e.b, -j)                           # the history term pushes current into a
            elif e.kind == "L":
                if dc:
                    branch(e, 0.0)                            # a short at DC
                    continue
                geq = (0.5 if method == "trap" else 1.0) * dt / float(e.value)
                k = e.state_i + (geq * e.state_v if method == "trap" else 0.0)
                g(e.a, e.b, geq)
                i_out(e.a, e.b, k)
            elif e.kind == "D":
                nonlinear = True
                nvt = e.params["n"] * VT
                vd = e.vd
                ex = math.exp(min(vd / nvt, 80.0))
                gd = e.params["i_s"] / nvt * ex + GMIN
                idd = e.params["i_s"] * (ex - 1.0)
                g(e.a, e.b, gd)
                i_out(e.a, e.b, idd - gd * vd)
        return A, z, nonlinear

    def _node_v(self, x: List[float], index: int) -> float:
        return 0.0 if index < 0 else x[index]

    def _solve_point(self, t: float, dt: Optional[float], method: str, dc: bool,
                     cache: Optional[Dict] = None) -> List[float]:
        linear = not any(e.kind == "D" for e in self.elements)
        for _ in range(200):
            if cache is not None and linear:
                key = tuple(bool(e.value(t)) if callable(e.value) else bool(e.value)
                            for e in self.elements if e.kind == "S")
                lu = cache.get(key)
                if lu is None:
                    A, z, nonlinear = self._stamp(t, dt, method, dc)
                    lu = cache[key] = lu_factor(A)
                else:
                    _, z, nonlinear = self._stamp(t, dt, method, dc, matrix=False)
                x = lu_solve(lu, z)
            else:
                A, z, nonlinear = self._stamp(t, dt, method, dc)
                x = lu_solve(lu_factor(A), z)
            if not nonlinear:
                return x
            converged = True
            for e in self.elements:
                if e.kind != "D":
                    continue
                new = self._node_v(x, e.a) - self._node_v(x, e.b)
                limited = _limit(new, e.vd, e.params["n"] * VT)
                if abs(limited - e.vd) > 1e-6 + 1e-4 * abs(e.vd):
                    converged = False
                e.vd = limited
            if converged:
                return x
        raise SolverError("did not converge (a diode or LED could not settle)")

    def _currents(self, x: List[float], t: float, dt: Optional[float], method: str, dc: bool) -> Dict[str, float]:
        out: Dict[str, float] = {}
        for e in self.elements:
            v = self._node_v(x, e.a) - self._node_v(x, e.b)
            if e.kind == "R":
                out[e.name] = v / float(e.value)
            elif e.kind == "V" or (e.kind == "L" and dc):
                out[e.name] = x[e.branch]
            elif e.kind == "I":
                out[e.name] = _at(e.value, t)
            elif e.kind == "S":
                closed = bool(e.value(t)) if callable(e.value) else bool(e.value)
                out[e.name] = v / (e.params["r_on"] if closed else e.params["r_off"])
            elif e.kind == "C":
                if dc:
                    out[e.name] = 0.0
                else:
                    geq = (2.0 if method == "trap" else 1.0) * float(e.value) / dt
                    out[e.name] = geq * v - (geq * e.state_v + (e.state_i if method == "trap" else 0.0))
            elif e.kind == "L":
                geq = (0.5 if method == "trap" else 1.0) * dt / float(e.value)
                out[e.name] = geq * v + e.state_i + (geq * e.state_v if method == "trap" else 0.0)
            elif e.kind == "D":
                out[e.name] = e.params["i_s"] * (math.exp(min(v / (e.params["n"] * VT), 80.0)) - 1.0)
        return out

    def _solution(self, x: List[float], currents: Dict[str, float], t: float) -> Solution:
        return Solution(t, {name: x[i] for name, i in self.nodes.items()}, currents)

    def dc(self, t: float = 0.0) -> Solution:
        """The operating point: capacitors open, inductors shorted."""
        for e in self.elements:
            if e.kind == "D":
                e.vd = 0.6 * e.params["n"]
        try:
            x = self._solve_point(t, None, "trap", True)
        except ZeroDivisionError as exc:
            raise SolverError("the circuit has no single solution (two voltage sources in parallel, or a loop of "
                              "them?)") from exc
        return self._solution(x, self._currents(x, t, None, "trap", True), t)

    def transient(self, t_end: float, dt: float, method: str = "trap", start: str = "dc",
                  probes: Optional[Sequence[str]] = None) -> Trace:
        """Step from 0 to ``t_end``. ``start``: "dc" (the operating point, with any v0 and i0 given) or
        "zero" (everything at rest). ``probes``: the node and element names to record (all if None)."""
        if method not in ("trap", "be"):
            raise SolverError("method must be 'trap' or 'be'")
        if not (dt > 0 and t_end > 0):
            raise SolverError("dt and t_end must be above 0")
        if start == "dc":
            first = self.dc(0.0)
            for e in self.elements:
                v = first.v(self._name_of(e.a)) - first.v(self._name_of(e.b))
                e.state_v = e.params.get("v0", v) if e.kind == "C" else v
                e.state_i = e.params.get("i0", first.currents[e.name]) if e.kind == "L" else first.currents[e.name]
                if e.kind == "C" and "v0" in e.params:
                    e.state_i = 0.0
        else:
            first = None
            for e in self.elements:
                e.state_v = e.params.get("v0", 0.0) if e.kind == "C" else 0.0
                e.state_i = e.params.get("i0", 0.0) if e.kind == "L" else 0.0
                if e.kind == "D":
                    e.vd = 0.0
        node_names = list(self.nodes) if probes is None else [p for p in probes if p in self.nodes]
        element_names = [e.name for e in self.elements] if probes is None else [p for p in probes if p in self._names]
        trace = Trace([], {n: [] for n in node_names}, {n: [] for n in element_names})
        cache: Dict = {}
        steps = int(round(t_end / dt))
        if first is not None:
            self._record(trace, first)
        for step in range(1, steps + 1):
            t = step * dt
            try:
                x = self._solve_point(t, dt, method, False, cache)
            except ZeroDivisionError as exc:
                raise SolverError(f"no single solution at t = {t:g} s") from exc
            currents = self._currents(x, t, dt, method, False)
            for e in self.elements:
                e.state_v = self._node_v(x, e.a) - self._node_v(x, e.b)
                e.state_i = currents[e.name]
            self._record(trace, self._solution(x, currents, t))
        return trace

    def _name_of(self, index: int) -> str:
        if index < 0:
            return "0"
        return next(name for name, i in self.nodes.items() if i == index)

    @staticmethod
    def _record(trace: Trace, s: Solution) -> None:
        trace.t.append(s.t)
        for name, values in trace.voltages.items():
            values.append(s.voltages[name])
        for name, values in trace.currents.items():
            values.append(s.currents[name])


def _limit(new: float, old: float, nvt: float) -> float:
    """Keep a diode's Newton-Raphson step sane: above about 0.7 V-per-n, move at most 2 nVt-ish in
    the exponential's terms (the usual junction limiting)."""
    critical = nvt * math.log(nvt / (math.sqrt(2) * 1e-14))
    if new > critical and abs(new - old) > 2 * nvt:
        if old > 0:
            arg = 1 + (new - old) / nvt
            return old + nvt * math.log(arg) if arg > 0 else critical
        return nvt * math.log(new / nvt) if new > nvt else new
    return new


# -- dense LU with partial pivoting (small circuits: tens to low hundreds of nodes) ----------------

def lu_factor(A: List[List[float]]) -> Tuple[List[List[float]], List[int]]:
    n = len(A)
    M = [row[:] for row in A]
    perm = list(range(n))
    for k in range(n):
        pivot = max(range(k, n), key=lambda r: abs(M[r][k]))
        if abs(M[pivot][k]) < 1e-18:
            raise ZeroDivisionError("singular matrix")
        if pivot != k:
            M[k], M[pivot] = M[pivot], M[k]
            perm[k], perm[pivot] = perm[pivot], perm[k]
        pk = M[k][k]
        row_k = M[k]
        for r in range(k + 1, n):
            factor = M[r][k] / pk
            if factor:
                M[r][k] = factor
                row_r = M[r]
                for c in range(k + 1, n):
                    row_r[c] -= factor * row_k[c]
            else:
                M[r][k] = 0.0
    return M, perm


def lu_solve(lu: Tuple[List[List[float]], List[int]], b: List[float]) -> List[float]:
    M, perm = lu
    n = len(M)
    y = [b[p] for p in perm]
    for r in range(n):
        row = M[r]
        s = y[r]
        for c in range(r):
            s -= row[c] * y[c]
        y[r] = s
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        row = M[r]
        s = y[r]
        for c in range(r + 1, n):
            s -= row[c] * x[c]
        x[r] = s / row[r]
    return x
