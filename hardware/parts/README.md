# Parts library (Cirkitt Designer)

One TOML file per part: its pins and the electrical facts the checks need, with the source of
each fact. Read by `services/pi_services/cirkitt_model.py`; design in `docs/cirkitt-designer.md`.

- `pins`: `name` (what wires use, e.g. `csb1:TRACK_A_1`), `number` (the physical pin, kept for a
  later KiCad export), `type` (KiCad's electrical types: `input`, `output`, `bidirectional`,
  `tri_state`, `passive`, `power_in`, `power_out`, `open_collector`, `open_emitter`, `no_connect`),
  and optional `i_max_a`, `v_min`, `v_max`, `notes`.
- `bridges`: pairs of pins that are the same conductor inside the part (a wire passed through a
  BD20's sense hole goes in at `SENSE_IN` and out at `SENSE_OUT`).
- `sources`: where the facts come from, one string per document: a short key, the URL, then title, revision or date and the
  pages or tables used (`"DS: https://... : Arduino Mega 2560 Rev3 user manual, Rev 5 dated 10/12/2026; 2.1 p.5"`).
  Notes cite the key (`(DS 2.1 p.5)`). `licence` says whether the documents may be copied (usually: link only).
  A fact that is not confirmed is left out, or its note starts with `?`; nothing is guessed.
- `candidate = true` for a part not chosen yet: its title says CANDIDATE and its first note says why.
- `generic = true` for parts with no single source (LED, resistor, DC supply, track): their values
  live on the place.
- Optional, read by the checks in `tests/unit/test_hardware_parts.py` (Cirkitt's loader ignores them):
  `[mechanical]` (`size_mm`, `origin`, `holes = [{ x, y, d }]` in mm, `hole_notes`), `[[connectors]]`
  (`id`, `kind`, `pins` in physical order), and on pins `connector` + `position` (the pad on that
  connector, for a later KiCad export), `port`, `mcu_pin`, `functions` (datasheet names), `arduino`, `bcm`, and `xy` (pad centre in mm, in the part's `[mechanical] origin`).
- `[footprint] kicad`: empty until PCB work starts.

Board pins describe the hardware only. Which pin KITT uses for what is the wiring files' and the
firmware's business (`hardware/wiring/`).

Every device, its part file and its sources: `docs/hardware-reference.md`.
