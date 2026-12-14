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


class Paths(unittest.TestCase):
    def pick(self, have_cec, **settings):
        conf = dict(avr.DEFAULTS)
        conf.update(settings)
        return avr.volume_paths(conf, have_cec)

    def test_auto_uses_the_network_first_then_cec(self):
        self.assertEqual(self.pick(True), ["network", "cec"])
        self.assertEqual(self.pick(True, RECEIVER_CONTROL="none"), ["cec"])
        self.assertEqual(self.pick(False), ["network"])
        self.assertEqual(self.pick(False, RECEIVER_CONTROL="none"), [])

    def test_explicit_choice(self):
        self.assertEqual(self.pick(True, VOLUME_CONTROL="network"), ["network"])
        self.assertEqual(self.pick(True, VOLUME_CONTROL="cec"), ["cec"])
        self.assertEqual(self.pick(False, VOLUME_CONTROL="cec"), [])
        self.assertEqual(self.pick(True, VOLUME_SYNC="no"), [])


class FakeRx:
    def __init__(self, **state):
        self.sock = object()
        self.state = {"PWR": "01", "SLI": "05", **state}
        self.sent = []

    def send_now(self, cmd):
        self.sent.append(cmd)
        return self.sock is not None

    def close(self):
        self.sock = None


class FakeCec:
    la = 4

    def __init__(self):
        self.sent = []

    def send(self, dest, *payload):
        self.sent.append(payload)
        return True


class FakeRemote:
    def __init__(self):
        self.pushed = []

    def push(self, value):
        self.pushed.append(value)


class SimReceiver:
    """A receiver on HDMI-CEC: volume keys move it a step, up to its limit."""
    la = 4

    def __init__(self, level=40, limit=99, keys_unmute=True):
        self.level, self.limit, self.muted, self.keys = level, limit, False, []
        self.keys_unmute = keys_unmute

    def send(self, dest, *payload):
        if payload[0] == 0x44:
            key = payload[1]
            self.keys.append(key)
            if key in (0x41, 0x42) and self.keys_unmute:
                self.muted = False
            if key == 0x41:
                self.level = min(self.level + 1, self.limit)
            elif key == 0x42:
                self.level = max(self.level - 1, 0)
            elif key in (0x65, 0x66):
                self.muted = key == 0x65
        return True

    def ask(self, dest, reply, *payload, timeout=500):
        if payload == (0x71,):
            return bytes([self.level | (0x80 if self.muted else 0)])
        return None


