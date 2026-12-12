"""Copper wire facts for Cirkitt Designer's checks: gauge, diameter, resistance and ampacity.

Sources (docs/cirkitt-designer.md section 2.9):

- Diameter: the AWG definition, d = 0.127 mm x 92 ** ((36 - n) / 39).
- Resistance: annealed copper at 20 degC (1.724e-8 ohm m) over that diameter. Matches the
  "length-specific resistance" column of https://en.wikipedia.org/wiki/American_wire_gauge.
- Ampacity: the 60 degC and 75 degC columns of the same table, read 2026-12-11. Its footnotes:
  NFPA 70 (NEC 2014) Table 310.15(B)(16) for enclosed wire at 30 degC ambient, and, for 16 AWG and
  thinner, "Reference Data for Engineers" Table 11 (single unbundled wire in equipment).
- Bundle derating: MIL-W-5088 as quoted in a secondary source (unconfirmed): 2 wires 94%, 3 wires
  89%, 4 wires 83%, 5 or more 76%.

Text only: no GUI toolkit, no device. Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import math
from typing import Dict, Optional, Tuple

COPPER_OHM_M = 1.724e-8          # resistivity of annealed copper at 20 degC
COPPER_TEMPCO = 0.00393          # per degC, near 20 degC

# AWG -> (amps at 60 degC rating, amps at 75 degC rating)
AMPACITY: Dict[int, Tuple[float, float]] = {
    10: (30.0, 35.0), 12: (20.0, 25.0), 14: (15.0, 20.0), 16: (12.0, 16.0), 18: (10.0, 14.0),
    20: (5.0, 11.0), 22: (3.0, 7.0), 24: (2.1, 3.5), 26: (1.3, 2.2), 28: (0.83, 1.4), 30: (0.52, 0.86),
}
GAUGES = tuple(sorted(AMPACITY))
# Wires in one bundle or cable -> share of the single-wire rating they may carry.
BUNDLE_DERATING = {1: 1.0, 2: 0.94, 3: 0.89, 4: 0.83, 5: 0.76}


def diameter_mm(awg: int) -> float:
    return 0.127 * 92 ** ((36 - awg) / 39)


def ohm_per_m(awg: int, temp_c: float = 20.0) -> float:
    """Resistance of one metre of solid copper of this gauge."""
    area_m2 = math.pi * (diameter_mm(awg) / 1000) ** 2 / 4
    return COPPER_OHM_M / area_m2 * (1 + COPPER_TEMPCO * (temp_c - 20.0))


def derating(bundle: Optional[int]) -> float:
    if not bundle or bundle <= 1:
        return 1.0
    return BUNDLE_DERATING[min(bundle, 5)]


def ampacity(awg: int, bundle: Optional[int] = None) -> Tuple[float, float]:
    """(60 degC, 75 degC) current ratings for this gauge, derated for the bundle."""
    low, high = AMPACITY[awg]
    k = derating(bundle)
    return low * k, high * k


def metres_text(length_m: float) -> str:
    """'1.80 m (5 ft 11 in)'."""
    inches = round(length_m / 0.0254)
    feet, rest = divmod(inches, 12)
    imperial = f"{feet} ft {rest} in" if feet else f"{rest} in"
    return f"{length_m:.2f} m ({imperial})"
