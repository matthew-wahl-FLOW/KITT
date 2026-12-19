# Operation and maintenance: test oval

Operation and maintenance (O&M) records for the 4' x 8' TEST oval (`kitt/layouts/oval-4x8`): the
equipment, how it is installed and wired, how it is commissioned, and how it is maintained. The same
wiring rules apply to the full layout (a loop of about 100 ft); see
[Full layout notes](installation.md#full-layout-notes).

Status: 2026-12-16. Items marked **TO CONFIRM** are not settled; do not build to them until they are
confirmed on the bench.

## Pages

| Page | Contents |
|---|---|
| [products.md](products.md) | Equipment list: role, key ratings and notes for each item |
| [installation.md](installation.md) | Blocks, gaps, bus and feeders, BD20 detectors, turnouts and frog relays, power supplies, wiring diagram |
| [commissioning.md](commissioning.md) | Ordered checklist from the Mega pin test to per-block detector sign-off |
| [maintenance.md](maintenance.md) | Routine checks and what to redo after a change |
| [full-layout.md](full-layout.md) | Full layout, proposed: a node at each turnout on a CAN bus, with the CSB1 as turnout authority |
| [incident-2026-12-15.md](incident-2026-12-15.md) | 120 V on the rails: what failed, what was tested, what changed |

## Diagrams

| Diagram | File | Printable version |
|---|---|---|
| Track wiring (blocks, gaps, bus, BD20s, turnouts) | [img/track-wiring.svg](img/track-wiring.svg) | [KITT track wiring page](https://claude.ai/artifact/J1H5SLEVdKi2FB1kKJCU5Z) |
| BD20 bench test wiring | [img/bd20-bench-test.svg](img/bd20-bench-test.svg) | [BD20 bench test sheet](https://claude.ai/artifact/7TPckzwax1QCgLHbqoFZgu) |
| Full layout, proposed: wiring with turnout nodes | [img/full-layout-nodes.svg](img/full-layout-nodes.svg) | [KITT full layout wiring page](https://claude.ai/artifact/QH7g62MkLHLEqJwTYLxR38) |
| Turnout node, proposed | [img/turnout-node.svg](img/turnout-node.svg) | [KITT full layout wiring page](https://claude.ai/artifact/QH7g62MkLHLEqJwTYLxR38) |

The printable pages are Flow Engineering artifact pages. The SVG files in `img/` are copies of their
diagrams taken on 2026-12-16. If the two differ, the printable page is the later one; update the SVG
to match.

## Related documents

- [`docs/SAFETY.md`](../SAFETY.md): safety procedures. The EX-CSB1 is the only authority for track
  power and turnouts.
- [`docs/commissioning.md`](../commissioning.md): occupancy sensor commissioning procedure, used in
  step 7 of the commissioning checklist.
- [`kitt/layouts/oval-4x8/README.md`](../../kitt/layouts/oval-4x8/README.md): track plan, block and
  turnout numbering.
- [`hardware/parts/`](../../hardware/parts/): part records (pins and ratings) for the boards and the
  BD20.