class CecDrive(unittest.TestCase):
    """The phone's level wins: the Pi presses until the receiver gets there."""

    def daemon(self, rx):
        d = object.__new__(avr.Daemon)
        d.paths, d.rx, d.cec, d.debug = ["cec"], None, rx, False
        d.vmin, d.keys_unmute, d.pressed_muted = VMIN, None, False
        d.watch, d.sync, d.remote = avr.InputWatch(), avr.VolumeSync(VMIN, VMAX), FakeRemote()
        d.watch.power = d.watch.on_input = True
        d.session, d.want_level, d.give_up = True, None, 0.0
        d.level = d.muted = d.last_reported = None
        d.level_at, d.unverified, d.last_press, d.cec_wait = -1e9, 0, -1e9, 0.0
        d.best, d.stalls, d.unfinished, d.stuck_warned = None, 0, False, False
        d.drive_retry = avr.Daemon.DRIVE_RETRY_FIRST
        d.next_poll = d.fast_until = 0.0
        d.volume_failures, d.warned = 0, False
        return d

    def phone(self, d, level):
        value = avr.airplay_volume(level, VMIN, VMAX)
        d.want(d.sync.from_phone(value, avr.time.monotonic()), avr.time.monotonic())

    def drive(self, d):
        for _ in range(1000):
            if d.want_level is None:
                return
            d.last_press = d.cec_wait = -1e9        # skip the waits
            d.cec_set(avr.time.monotonic())
        self.fail("never finished")

    def test_presses_until_it_matches(self):
        rx = SimReceiver(40)
        d = self.daemon(rx)
        self.phone(d, 75)
        self.drive(d)
        self.assertEqual(rx.level, 75)
        self.assertFalse(d.unfinished)
        self.phone(d, 22)
        self.drive(d)
        self.assertEqual(rx.level, 22)

    def test_phone_at_zero_is_the_minimum_muted(self):
        for keys_unmute in (True, False):
            rx = SimReceiver(40, keys_unmute=keys_unmute)
            d = self.daemon(rx)
            self.phone(d, 0)
            self.drive(d)
            self.assertTrue(rx.muted)
            self.assertEqual(rx.level, VMIN)
            self.assertEqual(rx.keys[0], 0x65)          # Mute Function at once, not the toggle
            if keys_unmute:
                self.assertEqual(rx.keys[-1], 0x65)     # and again once it's down there
            self.assertEqual(d.keys_unmute, keys_unmute)    # learned on the way
            self.phone(d, 45)
            self.drive(d)
            self.assertFalse(rx.muted)
            self.assertEqual(rx.keys.count(0x66), 1)    # Restore Volume Function, once
            self.assertEqual(rx.level, 45)

    def test_receiver_that_unmutes_steps_down_before_muting(self):
        rx = SimReceiver(40)
        d = self.daemon(rx)
        d.keys_unmute = True                            # learned earlier
        self.phone(d, 0)
        self.drive(d)
        self.assertEqual(rx.keys, [0x42] * 20 + [0x65])
        rx.muted, rx.level = True, 50                   # muted with the remote, louder
        self.phone(d, 30)
        self.phone(d, 0)
        self.drive(d)
        self.assertEqual(rx.level, 50)                  # left muted, not stepped
        self.assertTrue(rx.muted)

    def test_stuck_receiver_keeps_the_phones_level_and_tries_again(self):
        rx = SimReceiver(40, limit=50)                  # e.g. a volume limit
        d = self.daemon(rx)
        self.phone(d, 60)
        self.drive(d)
        self.assertEqual(rx.level, 50)
        self.assertTrue(d.unfinished)
        d.cec_poll(avr.time.monotonic())                # nothing moved: try again
        self.assertEqual(d.remote.pushed, [])           # the phone's slider stays put
        self.assertEqual(d.want_level, 60)
        rx.limit = 99                                   # limit lifted
        self.drive(d)
        self.assertEqual(rx.level, 60)
        self.assertFalse(d.unfinished)

    def test_knob_after_stopping_short_moves_the_phone(self):
        rx = SimReceiver(40, limit=50)
        d = self.daemon(rx)
        self.phone(d, 60)
        self.drive(d)
        rx.level = 44                                   # someone turned the knob
        d.cec_poll(avr.time.monotonic())
        self.assertIsNone(d.want_level)
        self.assertFalse(d.unfinished)
        self.assertEqual(d.remote.pushed, [avr.airplay_volume(44, VMIN, VMAX)])


