import math
import os
import pty
import struct
import threading
import time
import unittest

import elrs_usb
from elrs_usb import JumpDetector, Monitor, Radio, arming_flags, same_radio

THRESHOLD = elrs_usb.TRAVEL * 0.02


def count(samples, rate):
    detector = JumpDetector()
    return sum(1 for n, v in enumerate(samples) if detector.add(n / rate, v, THRESHOLD))


def sweep(rate, hertz, seconds=20):
    return [round(1500 + 500 * math.sin(2 * math.pi * hertz * n / rate)) for n in range(rate * seconds)]


class Jumps(unittest.TestCase):
    def test_smooth_movement_is_clean(self):
        for rate in (100, 250, 500, 1000):
            for hertz in (0.2, 1, 2):
                with self.subTest(rate=rate, hertz=hertz):
                    self.assertEqual(count(sweep(rate, hertz), rate), 0)

    def test_spikes_are_each_counted_once(self):
        for rate in (100, 500, 1000):
            for width in (1, 2):
                samples = sweep(rate, 0.3)
                for n in range(50, 19 * rate + 51, rate):
                    for k in range(width):
                        samples[n + k] += 60 if n % (2 * rate) else -60
                with self.subTest(rate=rate, width=width):
                    self.assertEqual(count(samples, rate), 20)

    def test_a_fast_move_that_stays_is_not_a_jump(self):
        self.assertEqual(count([1000] * 50 + [2000] * 50, 100), 0)

    def test_spring_bounce_after_letting_go_is_not_a_jump(self):
        # Real gimbals swing at 20 to 25 Hz and take up to about half a second to settle.
        for rate in (100, 250, 500, 1000):
            for held in (-500, -250, 120, 250, 500):
                for decay in (4, 12, 30, 80):
                    for phase in range(5):
                        samples = [1500 + held] * rate
                        for n in range(rate):
                            t = (n + phase / 5) / rate
                            swing = math.exp(-t * decay) * math.cos(2 * math.pi * 25 * t)
                            samples.append(round(1500 + held * swing))
                        with self.subTest(rate=rate, held=held, decay=decay, phase=phase):
                            self.assertEqual(count(samples, rate), 0)

    def test_flicking_and_letting_go_is_not_a_jump(self):
        for rate in (100, 250, 500, 1000):
            for hertz in (20, 25):
                samples = [1500] * rate
                samples += [round(1500 - 480 * (n / rate / 0.12) ** 2) for n in range(int(rate * 0.12))]
                samples += [round(1500 - 480 * math.exp(-4 * n / rate) * math.cos(2 * math.pi * hertz * n / rate))
                            for n in range(rate)]
                with self.subTest(rate=rate, hertz=hertz):
                    self.assertEqual(count(samples, rate), 0)

    def test_spikes_at_a_resting_centre_still_count(self):
        for size in (40, 100, 200):
            samples = [1500] * 500
            for n in range(50, 500, 50):
                samples[n] += size
            self.assertEqual(count(samples, 100), 9)

    def test_size(self):
        detector = JumpDetector()
        sizes = [detector.add(n / 100, v, THRESHOLD) for n, v in enumerate([1500, 1500, 1570, 1500])]
        self.assertEqual(sizes, [0, 0, 0, 70])


