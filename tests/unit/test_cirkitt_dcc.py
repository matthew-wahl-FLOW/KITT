"""Tests for DCC packets, waveform and decoder (cirkitt_dcc.py) against the NMRA rules, and the scope
decoding a simulated track. No GTK, no hardware."""

import unittest

from services.pi_services import cirkitt_dcc as d
from services.pi_services import cirkitt_scope as sc
from tests.unit import test_cirkitt_scope as scope_bench


def sample(packets, seconds, dt=2e-6):
    wave = d.waveform(packets)
    t = [i * dt for i in range(int(seconds / dt))]
    return [wave(x) for x in t], t


class PacketTests(unittest.TestCase):
    def test_bytes(self) -> None:
        self.assertEqual(d.idle(), [0xFF, 0x00, 0xFF])
        self.assertEqual(d.speed128(3, 28), [0x03, 0x3F, 0x9D, 0x03 ^ 0x3F ^ 0x9D])
        self.assertEqual(d.speed128(3, 0, forward=False)[2], 0x00)
        self.assertEqual(d.address_bytes(6313), [0xD8, 0xA9])           # 0x18A9: 0xC0 | 0x18, 0xA9
        self.assertEqual(d.functions_f0_f4(3, [0, 4])[1], 0x80 | 0x10 | 0x08)
        for bad in (lambda: d.speed128(3, 127), lambda: d.address_bytes(0), lambda: d.address_bytes(10240),
                    lambda: d.functions_f0_f4(3, [5])):
            with self.assertRaises(d.PacketError):
                bad()

    def test_bits_follow_s92(self) -> None:
        b = d.bits(d.idle())
        self.assertEqual(b[:14], [1] * 14)                               # preamble
        self.assertEqual(b[14], 0)                                       # start bit
        self.assertEqual(b[15:23], [1] * 8)                              # 0xFF
        self.assertEqual(b[-1], 1)                                       # end bit
        self.assertEqual(len(b), 14 + 3 * 9 + 1)

    def test_timing_follows_s91(self) -> None:
        halves = d.half_bits([d.idle()])
        self.assertEqual(halves[0], 58e-6)
        self.assertEqual(halves[28], 100e-6)                             # the start bit's first half
        # idle: 14 preamble + 8 (0xFF) + 8 (0xFF) + 1 end = 31 ones; 3 start bits + 8 (0x00) = 11 zeros
        self.assertAlmostEqual(d.stream_seconds([d.idle()]), 31 * 116e-6 + 11 * 200e-6)

    def test_waveform_halves(self) -> None:
        wave = d.waveform([d.idle()])
        self.assertEqual(wave(10e-6), 1.0)
        self.assertEqual(wave(70e-6), -1.0)
        self.assertEqual(wave(d.stream_seconds([d.idle()]) + 10e-6), 1.0)   # repeats

    def test_describe(self) -> None:
        self.assertEqual(d.describe(d.idle()), "idle")
        self.assertEqual(d.describe(d.speed128(6313, 28)), "loco 6313: forward speed 28 of 126")
        self.assertEqual(d.describe(d.speed128(3, 0, False)), "loco 3: reverse stop")
        self.assertEqual(d.describe(d.functions_f0_f4(3, [0, 2])), "loco 3: F0, F2 on")
        self.assertEqual(d.describe(d.functions_f0_f4(3)), "loco 3: F0-F4 off")


class DecoderTests(unittest.TestCase):
    def test_round_trip(self) -> None:
        packets = [d.speed128(6313, 28), d.idle(), d.functions_f0_f4(3, [0])]
        values, t = sample(packets, d.stream_seconds(packets) * 1.05)
        found = d.decode_edges(d.edges_of(values, t))
        self.assertEqual([p.data for p in found][:3], packets)
        self.assertTrue(all(p.ok for p in found))

    def test_starting_mid_bit(self) -> None:
        packets = [d.speed128(3, 10)]
        values, t = sample(packets, d.stream_seconds(packets) * 2.2)
        values, t = values[29:], t[29:]                                  # start in the middle of a half-bit
        self.assertIn(d.speed128(3, 10), [p.data for p in d.decode_edges(d.edges_of(values, t))])

    def test_a_wrong_error_byte_is_flagged(self) -> None:
        bad = [0x03, 0x3F, 0x9D, 0x00]
        values, t = sample([bad], d.stream_seconds([bad]) * 1.05)
        found = d.decode_edges(d.edges_of(values, t))
        self.assertFalse(found[0].ok)
        self.assertIn("ERROR BYTE WRONG", found[0].text())

    def test_one_rail_against_ground_is_sliced_at_its_middle(self) -> None:
        """0 to 24 V never crosses 0 V: sliced at the middle of the swing it still decodes (review of PR 92)."""
        packets = [d.speed128(6313, 28), d.idle()]
        values, t = sample(packets, d.stream_seconds(packets) * 1.05)
        shifted = [12.0 + v for v in values]                              # one rail, 0..24 V
        self.assertEqual(d.decode_edges(d.edges_of(shifted, t)), [])      # at 0 V: nothing
        found = d.decode_edges(d.edges_of(shifted, t, (min(shifted) + max(shifted)) / 2))
        self.assertEqual([p.data for p in found][:2], packets)

    def test_short_preamble_is_not_a_packet(self) -> None:
        # 9 ones then a zero: a decoder needs at least 10 (S-9.2).
        halves = []
        for bit in [1] * 9 + [0] + [1] * 8 + [0] + [0] * 8 + [0] + [1] * 8 + [1]:
            halves += [58e-6, 58e-6] if bit else [100e-6, 100e-6]
        edges, t = [], 0.0
        for h in halves:
            edges.append(t)
            t += h
        self.assertEqual(d.decode_edges(edges), [])


class ScopeDecodeTests(unittest.TestCase):
    def test_scope_reads_the_track_back(self) -> None:
        r = sc.run(scope_bench.track_wiring(), [sc.Channel("v", "track:RAIL_1", "rail")], 20e-3,
                   signal="loco 6313, forward speed 28")
        texts = [p.text() for p in r.decoded]
        self.assertIn("loco 6313: forward speed 28 of 126", texts)
        self.assertIn("idle", texts)
        self.assertTrue(sc.readout_text(r)[0].startswith("Decoded:"))

    def test_says_so_when_no_packet_reads_back(self) -> None:
        r = sc.run(scope_bench.track_wiring(), [sc.Channel("v", "track:RAIL_1", "rail")], 1e-3,
                   signal="loco 6313, forward speed 28")                 # 1 ms: shorter than one packet
        self.assertEqual(r.decoded, [])
        self.assertTrue(any("No DCC packet" in n for n in r.notes), r.notes)

    def test_signals_build(self) -> None:
        for name, packets in d.SIGNALS.items():
            if packets is not None:
                self.assertGreater(d.stream_seconds(packets), 0, name)


if __name__ == "__main__":
    unittest.main()