class Hybrid(unittest.TestCase):
    """The daemon's volume decisions, with the receiver connections faked."""

    def daemon(self, rx=True, cec=True, muted=False):
        d = object.__new__(avr.Daemon)     # no sockets, threads or D-Bus
        d.paths = ["network", "cec"]
        d.debug, d.want_input = False, "05"
        d.watch, d.sync = avr.InputWatch(), avr.VolumeSync(VMIN, VMAX)
        d.rx = FakeRx() if rx else None
        d.cec = FakeCec() if cec else None
        d.muted, d.want_level, d.busy_until, d.last_check = muted, None, 0.0, 0.0
        d.sync.level = 40
        d.vmin = VMIN
        d.session, d.drop_reason = True, None
        d.asked = d.last_send = 0.0
        d.asking, d.misses, d.heard, d.last_asked = None, 0, {}, None
        d.retry, d.connected_at, d.next_connect = avr.Daemon.RETRY_FIRST, 0.0, 0.0
        d.set_at, d.set_level = -1e9, None
        d.remote = FakeRemote()
        return d

    def test_network_while_connected_else_cec(self):
        d = self.daemon()
        self.assertEqual(d.path(), "network")
        d.rx.sock = None
        self.assertEqual(d.path(), "cec")
        d.rx = None
        self.assertEqual(d.path(), "cec")
        d.paths = ["network"]
        self.assertEqual(d.path(), "network")       # waits for it to reconnect
        d.paths = []
        self.assertIsNone(d.path())

    def test_level_goes_over_the_network_at_once(self):
        d = self.daemon()
        d.want(50, 0.0)
        d.network_volume(0.0)
        self.assertEqual(d.rx.sent, ["MVL32"])
        self.assertEqual(d.cec.sent, [])
        self.assertIsNone(d.want_level)

    def test_phone_at_zero_sets_the_minimum_and_mutes_over_cec(self):
        d = self.daemon()
        d.want(0, 0.0)
        d.network_volume(0.0)
        self.assertEqual(d.rx.sent, ["MVL14"])                    # VOLUME_MIN, at once
        self.assertEqual(d.cec.sent, [(0x44, 0x65), (0x45,)])     # then Mute Function
        self.assertTrue(d.muted)
        self.assertIsNone(d.want_level)

    def test_raising_the_phone_unmutes_then_sets_the_level(self):
        d = self.daemon(muted=True)
        d.want(50, 0.0)
        d.network_volume(0.0)
        self.assertEqual(d.cec.sent, [(0x44, 0x66), (0x45,)])     # Restore Volume Function
        self.assertEqual(d.rx.sent, ["MVL32"])
        self.assertFalse(d.muted)

    def test_mutes_over_the_network_without_cec(self):
        d = self.daemon(cec=False)
        d.want(0, 0.0)
        d.network_volume(0.0)
        self.assertEqual(d.rx.sent, ["MVL14", "AMT01"])
        d.want(50, 1.0)
        d.network_volume(1.0)
        self.assertEqual(d.rx.sent, ["MVL14", "AMT01", "AMT00", "MVL32"])

    def test_ignores_a_level_from_before_its_own(self):
        d = self.daemon()
        d.sync.from_phone(-24.0, 0.0)                   # phone at 32
        d.want(32, 0.0)
        d.network_volume(0.0)
        d.rx.read = lambda: [("MVL", "36")]             # 54, held back until now
        d.on_network(0.1)
        self.assertEqual(d.remote.pushed, [])
        d.rx.read = lambda: [("MVL", "20")]             # 32 confirmed
        d.on_network(0.2)
        d.rx.read = lambda: [("MVL", "24")]             # the knob, later: 36
        d.on_network(5.0)
        self.assertEqual(len(d.remote.pushed), 1)

    def test_heartbeat_keeps_a_healthy_connection(self):
        d = self.daemon()
        for t in range(2, 20, 2):
            d.network_check(float(t))
            key = d.rx.sent[-1][:3]
            d.heard[key] = t + 0.1                      # answered at once
            d.network_check(t + 1.0)
        self.assertEqual(d.rx.sent[:3], ["MVLQSTN", "PWRQSTN", "MVLQSTN"])
        self.assertIsNotNone(d.rx.sock)

    def test_drops_a_connection_that_holds_replies_back(self):
        d = self.daemon()
        d.network_check(2.0)                            # asks MVL: nothing comes
        d.network_check(3.0)
        d.network_check(4.0)                            # asks PWR: the held MVL reply comes
        d.heard["MVL"] = 4.1
        d.network_check(5.0)
        self.assertIsNone(d.rx.sock)
        self.assertEqual(d.path(), "cec")

    def test_flaky_network_backs_off(self):
        d = self.daemon()
        waits = []
        for t in range(0, 600, 100):
            d.reconnect_later(float(t))
            waits.append(d.next_connect - t)
        self.assertEqual(waits, [5, 10, 20, 40, 60, 60])
        d.connected_at = 1000.0
        d.network_check(1060.0)
        self.assertEqual(d.retry, 60)               # not trusted yet
        d.network_check(1121.0)
        self.assertEqual(d.retry, 5)                # stayed up 2 minutes

    def test_drops_a_receiver_gone_from_the_network(self):
        d = self.daemon()
        d.network_check(2.0)
        d.network_check(3.0)
        self.assertIsNotNone(d.rx.sock)                 # one miss is forgiven
        d.network_check(5.0)
        d.network_check(6.0)
        self.assertIsNone(d.rx.sock)

    def test_leaves_the_receiver_alone_on_another_input(self):
        d = self.daemon()
        d.rx.state["SLI"] = "02"
        d.want(50, 0.0)
        d.network_volume(2.0)
        self.assertEqual(d.rx.sent, ["PWRQSTN", "SLIQSTN"])       # asks, doesn't set
        self.assertEqual(d.want_level, 50)
        d.network_volume(21.0)                                    # gives up after 20 s
        self.assertIsNone(d.want_level)


