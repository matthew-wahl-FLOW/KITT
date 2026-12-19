# Live-test light (design)

Status: **design only, for the owner's decisions.** Nothing is built, wired or flashed. The questions are at
the end. The Mega Firmware & Power Lamp session owns `kitt_mega` and `mega_feed`, and the Pin Map session the
pins; both join once this is approved. Revised after Mom's safety review (2026-12-12).

The owner asked, on 2026-12-12: "have someone start working on having some lights blink when a live TEST is
underway".

## What it tells people

Blinking: "A KITT program can move a train or switch track power right now. Keep hands off the track."

Dark means only **"no KITT test is known to be running"**. It never means the track is safe: another program
(DecoderPro, a browser) can hold the CSB1 without KITT knowing, and a train can be left running by hand. The
light must not look like a railway signal (CROR aspects) or the block status lights.

## What counts as a live test (question 1)

Every KITT program that can **write** to the CSB1, from the moment its port opens until the CSB1 has confirmed
track power off (`<p0`) at the end of its run:

- the supervised lap (`lap_scheduler supervised`), any loco;
- the supervised drive (`--drive`) and the throttle test lap (`--throttle-lap`, PR 134, if approved);
- the dispatcher's live mode (`serve --live`, refused today until its gates are met, but listed so it is
  covered when it is enabled).

Not live: every `--simulate` run, the dry-run scheduler, KITT LINK (it never sends), the Throttle window (dry
run), and `prog_reader`'s read-only decoder reads. Cirkitt LIVE/Test panels and bench tests of other hardware
are an owner question.

**Not optional.** The live signal is sent by the CSB1 link itself when it opens (the supervised transport and
the dispatcher's live transport), not by an option such as today's `--lamp`. A live program cannot run without
telling the light. If the light is not there to hear it (see "Acknowledged"), the owner decides whether the run
refuses `ON` or only warns (question 3).

## The three states

| State | Looks like (question 4) | Shown when |
|---|---|---|
| **Live** | fast double flash: two 0.15 s flashes, then 0.7 s dark | the live program itself sent `T` within the last 3 s |
| **Unknown** | its own flasher, about 1 Hz (from the hardware, below) | **latched** at every start of the Mega and at every watchdog trip: when `T` stops without `E` (the program was killed or crashed; the guardian may be stopping the train), when the Mega has heard nothing from the Pi for 3 s, and whenever the Mega itself is lost, hung or unpowered |
| **No KITT test known running** | dark | only from a **fresh `E`**, which a live program sends once, only after its stop sequence had `<p0` confirmed by the CSB1; it stays dark only while `mega_feed`'s keep-alive `K` keeps arriving |

The Mega leaves Unknown only on a fresh `E` (to dark) or a `T` (to Live). Nothing else can make it dark: not
`K`, not a `READY`, not a reconnect.

There is no "none" letter and no "dark by silence": dark is reached only through a confirmed end of a run.
After a crash the light stays on Unknown until the next KITT run ends with its power off confirmed. There is no
"clear" button in KITT LINK: KITT LINK never sends and never decides power is off (CLAUDE.md).

## Fail-safe hardware: dark needs the Mega to hold it dark

The Mega's own watchdog cannot cover the Mega itself: on a reset, a stuck bootloader (memory
`mega-reset-bootloader-gap`), a hang, an unplugged USB cable or a lost Mega supply, its pins float or go low.
So the window must light **by itself** unless the Mega actively holds it dark, as block light 5 does:

- **Unknown LED:** a self-flashing LED (it flashes on its own, about 1 Hz), switched by a transistor that is
  **on through a pull-up** unless it is actively held off.
- **A dynamic hold, so a hung Mega cannot hold it dark.** A Mega that hangs keeps its pins as they were, so a
  pin held low is not proof of life. Instead the Mega **toggles** its hold pin (for example at 100 Hz) from its
  main loop, into a retriggerable one-shot or a small charge pump that holds the Unknown LED off only while the
  pulses keep coming. A hung, reset, stuck or unpowered Mega stops toggling, and the Unknown LED lights within
  a fraction of a second. The Mega toggles only in the Live and Not-live states, and stops in Unknown. (Mega
  Firmware's watchdog work, PR 143, resets a hung Mega; it does not replace this hold, which also covers the
  time before and after a reset.)
- **Isolated from the Mega's pin:** the hold drives the LED switch through an **optocoupler**, so the pull-up
  on the LED side can never back-feed an unpowered Mega's pin clamp and starve the switch.