class RadioOnUsb(unittest.TestCase):
    @unittest.skipUnless(elrs_usb.hid, "needs hidapi")
    def test_no_radio_has_no_name(self):
        radio = Radio()
        radio.start()
        time.sleep(0.5)
        self.assertEqual(radio.model, "")

    def test_decode(self):
        report = bytes(3) + struct.pack("<8H", 0, 1024, 2048, 1024, 0, 0, 0, 0)
        self.assertEqual(Radio.decode(report)[:4], (988, 1500, 2012, 1500))
        self.assertIsNone(Radio.decode(b"short"))

    @unittest.skipUnless(elrs_usb.MAC and elrs_usb.hid, "only matters on a Mac")
    def test_mac_shares_the_radio_with_games(self):
        elrs_usb.hid.enumerate()
        self.assertTrue(Radio.can_share())

    def test_joystick_kinds(self):
        axes = bytes.fromhex("05010904a1010901a10009300931093209330935093409360937")
        old = axes + bytes.fromhex("1581257f750895088102")
        new = axes + bytes.fromhex("16e80326d007751095088102")
        buttons = bytes.fromhex("05091901290815002501750195088102c0c0")
        self.assertFalse(elrs_usb.has_fine_axes(old + buttons))
        self.assertTrue(elrs_usb.has_fine_axes(new + buttons))
        self.assertFalse(elrs_usb.has_fine_axes(b""))

    @unittest.skipUnless(elrs_usb.hid, "needs hidapi")
    def test_a_quad_that_is_not_a_joystick(self):
        radio = Radio()
        radio.start()
        self.assertEqual(radio.find_quad(0x0483, "no such quad"), "none")

    def test_same_radio(self):
        def wave(n, shift):
            return 1500 + 400 * math.sin(n / 10 + shift)
        still = [((1500,) * 8, (1500, 1500, 1500, 1000))] * 60
        # quad yaw follows the radio's channel 4, slightly late
        same = [((1500, 1500, 1000, wave(n, 0), 1500, 1500, 1500, 1500),
                 (1500, 1500, wave(n, -0.03), 1000)) for n in range(60)]
        other = [((1500,) * 8, quad) for _, quad in same]
        self.assertIsNone(same_radio(still))
        self.assertTrue(same_radio(same))
        self.assertFalse(same_radio(other))


class FakeQuad(threading.Thread):
    """Answers MSP like Betaflight does, on a real (pseudo) serial port."""

    def __init__(self, version=b"BTFL"):
        super().__init__(daemon=True)
        self.master, slave = pty.openpty()
        import tty
        tty.setraw(slave)
        self.port = os.ttyname(slave)
        self.arming, self.reads, self.lost = [], 0, False
        self.blocked, self.silent, self.menu = False, False, False
        self.ignored = None
        self.typed, self.saved, self.accepts = [], False, True
        self.version, self.joystick = (4, 5, 1), "none"

    def run(self):
        while True:
            try:
                head = os.read(self.master, 1)
                if head == b"#":
                    self.command_line()
                    continue
                while len(head) < 5:
                    head += os.read(self.master, 5 - len(head))
                size, command = head[3], head[4]
                rest = b""
                while len(rest) < size + 1:
                    rest += os.read(self.master, size + 1 - len(rest))
            except (OSError, IndexError):
                return
            if self.silent or command == self.ignored:
                continue
            reply = self.answer(command, rest[:-1])
            frame = bytes([len(reply), command]) + reply
            checksum = 0
            for byte in frame:
                checksum ^= byte
            self.reply(b"boot noise$M>" + frame + bytes([checksum]))

    def reply(self, data):
        os.write(self.master, data)

    def command_line(self):
        """Echoes and answers as Betaflight's command line does, then restarts."""
        os.write(self.master, b"\r\nEntering CLI Mode, type 'exit' to return, or 'help'\r\n\r\n# ")
        while True:
            line = b""
            while not line.endswith(b"\r"):
                typed = os.read(self.master, 1)
                os.write(self.master, b"\r\n" if typed == b"\r" else typed)
                line += typed
            self.typed.append(line[:-1].decode())
            if line in (b"save\r", b"exit\r"):
                self.saved = line == b"save\r"
                os.write(self.master, b"\r\nRebooting")
                time.sleep(0.5)
                self.blocked = False
                return
            name, value = line[4:-1].split(b" = ")
            os.write(self.master, (name + b" set to " + value if self.accepts else
                                   b"###ERROR IN set: INVALID NAME: " + name + b"###") + b"\r\n\r\n# ")

    def answer(self, command, payload):
        if command == elrs_usb.MSP_FC_VARIANT:
            return b"BTFL"
        if command == elrs_usb.MSP_FC_VERSION:
            return bytes(self.version)
        if command == elrs_usb.MSP_SET_ARMING_DISABLED:
            self.arming.append(payload[0])
            self.blocked = bool(payload[0])
            return b""
        if command == elrs_usb.MSP_ANALOG:
            return struct.pack("<BHHhH", 0, 0, 1023, 0, 0)
        if command == elrs_usb.MSP_STATUS_EX:
            # 13 fixed bytes, 2 profile bytes, 2 extra flight-mode bytes, then arming flags
            return bytes(15) + b"\x02\xff\xff" + struct.pack(
                "<BI", 29, (4 if self.lost else 1) | self.blocked << 16 | self.menu << 14) + bytes(6)
        time.sleep(0.005)
        self.reads += 1
        yaw = 1560 if self.reads % 50 == 0 else 1500
        return struct.pack("<16H", 1500, 1500, yaw, 1000, *[1800] * 12)