class CecVolume(unittest.TestCase):
    def test_steps_toward_the_target(self):
        self.assertEqual(avr.cec_volume_step(40, False, 45), "up")
        self.assertEqual(avr.cec_volume_step(40, False, 35), "down")
        self.assertIsNone(avr.cec_volume_step(40, False, 40))

    def test_mute_and_unmute(self):
        self.assertEqual(avr.cec_volume_step(40, False, 0, 40), "mute")
        self.assertIsNone(avr.cec_volume_step(40, True, 0, 40))
        self.assertEqual(avr.cec_volume_step(40, True, 40), "unmute")  # unmute first
        self.assertEqual(avr.cec_volume_step(40, True, 45), "unmute")

    def test_phone_at_zero_is_the_minimum_muted(self):
        step = avr.cec_volume_step
        # a receiver that stays muted while the keys move: mute, then step down
        self.assertEqual(step(40, False, 0, 20, False), "mute")
        self.assertEqual(step(40, True, 0, 20, False), "down")
        self.assertIsNone(step(20, True, 0, 20, False))
        # one that unmutes (or not known yet): step down first, then mute
        self.assertEqual(step(40, False, 0, 20, True), "down")
        self.assertEqual(step(20, False, 0, 20, True), "mute")
        self.assertIsNone(step(40, True, 0, 20, True))   # muted already: leave it
        self.assertEqual(step(40, False, 0, 20, None), "mute")
        self.assertEqual(step(40, True, 0, 20, None), "down")   # and find out
        self.assertIsNone(step(15, True, 0, 20, None))   # below the minimum: fine

    def test_mute_keys_are_explicit_not_the_toggle(self):
        self.assertEqual(avr.CEC_KEYS["mute"], 0x65)      # Mute Function
        self.assertEqual(avr.CEC_KEYS["unmute"], 0x66)    # Restore Volume Function

    def test_message_layout_matches_the_kernel(self):
        self.assertEqual(avr.CEC_MSG.size, 56)
        self.assertEqual(avr.CEC_TRANSMIT, 0xC0386105)
        self.assertEqual(avr.CEC_RECEIVE, 0xC0386106)
        self.assertEqual(avr.CEC_DQEVENT, 0xC0506107)
        self.assertEqual(avr.CEC_G_PHYS_ADDR, 0x80026101)
        self.assertEqual(avr.CEC_G_LOG_ADDRS, 0x805C6103)
        self.assertEqual(avr.CEC_S_MODE, 0x40046109)


class Routing(unittest.TestCase):
    def test_on_path(self):
        self.assertTrue(avr.on_path(0x5000, 0x5000))
        self.assertFalse(avr.on_path(0x5000, 0x4000))
        self.assertFalse(avr.on_path(0x5000, 0x5100))      # a device behind a switch on our port
        self.assertTrue(avr.on_path(0x5100, 0x5000))       # our switch, selected
        self.assertFalse(avr.on_path(0x5000, 0x0000))      # the receiver's own source
        self.assertFalse(avr.on_path(avr.NO_ADDR, 0x5000))
        self.assertEqual(avr.pa_str(0x5000), "5.0.0.0")

    def test_metadata_event(self):
        self.assertEqual(avr.metadata_event(b"ssncpres"), "pres")
        self.assertEqual(avr.metadata_event(b"ssncpvol-12.0,0,0,0"), "pvol")
        self.assertIsNone(avr.metadata_event(b"coreasar"))
        self.assertIsNone(avr.metadata_event(b"-12.5"))