- **Live LED:** a second LED in the same window, driven by the Mega for the double flash.
- **Its own supply:** the Unknown LED's circuit takes its power from the enclosure's 5 V or 12 V rail, not from
  the Mega's 5 V, so a lost Mega supply still shows Unknown. If the whole enclosure is unpowered the window is
  dark: the owner accepts or rejects that gap (question 5), and the panel label says "dark: no KITT test known
  running, or this panel is unpowered".
- The pin and the exact parts (one-shot or charge pump, optocoupler, transistor, resistors, the self-flashing
  LED's current) go to the Pin Map and Cirkitt sessions after approval. Nothing is claimed here.
- **Bench tests before use:** Mega USB unplugged, Mega supply removed, Mega held in reset, Mega halted in a
  loop (test firmware): each must show Unknown flashing within 1 s.

## How it is driven

- **One `mega_feed` connection per live program.** The program's one connection to `mega_feed` carries both
  the track-power lamp letters and the live-test letters, and **reads every reply** (`BUSY`, "no live-test
  light", `OK live`, `OK ended`). Today the lamp socket takes one client and `FeedLamp` never reads replies; a
  separate `T`/`E` client from the same program would be turned away (`BUSY`). So this replaces `FeedLamp`'s
  connection with one that does both and reads replies.
- **`T` comes only from the live program, every second.** `mega_feed` forwards each `T` once, as it arrives,
  and **never sends `T` on its own** (no repeat of the last letter, no resend after `READY`). If the program
  dies, `T` stops, and 3 s later the Mega's watchdog latches Unknown.
- **`E` is one shot.** The live program sends it once, only after its stop sequence had `<p0` confirmed, before
  it closes the port. `mega_feed` forwards it once and does not keep it: it is never resent after a gap, a
  reconnect or a `READY`. `mega_feed` forgets any `E` it has seen whenever a client connects, is turned away or
  sends `T`.
- **`K`, `mega_feed`'s keep-alive, every second while no live program is connected.** It keeps the light dark
  **only if it is already dark** (from a fresh `E`), so dark has a watchdog too: no `K` for 3 s and the Mega
  latches Unknown. `K` never turns Unknown or Live into dark.
- **Held like the lamp letters:** nothing is sent under `NO_READY` and `QUIET` (while the Mega may be
  resetting; memory `mega-reset-bootloader-gap`). On the Mega the light has its own watchdog timestamp, apart
  from the lamp's `lastLetterMs`.
- **Letters:** `T` (live), `E` (ended, power off confirmed) and `K` (keep dark). In use today: the lamp's
  `G B R F Y O` and `?`, the temperature bar's lowercase letters, EPICAC's proposed bytes from 0x80, and the
  block occupancy lights' `L` lines. `T`, `E` and `K` are free; to be agreed with the Mega Firmware session.
- **Advertised:** `kitt_mega` lists the light in its `READY` line (for example `live 30`). `mega_feed` forwards
  `T`/`E`/`K` only to firmware that lists it; otherwise it answers the live program "no live-test light".
- **Acknowledged before `ON`:** the Mega answers `OK live` to `T`; `mega_feed` relays it to the live program.
  **Recommended: a run refuses `ON` until it has `OK live`** (question 3). If the owner prefers "warn and carry
  on" instead, then during such a run the window can be **dark while the track is live**, and the warning says so.
- **When:** the live program sends its first `T` as soon as its CSB1 port opens, then every second. The light is
  told only after the stop commands have been sent (as the lamp is), so it can never delay a stop. A stop that is
  not confirmed never sends `E`: the light goes Unknown 3 s after the last `T`.
- **This adds a write path** (three letters through `mega_feed`) and a Mega output, so it needs the owner's yes,
  a `kitt_mega` change and a Mega reflash (also the owner's yes).

## Questions for the owner

1. **What counts as live:** the lap, drive, throttle lap and the dispatcher's live mode, from port open to power
   off confirmed? Should Cirkitt LIVE/Test panels or other hardware bench tests count?
2. **Where:** a dedicated window lettered LIVE TEST on the enclosure status face (recommended)?
3. **No light acknowledged** (no `mega_feed`, old Mega firmware, Mega lost): should a run **refuse `ON`**
   (recommended), or only **warn** and carry on, knowing the window can then be dark during a live run?
4. **Colour and patterns:** a colour that no CROR aspect and no block or panel light uses, confirmed in the LEDs
   on hand (magenta proposed; not white, which the block lights use and CROR's lunar resembles). Fast double
   flash for Live, the self-flasher for Unknown, dark for No KITT test known running?
5. **The unpowered-panel gap:** accept that the window is dark when the enclosure itself has no power, with the
   label saying so? (The Mega being lost is covered by the self-flasher.)
6. **The write path and reflash:** may `mega_feed` relay `T`, `E` and `K` and `kitt_mega` drive the light, with
   a Mega reflash when it is ready?
