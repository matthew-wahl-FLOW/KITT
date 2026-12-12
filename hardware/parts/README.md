# Parts library (Cirkitt Designer)

One TOML file per part: its pins and the electrical facts the checks need, with the source of
each fact. Read by `services/pi_services/cirkitt_model.py`; design in `docs/cirkitt-designer.md`.

- `pins`: `name` (what wires use, e.g. `csb1:TRACK_A_1`), `number` (the physical pin, kept for a
  later KiCad export), `type` (KiCad's electrical types: `input`, `output`, `bidirectional`,
  `tri_state`, `passive`, `power_in`, `power_out`, `open_collector`, `open_emitter`, `no_connect`),
  and optional `i_max_a`, `v_min`, `v_max`, `notes`.
- `bridges`: pairs of pins that are the same conductor inside the part (a wire passed through a
  BD20's sense hole goes in at `SENSE_IN` and out at `SENSE_OUT`).
- `[[drives]]`: pin pairs the part drives, for the circuit solver: `plus`, `minus`, `kind` (`dc` or
  `dcc`) and optional `volts` (else the device's `supply_v`, or the voltage upstream of it). A DC
  supply's output, the EX-CSB1's two track outputs.
- `[[loads]]`: pin pairs the device's own `draw_a` (kitt-system.toml) is taken from: the EX-CSB1's
  barrel jack, a track section's rails (its trains).
- `sources`: where the facts come from. A fact that is not confirmed is left out or says so in
  `notes`; nothing is guessed.
- `[footprint] kicad`: empty until PCB work starts.

Board pins describe the hardware only. Which pin KITT uses for what is the wiring files' and the
firmware's business (`hardware/wiring/`).