class Watch(unittest.TestCase):
    def playing(self, away="pause-resume"):
        w = avr.InputWatch(away)
        w.selected()
        self.assertIsNone(w.started())
        return w

    def test_switching_away_pauses_and_back_resumes(self):
        w = self.playing()
        self.assertEqual(w.route(False), "pause")
        w.stopped()                                 # the phone paused
        self.assertIsNone(w.route(False))           # to yet another input
        self.assertEqual(w.route(True), "play")
        self.assertIsNone(w.started())
        self.assertIsNone(w.route(True))

    def test_pause_only(self):
        w = self.playing("pause")
        self.assertEqual(w.route(False), "pause")
        w.stopped()
        self.assertIsNone(w.route(True))

    def test_nothing(self):
        w = self.playing("nothing")
        self.assertIsNone(w.route(False))
        self.assertIsNone(w.powered(False))

    def test_switching_away_while_paused_changes_nothing(self):
        w = self.playing()
        w.stopped()
        self.assertIsNone(w.route(False))
        self.assertIsNone(w.route(True))            # the user paused it: stay paused

    def test_play_while_away_switches_back(self):
        w = self.playing()
        w.route(False)
        w.stopped()
        self.assertEqual(w.started(), "select")     # play pressed on the phone
        w.selected()
        w.stopped()
        self.assertIsNone(w.route(False))           # paused by the user this time
        self.assertIsNone(w.route(True))

    def test_switching_straight_back_resumes(self):
        w = self.playing()
        self.assertEqual(w.route(False), "pause")
        self.assertEqual(w.route(True), "play")     # before the pause registered
        w.stopped()                                 # (the pause, arriving late)
        w.started()                                 # (and the play)
        self.assertIsNone(w.route(True))

    def test_failed_pause_never_resumes_later(self):
        w = self.playing()
        self.assertEqual(w.route(False), "pause")   # but the phone kept playing
        self.assertEqual(w.route(True), "play")     # harmless: it's playing
        w.stopped()                                 # the user pauses
        w.route(False)
        self.assertIsNone(w.route(True))

    def test_standby_pauses_without_resuming(self):
        w = self.playing()
        self.assertEqual(w.powered(False), "pause")
        w.stopped()
        self.assertIsNone(w.powered(False))
        self.assertIsNone(w.route(True))            # turned on again, on the Pi's input
        self.assertEqual(w.started(), None)

    def test_play_while_off_turns_it_on(self):
        w = avr.InputWatch()
        w.powered(False)
        self.assertEqual(w.started(), "select")

    def test_unknown_state_does_nothing(self):
        w = avr.InputWatch()
        self.assertIsNone(w.started())              # the wake hook handles new streams


class ShairportConf(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "config", "shairport-sync.conf.in")) as f:
            self.template = f.read()

    def render(self, have_cec=True, **settings):
        conf = dict(avr.DEFAULTS)
        conf.update(settings)
        return avr.render_shairport_conf(conf, self.template, "hdmi:CARD=vc4hdmi,DEV=0", have_cec)

    def test_default(self):
        text = self.render()
        self.assertIn(avr.MARKER, text)
        self.assertNotIn("$", text)
        self.assertIn('output_device = "hdmi:CARD=vc4hdmi,DEV=0";', text)
        self.assertIn("audio_backend_latency_offset_in_seconds = 0.00;", text)
        self.assertIn("active_state_timeout = 900.0;", text)
        self.assertIn('ignore_volume_control = "yes";', text)
        self.assertIn("over the network / HDMI-CEC", text)
        self.assertIn("airplay-avr-volume", text)
        self.assertNotIn("  name =", text)

    def test_wakes_on_every_stream_and_sends_events(self):
        text = self.render()
        self.assertRegex(text, r'run_this_before_play_begins = ".*/airplay-avr-wake";')
        self.assertNotIn("run_this_before_entering_active_state", text)
        self.assertIn('socket_address = "127.0.0.1";', text)
        self.assertIn(f"socket_port = {avr.EVENT_PORT};", text)
        self.assertIn('include_cover_art = "no";', text)

    def test_network_volume_without_cec(self):
        text = self.render(have_cec=False)
        self.assertIn('ignore_volume_control = "yes";', text)
        self.assertIn("over the network", text)

    def test_settings_flow_through(self):
        text = self.render(AIRPLAY_NAME="Living Room", LATENCY_OFFSET="-1.25", IDLE_MINUTES="5")
        self.assertIn('  name = "Living Room";', text)
        self.assertIn("audio_backend_latency_offset_in_seconds = -1.25;", text)
        self.assertIn("active_state_timeout = 300.0;", text)

    def test_software_volume_without_a_way_to_sync(self):
        for have_cec, settings in ((False, {"RECEIVER_CONTROL": "none"}),
                                   (True, {"VOLUME_SYNC": "no"}),
                                   (True, {"VOLUME_CONTROL": "network", "RECEIVER_CONTROL": "none"})):
            text = self.render(have_cec, **settings)
            self.assertNotIn("ignore_volume_control", text)
            self.assertNotIn("run_this_when_volume_is_set", text)

    def test_rejects_bad_values(self):
        for settings in ({"LATENCY_OFFSET": "-2"}, {"LATENCY_OFFSET": "soon"},
                         {"AIRPLAY_NAME": 'The "Den"'}, {"IDLE_MINUTES": "0"}):
            with self.assertRaises(ValueError):
                self.render(**settings)


if __name__ == "__main__":
    unittest.main()
