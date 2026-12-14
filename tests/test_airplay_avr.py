"""Unit tests for bin/airplay-avr: run with  python3 -m unittest discover -s tests"""
import importlib.machinery
import importlib.util
import os
import struct
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_script():
    path = os.path.join(ROOT, "bin", "airplay-avr")
    loader = importlib.machinery.SourceFileLoader("airplay_avr", path)
    spec = importlib.util.spec_from_loader("airplay_avr", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


avr = load_script()
VMIN, VMAX = 20, 80


class VolumeMapping(unittest.TestCase):
    def test_ends_of_the_slider(self):
        self.assertEqual(avr.receiver_volume(-30.0, VMIN, VMAX), VMIN)
        self.assertEqual(avr.receiver_volume(0.0, VMIN, VMAX), VMAX)
        self.assertEqual(avr.receiver_volume(-144.0, VMIN, VMAX), 0)

    def test_round_trip_for_every_level(self):
        for level in range(VMIN, VMAX + 1):
            airplay = avr.airplay_volume(level, VMIN, VMAX)
            self.assertEqual(avr.receiver_volume(airplay, VMIN, VMAX), level)

    def test_beyond_the_range_pins_the_slider(self):
        self.assertEqual(avr.airplay_volume(VMAX + 10, VMIN, VMAX), 0.0)
        self.assertEqual(avr.airplay_volume(VMIN - 5, VMIN, VMAX), -30.0)
        self.assertEqual(avr.airplay_volume(0, VMIN, VMAX), -144.0)

    def test_phone_button_steps_are_distinct(self):
        # iOS volume buttons move AirPlay volume in 16 steps of 1.875.
        levels = [avr.receiver_volume(-30.0 + i * 1.875, VMIN, VMAX) for i in range(17)]
        self.assertEqual(len(set(levels)), 17)
        self.assertEqual(levels, sorted(levels))


class Eiscp(unittest.TestCase):
    def test_packet(self):
        p = avr.packet("MVL3E")
        self.assertEqual(p[:4], b"ISCP")
        hsize, dsize, version = struct.unpack(">IIB", p[4:13])
        self.assertEqual((hsize, version), (16, 1))
        self.assertEqual(p[16:], b"!1MVL3E\r")
        self.assertEqual(dsize, len(b"!1MVL3E\r"))

    def test_parse_splits_and_keeps_partial(self):
        data = avr.packet("MVL3E") + avr.packet("PWR01")
        msgs, rest = avr.parse(data + data[:10])
        self.assertEqual(msgs, ["!1MVL3E", "!1PWR01"])
        self.assertEqual(rest, data[:10])

    def test_parse_strips_terminators(self):
        body = b"!1SLI05\x1a\r\n"
        raw = b"ISCP" + struct.pack(">IIB3x", 16, len(body), 1) + body
        self.assertEqual(avr.parse(raw)[0], ["!1SLI05"])

    def test_parse_recovers_from_garbage(self):
        msgs, rest = avr.parse(b"junk" + avr.packet("PWR00"))
        self.assertEqual(msgs, [])
        self.assertEqual(avr.parse(rest)[0], ["!1PWR00"])

    def test_discovery_reply(self):
        info = avr.parse_ecn("!1ECNTX-NR616/60128/DX/0009b0123456")
        self.assertEqual(info, {"model": "TX-NR616", "port": "60128", "region": "DX",
                                "id": "0009B0123456"})
        self.assertIsNone(avr.parse_ecn("!1PWR01"))

    def test_level(self):
        self.assertEqual(avr.parse_level("3E"), 62)
        self.assertIsNone(avr.parse_level("N/A"))
        self.assertIsNone(avr.parse_level(None))


class Settings(unittest.TestCase):
    def test_parse(self):
        conf = avr.parse_settings(
            '# comment\nAIRPLAY_NAME="Kid\'s #1 room"\nVOLUME_MAX=70  # loud\n'
            "CEC_NAME='Den'\nBROKEN LINE\n  RECEIVER_INPUT = 05\n")
        self.assertEqual(conf["AIRPLAY_NAME"], "Kid's #1 room")
        self.assertEqual(conf["VOLUME_MAX"], "70")
        self.assertEqual(conf["CEC_NAME"], "Den")
        self.assertEqual(conf["RECEIVER_INPUT"], "05")
        self.assertNotIn("BROKEN LINE", conf)

    def test_defaults_fill_gaps(self):
        with tempfile.NamedTemporaryFile("w", suffix=".conf", delete=False) as f:
            f.write("VOLUME_MAX=70\n")
        try:
            conf = avr.load_conf(f.name)
        finally:
            os.unlink(f.name)
        self.assertEqual(conf["VOLUME_MAX"], "70")
        self.assertEqual(conf["VOLUME_MIN"], avr.DEFAULTS["VOLUME_MIN"])
        self.assertTrue(avr.flag(conf, "VOLUME_SYNC"))
        self.assertFalse(avr.flag(conf, "AUTO_STANDBY"))

    def test_set_replaces_appends_and_quotes(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "conf")
            with open(path, "w") as f:
                f.write("# keep me\nRECEIVER_HOST=\nVOLUME_MAX=60\n")
            avr.set_setting(path, "RECEIVER_HOST", "192.0.2.10")
            avr.set_setting(path, "AIRPLAY_NAME", "Living Room")
            with open(path) as f:
                text = f.read()
            self.assertIn("# keep me\n", text)
            self.assertIn("RECEIVER_HOST=192.0.2.10\n", text)
            self.assertIn('AIRPLAY_NAME="Living Room"\n', text)
            self.assertEqual(avr.parse_settings(text)["AIRPLAY_NAME"], "Living Room")
            with self.assertRaises(ValueError):
                avr.set_setting(path, "AIRPLAY_NAME", 'say "hi"')
            with self.assertRaises(ValueError):
                avr.set_setting(path, "lowercase", "x")


class Sync(unittest.TestCase):
    def setUp(self):
        self.s = avr.VolumeSync(VMIN, VMAX)

    def test_phone_change_sets_the_receiver(self):
        self.assertEqual(self.s.from_phone(-15.0, 0.0), 50)

    def test_receiver_confirming_our_level_is_not_a_knob_turn(self):
        self.s.from_phone(-15.0, 0.0)
        self.s.sent(50, 0.0)
        self.assertIsNone(self.s.from_receiver(50, 0.2))

    def test_late_confirmation_is_not_pushed_back_to_the_phone(self):
        # The bug behind the jumpy slider: quick phone presses set 36, 40, 43,
        # and the receiver's confirmation of 40 arrives after 43 was sent.
        for t, (airplay, level) in enumerate([(-22.0, 36), (-20.0, 40), (-18.5, 43)]):
            self.assertEqual(self.s.from_phone(airplay, t * 0.3), level)
            self.s.sent(level, t * 0.3)
        self.assertIsNone(self.s.from_receiver(40, 0.9))
        self.assertIsNone(self.s.from_receiver(43, 1.0))

    def test_knob_moves_the_phone(self):
        self.s.from_phone(-15.0, 0.0)
        self.assertAlmostEqual(self.s.from_receiver(52, 5.0), -14.0)
        self.assertAlmostEqual(self.s.airplay, -14.0)

    def test_phone_echo_of_a_push_is_ignored(self):
        self.s.from_phone(-15.0, 0.0)
        pushed = self.s.from_receiver(52, 5.0)
        self.assertIsNone(self.s.from_phone(pushed, 5.3))

    def test_echo_of_an_earlier_push_is_ignored_while_the_knob_keeps_turning(self):
        self.s.from_phone(-15.0, 0.0)
        first = self.s.from_receiver(52, 5.0)
        self.s.from_receiver(54, 5.1)
        self.s.from_receiver(56, 5.2)
        self.assertIsNone(self.s.from_phone(first, 5.4))   # stale echo: no fight

    def test_genuine_phone_change_right_after_a_knob_turn_acts_at_once(self):
        self.s.from_phone(-15.0, 0.0)
        self.s.from_receiver(52, 5.0)                       # phone now -14.0
        self.assertEqual(self.s.from_phone(-12.125, 5.2), 56)

    def test_echoes_expire(self):
        self.s.from_phone(-15.0, 0.0)
        pushed = self.s.from_receiver(52, 5.0)
        self.s.from_phone(-20.0, 6.0)
        self.assertEqual(self.s.from_phone(pushed, 10.0), 52)

    def test_knob_on_another_input_is_not_pushed(self):
        self.s.from_phone(-15.0, 0.0)
        self.assertIsNone(self.s.from_receiver(30, 1.0, ours=False))
        self.assertEqual(self.s.level, 30)

    def test_knob_past_the_top_pushes_once(self):
        self.s.from_phone(-1.0, 0.0)
        self.assertEqual(self.s.from_receiver(82, 1.0), 0.0)
        self.assertIsNone(self.s.from_receiver(84, 1.1))
        self.assertIsNone(self.s.from_receiver(86, 1.2))

    def test_resync(self):
        self.assertIsNone(self.s.resync())
        self.s.from_phone(-15.0, 0.0)
        self.assertEqual(self.s.resync(), 50)


class ShairportConf(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "config", "shairport-sync.conf.in")) as f:
            self.template = f.read()

    def render(self, **settings):
        conf = dict(avr.DEFAULTS)
        conf.update(settings)
        return avr.render_shairport_conf(conf, self.template, "hdmi:CARD=vc4hdmi,DEV=0")

    def test_default(self):
        text = self.render()
        self.assertIn(avr.MARKER, text)
        self.assertNotIn("$", text)
        self.assertIn('output_device = "hdmi:CARD=vc4hdmi,DEV=0";', text)
        self.assertIn("audio_backend_latency_offset_in_seconds = 0.00;", text)
        self.assertIn("active_state_timeout = 900.0;", text)
        self.assertIn('ignore_volume_control = "yes";', text)
        self.assertIn("airplay-avr-volume", text)
        self.assertNotIn("  name =", text)

    def test_settings_flow_through(self):
        text = self.render(AIRPLAY_NAME="Living Room", LATENCY_OFFSET="-1.25", IDLE_MINUTES="5")
        self.assertIn('  name = "Living Room";', text)
        self.assertIn("audio_backend_latency_offset_in_seconds = -1.25;", text)
        self.assertIn("active_state_timeout = 300.0;", text)

    def test_software_volume_without_network_control(self):
        for settings in ({"RECEIVER_CONTROL": "none"}, {"VOLUME_SYNC": "no"}):
            text = self.render(**settings)
            self.assertNotIn("ignore_volume_control", text)
            self.assertNotIn("run_this_when_volume_is_set", text)

    def test_rejects_bad_values(self):
        for settings in ({"LATENCY_OFFSET": "-2"}, {"LATENCY_OFFSET": "soon"},
                         {"AIRPLAY_NAME": 'The "Den"'}, {"IDLE_MINUTES": "0"}):
            with self.assertRaises(ValueError):
                self.render(**settings)


if __name__ == "__main__":
    unittest.main()