class BunchingQuad(FakeQuad):
    """Answers once a millisecond but only sends every 5 ms, like most newer flight controllers."""

    def __init__(self):
        super().__init__()
        self.begun, self.unsent, self.answered = time.perf_counter(), b"", 0
        threading.Thread(target=self.flush, daemon=True).start()

    def flush(self):
        while True:
            time.sleep(0.005)
            data, self.unsent = self.unsent, b""
            if data:
                os.write(self.master, data)

    def reply(self, data):
        self.unsent += data

    def answer(self, command, payload):
        if command != elrs_usb.MSP_RC:
            return super().answer(command, payload)
        # Goes by when each answer was due, because a busy computer can sleep for too long.
        self.answered = max(self.answered + 0.001, time.perf_counter() - 0.03)
        time.sleep(max(0, self.answered - time.perf_counter()))
        packet = int((self.answered - self.begun) * 500)  # a 500 Hz radio link
        return struct.pack("<16H", 1200 + packet % 600, *[1500] * 15)


class Joystick:
    def __init__(self):
        self.seen, self.closed = [], False

    def send(self, channels):
        self.seen.append((time.perf_counter(), channels[0]))

    def close(self):
        self.closed = True


class FullSpeed(unittest.TestCase):
    def test_a_quad_that_sends_in_bunches_still_gives_every_packet(self):
        quad, joystick = BunchingQuad(), Joystick()
        quad.start()
        monitor = Monitor(quad.port)
        monitor.start()
        monitor.set_joystick(joystick)
        time.sleep(5)
        self.assertEqual(monitor.state, "running", monitor.message)
        self.assertGreater(monitor.rate, 500)  # one at a time would give 200
        monitor.stopping.set()
        monitor.join(2)
        self.assertTrue(joystick.closed)
        end = joystick.seen[-1][0]
        last = [(when, value) for when, value in joystick.seen if when > end - 2]
        moves = [when for (_, before), (when, value) in zip(last, last[1:]) if value != before]
        self.assertGreater(len(moves) / 2, 350)
        if elrs_usb.MAC:
            return  # shared Macs sleep too long to time this, and the joystick is only for Windows
        waits = sorted(after - before for before, after in zip(moves, moves[1:]))
        self.assertLess(waits[len(waits) * 9 // 10], 0.0045)  # evenly, not in bunches 5 ms apart


class EndToEnd(unittest.TestCase):
    def test_reads_counts_and_blocks_arming(self):
        quad = FakeQuad()
        quad.start()
        monitor = Monitor(quad.port)
        monitor.start()
        deadline = time.monotonic() + 20  # a busy computer reads slowly
        while monitor.jumps[2] <= 2 and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertEqual(monitor.state, "running", monitor.message)
        self.assertGreater(monitor.jumps[2], 2)
        self.assertEqual([monitor.jumps[i] for i in (0, 1, 3)], [0, 0, 0])
        self.assertEqual(monitor.rssi, 100)
        self.assertFalse(monitor.lost)
        quad.lost = True
        time.sleep(0.6)
        self.assertTrue(monitor.lost)
        self.assertEqual(monitor.drops, 1)
        path = os.path.join(os.environ.get("TMPDIR", "/tmp"), "elrs-usb-test.csv")
        self.assertGreater(monitor.save(path), 100)
        monitor.stopping.set()
        monitor.join(2)
        self.assertEqual(quad.arming, [1, 0])

    def drop_usb(self, restart, menu=False):
        quad = FakeQuad()
        quad.start()
        monitor = Monitor(quad.port)
        monitor.start()
        time.sleep(0.5)
        if menu:
            quad.menu = True
            time.sleep(0.4)
            self.assertTrue(monitor.menu)
        quad.silent = True
        time.sleep(0.2)  # let a reply already being written finish before the menu closes
        quad.menu = False
        time.sleep(3)
        self.assertEqual(monitor.state, "usb_lost")
        if restart:
            quad.blocked = False
        quad.silent = False
        time.sleep(2)
        self.assertEqual(monitor.state, "running")
        self.assertEqual((monitor.usb_drops, monitor.drops), (1, 0))
        self.assertTrue(quad.blocked)
        monitor.stopping.set()
        monitor.join(2)
        self.assertFalse(quad.blocked)
        return monitor

    def test_usb_dropout_is_not_a_lost_link(self):
        monitor = self.drop_usb(restart=False)
        self.assertEqual(monitor.restarts, 0)
        self.assertEqual([row[1] for row in monitor.log if row[1]], ["usb_back"])

    def test_restart_is_recognised(self):
        monitor = self.drop_usb(restart=True)
        self.assertEqual((monitor.restarts, monitor.menu_restarts, monitor.menus), (1, 0, 0))
        path = os.path.join(os.environ.get("TMPDIR", "/tmp"), "elrs-usb-restart.csv")
        monitor.save(path)
        with open(path, encoding="utf-8") as file:
            self.assertIn("usb_back_quad_restarted", file.read())

    def test_restart_from_the_menu_is_recognised(self):
        monitor = self.drop_usb(restart=True, menu=True)
        self.assertEqual((monitor.restarts, monitor.menu_restarts, monitor.menus), (1, 1, 1))
        self.assertEqual([row[1] for row in monitor.log if row[1]],
                         ["menu_opened", "usb_back_quad_restarted"])

    def speed_up(self, accepts):
        quad = FakeQuad()
        quad.accepts = accepts
        quad.start()
        monitor = Monitor(quad.port)
        monitor.start()
        time.sleep(0.5)
        self.assertEqual(monitor.state, "running")
        monitor.to_change = elrs_usb.FASTER
        deadline = time.monotonic() + 10
        while monitor.state != "restarting" and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(monitor.state, "restarting")
        while monitor.state != "running" and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertEqual(monitor.state, "running")
        self.assertTrue(quad.blocked)  # arming is blocked again after the restart
        self.assertEqual((monitor.usb_drops, monitor.restarts), (0, 0))
        monitor.stopping.set()
        monitor.join(2)
        return quad, monitor

    def test_speeding_up_saves_one_setting(self):
        quad, monitor = self.speed_up(accepts=True)
        self.assertEqual(quad.typed, ["set serial_update_rate_hz = 1000", "save"])
        self.assertTrue(quad.saved)
        self.assertEqual(monitor.outcome, "")

    def test_nothing_is_saved_if_the_setting_is_refused(self):
        quad, monitor = self.speed_up(accepts=False)
        self.assertEqual(quad.typed, ["set serial_update_rate_hz = 1000", "exit"])
        self.assertFalse(quad.saved)
        self.assertIn("nothing was changed", monitor.outcome)

    def switch_to_joystick(self, becomes):
        """Turn the quad into a joystick, on firmware whose joystick is fine, coarse or never appears."""
        quad = FakeQuad()
        quad.version = (27, 6, 0)
        quad.start()

        def find_quad(vid, serial_number):
            switched = [line for line in quad.typed if line.startswith("set usb_hid_cdc")][-1:]
            return becomes if switched == ["set usb_hid_cdc = ON"] else "none"

        monitor = Monitor(quad.port, find_quad)
        monitor.identity = (0x0483, "ABC")
        monitor.start()
        deadline = time.monotonic() + 10
        while not monitor.could_be_joystick() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(monitor.could_be_joystick())
        monitor.to_change = elrs_usb.NATIVE
        lines = 2 if becomes == "fine" else 4
        while (len(quad.typed) < lines or monitor.state != "running" or not monitor.native
               or not monitor.outcome) and time.monotonic() < deadline + 10:
            time.sleep(0.05)
        self.assertEqual(monitor.state, "running")
        monitor.stopping.set()
        monitor.join(2)
        return quad, monitor

    def test_the_quad_becomes_a_joystick(self):
        quad, monitor = self.switch_to_joystick("fine")
        self.assertEqual(quad.typed, ["set usb_hid_cdc = ON", "save"])
        self.assertEqual(monitor.native, "fine")
        self.assertIn("now a joystick", monitor.outcome)

    def test_an_old_joystick_is_turned_off_again(self):
        quad, monitor = self.switch_to_joystick("coarse")
        self.assertEqual(quad.typed, ["set usb_hid_cdc = ON", "save", "set usb_hid_cdc = OFF", "save"])
        self.assertEqual(monitor.native, "none")
        self.assertIn("turned off again", monitor.outcome)

    def test_joystick_is_only_offered_on_new_enough_betaflight(self):
        monitor = Monitor("none")
        monitor.betaflight, monitor.state, monitor.native = True, "running", "none"
        monitor.running_since = time.perf_counter() - 3
        for version, offered in (((4, 5), False), ((25, 12), False), ((26, 12), False), ((27, 6), True), ((28, 6), True)):
            monitor.version = version
            with self.subTest(version):
                self.assertEqual(monitor.could_be_joystick(), offered)
        for native in ("fine", "coarse", "unknown", None):
            monitor.native = native
            with self.subTest(native):
                self.assertFalse(monitor.could_be_joystick())

    def test_speed_is_only_offered_when_slow_and_safe(self):
        monitor = Monitor("none")
        monitor.betaflight, monitor.state, monitor.rate = True, "running", 97
        monitor.running_since = time.perf_counter() - 3
        self.assertTrue(monitor.could_be_faster())
        for name, value in (("rate", 400), ("menus", 1), ("betaflight", False), ("state", "usb_lost")):
            before = getattr(monitor, name)
            setattr(monitor, name, value)
            with self.subTest(name):
                self.assertFalse(monitor.could_be_faster())
            setattr(monitor, name, before)

    def test_a_missing_status_reply_changes_nothing(self):
        quad = FakeQuad()
        quad.menu = quad.lost = True
        quad.start()
        monitor = Monitor(quad.port)
        monitor.start()
        time.sleep(0.5)
        self.assertTrue(monitor.menu and monitor.lost)
        quad.ignored = elrs_usb.MSP_STATUS_EX
        time.sleep(1.5)
        self.assertTrue(monitor.menu and monitor.lost)
        self.assertEqual((monitor.state, monitor.menus, monitor.drops), ("running", 1, 1))
        monitor.stopping.set()
        monitor.join(2)

    def test_short_status_reply_has_no_flags(self):
        self.assertIsNone(arming_flags(b""))
        self.assertIsNone(arming_flags(bytes(16)))


if __name__ == "__main__":
    unittest.main()
