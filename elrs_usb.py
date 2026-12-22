"""ELRS USB: see the stick positions your quad really receives over ExpressLRS.

Plug a Betaflight quad into USB, turn the radio on, and this shows every stick
live, counts false jumps, and can pass the sticks to a simulator through vJoy.
"""
import array
import csv
import ctypes
import errno
import math
import os
import queue
import random
import struct
import sys
import threading
import time
import tkinter as tk
import webbrowser
from collections import deque
from tkinter import filedialog, messagebox, ttk

import serial
from serial.tools import list_ports

try:
    if sys.platform.startswith("linux"):
        import hidraw as hid  # the plain "hid" backend would take the radio away from games
    else:
        import hid
except ImportError:
    hid = None  # everything works without it except naming the radio

VERSION = "1.6.0"
WINDOWS, MAC = sys.platform == "win32", sys.platform == "darwin"
STICKS = ("Roll", "Pitch", "Yaw", "Throttle")  # the order Betaflight reports
LOW, HIGH = 988, 2012  # full stick travel in microseconds
TRAVEL = HIGH - LOW
CENTRE = 1500
NO_JUMPS = (0,) * len(STICKS)
FASTER = "serial_update_rate_hz", "1000"  # how often Betaflight looks at USB; it starts out at 100
NATIVE, NOT_NATIVE = ("usb_hid_cdc", "ON"), ("usb_hid_cdc", "OFF")  # the quad is a USB joystick itself

MSP_FC_VARIANT, MSP_FC_VERSION, MSP_SET_ARMING_DISABLED = 2, 3, 99
MSP_RC, MSP_ANALOG, MSP_STATUS_EX = 105, 110, 150
RX_LOST_FLAGS = 0b110  # Betaflight "FAILSAFE" and "RX_FAILSAFE" arming flags
MENU_FLAG = 1 << 14  # the on-screen menu is open, and the sticks are working it
MSP_BLOCK_FLAG = 1 << 16  # set by MSP_SET_ARMING_DISABLED, forgotten when the quad restarts
# Betaflight's own joystick used to have 255 steps and about 60 to 125 updates a second. Pull request
# 16228 gives it 1000 of each. It was written for 2027.6, so earlier versions are never offered it, and
# the joystick itself is checked after switching, because an early 2027.6 may not have it either.
FINE_JOYSTICK_SINCE = (27, 6)
FLIGHT_CONTROLLER_VIDS = {0x0483, 0x2E3C, 0x28E9, 0x314B}  # ST, Artery, GD, APM

DEMO = "Demo (no quad needed)"
DOWNLOADS = "https://github.com/bolagnaise/elrs-usb/releases/latest"


# ---------------------------------------------------------------- the quad

def msp_request(command, payload=b""):
    body = bytes([len(payload), command]) + payload
    checksum = 0
    for byte in body:
        checksum ^= byte
    return b"$M<" + body + bytes([checksum])


class Quad:
    """A flight controller on USB, spoken to with MSP v1."""

    def __init__(self, port):
        self.serial = serial.Serial(port, 115200, timeout=0.3, write_timeout=1,
                                    exclusive=None if WINDOWS else True)
        self.partial = b""

    def ask(self, command, payload=b""):
        """Return the reply's payload, or None if there was no valid reply."""
        self.partial = b""
        self.serial.reset_input_buffer()
        self.serial.write(msp_request(command, payload))
        deadline = time.perf_counter() + 0.5
        while time.perf_counter() < deadline:
            if self.serial.read(1) != b"$":
                continue
            head = self.serial.read(4)
            if len(head) < 4 or head[:1] != b"M":
                continue
            size, replied = head[2], head[3]
            rest = self.serial.read(size + 1)
            if len(rest) < size + 1:
                continue
            checksum = size ^ replied
            for byte in rest[:-1]:
                checksum ^= byte
            if checksum != rest[-1] or replied != command:
                continue
            return rest[:-1] if head[1:2] == b">" else None
        return None

    def send(self, commands):
        """Ask for several things without waiting. The answers come from receive()."""
        self.serial.write(b"".join(msp_request(command) for command in commands))

    def receive(self):
        """Wait for answers, then return all that have arrived as (command, payload) pairs."""
        data = self.serial.read(1)
        if data:
            time.sleep(0.001)  # the quad sends answers in bunches, so let the whole bunch arrive
            data += self.serial.read(self.serial.in_waiting)
        self.partial += data
        answers = []
        while True:
            start = self.partial.find(b"$M")
            if start < 0:
                self.partial = self.partial[-1:]
                return answers
            self.partial = self.partial[start:]
            if len(self.partial) < 6 or len(self.partial) < self.partial[3] + 6:
                return answers
            size, command = self.partial[3], self.partial[4]
            frame = self.partial[:size + 6]
            checksum = 0
            for byte in frame[3:-1]:
                checksum ^= byte
            if checksum != frame[-1]:
                self.partial = self.partial[2:]
                continue
            self.partial = self.partial[size + 6:]
            answers.append((command, frame[5:-1] if frame[2:3] == b">" else None))

    def command_line(self, text, until):
        """Type into Betaflight's command line and return its answer up to one of the endings."""
        self.serial.write(text)
        answer, deadline = b"", time.perf_counter() + 3
        while time.perf_counter() < deadline and not any(end in answer for end in until):
            answer += self.serial.read(max(1, self.serial.in_waiting))
        return answer

    def change_setting(self, name, value):
        """Save one Betaflight setting and restart the quad. Returns whether it was saved, or
        None if the command line didn't open, in which case nothing has happened."""
        prompt = b"\n# "
        self.serial.reset_input_buffer()
        if prompt not in self.command_line(b"#", [prompt]):  # it stays shut on an armed quad
            return None
        answer = self.command_line(f"set {name} = {value}\r".encode(), [prompt])
        accepted = f"{name} set to {value}".encode() in answer
        try:
            # Leaving without saving also restarts the quad.
            self.command_line(b"save\r" if accepted else b"exit\r", [b"Rebooting"])
        except (serial.SerialException, OSError):
            pass  # it restarted before we had read everything
        return accepted

    def close(self):
        self.serial.close()


class DemoQuad:
    """Pretends to be a quad whose yaw jumps and whose link drops now and then."""

    def __init__(self):
        self.start, self.asked = time.perf_counter(), deque()

    def send(self, commands):
        self.asked.extend(commands)

    def receive(self):
        command = self.asked.popleft()
        return [(command, self.ask(command))]

    def ask(self, command, payload=b""):
        t = time.perf_counter() - self.start
        lost = t % 30 > 28.5
        if command == MSP_FC_VARIANT:
            return b"BTFL"
        if command == MSP_SET_ARMING_DISABLED:
            return b""
        if command == MSP_ANALOG:
            return struct.pack("<BHHhH", 0, 0, 0 if lost else 1000, 0, 0)
        if command == MSP_STATUS_EX:
            return bytes(16) + struct.pack("<BI", 29, 4 if lost else 0)
        time.sleep(0.01)
        if lost:
            values = [1500, 1500, 1500, 885]
        else:
            values = [1500 + 480 * math.sin(t * (0.9 + i / 5) + i) for i in range(4)]
            if random.random() < 0.01:
                values[2] += random.choice((-1, 1)) * random.uniform(30, 80)
        return struct.pack("<8H", *(int(v) for v in values), 1000, 1500, 2000, 1000)

    def close(self):
        pass


def arming_flags(status):
    """Betaflight's reasons for not arming, from an MSP_STATUS_EX reply, or None."""
    if not status or len(status) < 16:
        return None
    flags_at = 16 + (status[15] & 0x0F) + 1
    if len(status) < flags_at + 4:
        return None
    return struct.unpack_from("<I", status, flags_at)[0]


# ---------------------------------------------------------- finding jumps

class JumpDetector:
    """Finds readings that leap away and come straight back.

    A hand can't move a stick out and back within 35 ms, so that is noise. A
    real movement, however fast, carries on past the readings on either side.

    A stick's spring can, though: let go of it and it swings around the centre
    at 20 to 25 Hz, fading over about half a second. Those swings are not counted.
    """

    WINDOW = 0.035
    BOUNCE = 1.2  # how long to allow for the swinging after a release
    FADE = 2.5  # the swinging allowed for shrinks by exp(-FADE * seconds)

    def __init__(self):
        self.reset()

    def reset(self):
        self.history = deque(maxlen=200)
        self.recent = deque()  # (when, distance from centre) for the last 70 ms
        self.released, self.bounce_size, self.held_at = -math.inf, 0, 0
        self.before_release = -math.inf, 0, 0

    def watch_for_release(self, when, value, threshold):
        """Notice a stick that was out to one side snapping back past centre."""
        now = value - CENTRE
        while self.recent and when - self.recent[0][0] > 0.07:
            self.recent.popleft()
        if when - self.released < 0.022 and now / self.held_at > 0.85:
            # Straight back to where it was, so that was a jump and not a release.
            self.released, self.bounce_size, self.held_at = self.before_release
        furthest = max((offset for _, offset in self.recent), key=abs, default=0)
        if abs(furthest) >= threshold * 2 and now / furthest <= -0.1:
            # Out for 15 ms or more means a hand put it there. A jump is shorter.
            out = [(then, offset) for then, offset in self.recent if offset / furthest >= 0.5]
            if (out[-1][0] - out[0][0] >= 0.015 and when - out[-1][0] <= 0.035
                    and out[-1][0] > self.released and abs(furthest) > self.bounce_limit(when)):
                self.before_release = self.released, self.bounce_size, self.held_at
                just_before = max((offset for then, offset in out if out[-1][0] - then < 0.012), key=abs)
                self.released, self.bounce_size, self.held_at = when, abs(furthest), just_before
        self.recent.append((when, now))

    def bounce_limit(self, when):
        """How far from centre the spring could still be swinging the stick."""
        since = when - self.released
        return self.bounce_size * math.exp(-self.FADE * since) if since < self.BOUNCE else 0

    def is_bounce(self, when, values):
        limit = self.bounce_limit(when - self.WINDOW)
        return all(abs(v - CENTRE) <= limit for v in values)

    def was_heading_there(self, then, arrived, threshold):
        """Was the stick already moving fast enough to get there by itself?"""
        before = [(t, v) for t, v in self.history if t <= then + 1e-9]
        earlier = next(((t, v) for t, v in reversed(before) if then - t >= 0.004), None)
        if not earlier or then - earlier[0] > self.WINDOW:
            return False
        after = next(t for t, _ in self.history if t > then + 1e-9)
        slope = (before[-1][1] - earlier[1]) / (then - earlier[0])
        expected = before[-1][1] + slope * (after - then)
        leap = arrived - before[-1][1]
        return slope * leap > 0 and abs(leap) < abs(expected - before[-1][1]) + threshold

    def add(self, when, value, threshold):
        """Return the size of a jump that has just ended, or 0."""
        self.watch_for_release(when, value, threshold)
        size = 0
        between = []
        for then, before in reversed(self.history):
            if when - then > self.WINDOW:
                break
            if between:
                rose = min(between) - max(before, value)
                fell = min(before, value) - max(between)
                if max(rose, fell) >= threshold:
                    if self.is_bounce(when, [value, *between]) or self.was_heading_there(
                            then, between[-1], threshold):
                        break
                    size = max(abs(v - (before + value) / 2) for v in between)
                    break
            if abs(before - value) < threshold:
                break  # still beside the current value, so nothing has leapt away
            between.append(before)
        if size:
            self.history.clear()  # count each jump once
        self.history.append((when, value))
        return size


# ------------------------------------------------------ the radio, on USB

class Radio(threading.Thread):
    """Finds an EdgeTX or OpenTX radio plugged in as a USB joystick."""

    VID, PID = 0x1209, 0x4F54  # shared by every EdgeTX radio; the name tells them apart

    def __init__(self):
        super().__init__(daemon=True)
        self.model, self.channels = "", None
        self.questions = queue.Queue()

    def find_quad(self, vid, serial_number):
        """Is this quad a USB joystick itself? "fine", "coarse", "none", or "unknown".

        Asked from other threads but answered on this one, because a Mac only
        notices new devices on the thread that looked first.
        """
        if not hid:
            return "unknown"
        answer = queue.Queue()
        self.questions.put((vid, serial_number, answer))
        try:
            return answer.get(timeout=5)
        except queue.Empty:
            return "unknown"

    def answer_questions(self, wait=0.0):
        try:
            vid, serial_number, answer = self.questions.get(wait > 0, wait or None)
        except queue.Empty:
            return
        try:
            paths = [found["path"] for found in hid.enumerate(vid, 0)
                     if (found["serial_number"] or "").casefold() == serial_number.casefold()]
            answer.put(("fine" if has_fine_axes(self.descriptor(paths[0])) else "coarse") if paths else "none")
        except (OSError, ValueError):
            answer.put("unknown")

    @classmethod
    def descriptor(cls, path):
        """The joystick's own description of its axes."""
        if sys.platform.startswith("linux"):  # anyone may read it here, without opening the joystick
            with open(f"/sys/class/hidraw/{os.path.basename(os.fsdecode(path))}/device/report_descriptor",
                      "rb") as file:
                return file.read()
        if not cls.can_share():
            raise OSError("opening it would take it away from games")
        device = hid.device()
        try:
            device.open_path(path)
            return bytes(device.get_report_descriptor())
        finally:
            device.close()

    def run(self):
        while hid:
            device = None
            try:
                found = next(iter(hid.enumerate(self.VID, self.PID)), None)
                self.model = ((found["product_string"] or "EdgeTX radio").strip().removesuffix(" Joystick")
                              if found else "")
                if found and self.can_share():
                    device = hid.device()
                    device.open_path(found["path"])
                    while True:
                        self.answer_questions()
                        report = device.read(64, 1000)
                        if report:
                            self.channels = self.decode(bytes(report))
            except (OSError, ValueError):
                pass  # unplugged, not ready yet, or we may only see its name
            finally:
                if device:
                    device.close()
            self.channels = None
            self.answer_questions(wait=1)

    @staticmethod
    def can_share():
        """On a Mac, make sure that reading the radio doesn't take it away from a simulator."""
        if not MAC:
            return True
        try:
            library = ctypes.CDLL(hid.__file__)
            library.hid_darwin_set_open_exclusive(0)
            return library.hid_darwin_get_open_exclusive() == 0
        except (OSError, AttributeError):
            return False

    @staticmethod
    def decode(report):
        """Three bytes of buttons, then eight channels from 0 to 2048."""
        if len(report) < 19:
            return None
        return tuple(LOW + raw / 2 for raw in struct.unpack_from("<8H", report, 3))


def has_fine_axes(descriptor):
    """Does a USB joystick describe axes with more than 8 bits?"""
    at, page, size = 0, 0, 0
    while at < len(descriptor):
        kind, length = descriptor[at] & 0xFC, (0, 1, 2, 4)[descriptor[at] & 3]
        value = int.from_bytes(descriptor[at + 1:at + 1 + length], "little")
        if kind == 0x04:
            page = value
        elif kind == 0x74:
            size = value
        elif kind == 0x80 and page == 1 and size > 8:  # an input made of generic desktop axes
            return True
        at += 1 + length
    return False


def same_radio(history):
    """Is the radio on USB the one the quad hears?

    history holds (radio channels, quad sticks) pairs taken at the same moments.
    True or False once a stick has moved enough to tell, otherwise None.
    """
    answers = []
    for i in range(len(STICKS)):
        stick = [quad[i] for _, quad in history]
        if len(stick) < 20 or max(stick) - min(stick) < TRAVEL * 0.3:
            continue
        error = min(sum(abs(radio[c] - quad[i]) for radio, quad in history) / len(stick)
                    for c in range(8))
        answers.append(error < TRAVEL * 0.05)
    return any(answers) if answers else None


# ------------------------------------------------------ joystick for sims

class VJoyMissing(RuntimeError):
    pass


class VJoy:
    """Virtual joystick 1 of the separately installed vJoy driver."""

    # Where each channel goes in vJoy's JOYSTICK_POSITION, counted in 32-bit numbers:
    # roll X, pitch Y, yaw Rx, throttle Z, then AUX1-4 on Ry, Rz and the sliders.
    AXES = (4, 5, 7, 6, 8, 9, 10, 11)
    HATS = (20, 21, 22, 23)

    def __init__(self):
        folder = os.path.join(os.environ.get("ProgramW6432", r"C:\Program Files"), "vJoy")
        names = [os.path.join(folder, "x64", "vJoyInterface.dll"),
                 os.path.join(folder, "vJoyInterface.dll")]
        path = next((name for name in names if os.path.exists(name)), None)
        if not path:
            raise VJoyMissing("The vJoy driver isn't installed.")
        self.dll = ctypes.CDLL(path)
        if not self.dll.vJoyEnabled():
            raise RuntimeError("vJoy is turned off.")
        if not self.dll.AcquireVJD(1):
            raise RuntimeError("another program is using vJoy.")
        self.position = (ctypes.c_int32 * 64)(1)  # starts with the device number; the rest is spare
        for hat in self.HATS:
            self.position[hat] = -1  # not pressed
        for axis in self.AXES:
            self.position[axis] = 16384
        self.last, self.repeat_at = None, 0.0

    def send(self, channels):
        """Move every axis in one update, so a game never sees half of a new position."""
        channels, now = tuple(channels[:len(self.AXES)]), time.monotonic()
        if channels == self.last and now < self.repeat_at:
            return
        # Repeat it now and then, so a game opened later sees where the sticks are.
        self.last, self.repeat_at = channels, now + 0.5
        for axis, value in zip(self.AXES, channels):
            self.position[axis] = 1 + round(min(1.0, max(0.0, (value - LOW) / TRAVEL)) * 32767)
        self.dll.UpdateVJD(1, ctypes.byref(self.position))

    def close(self):
        self.dll.RelinquishVJD(1)


class SmoothFeed(threading.Thread):
    """Passes readings to a joystick evenly, though the quad sends them in bunches."""

    def __init__(self, joystick):
        super().__init__(daemon=True)
        self.joystick, self.stopping = joystick, threading.Event()
        self.lock, self.waiting, self.arrived = threading.Lock(), deque(), 0.0
        self.start()

    def feed(self, readings):
        """Spread these over the time until the next bunch is due."""
        now = time.perf_counter()
        with self.lock:
            until_next = min(0.02, now - self.arrived)
            self.arrived = now
            late = [channels for _, channels in self.waiting][-len(readings):]
            readings = late + list(readings)
            self.waiting = deque((now + until_next * n / len(readings), channels)
                                 for n, channels in enumerate(readings))

    def run(self):
        while not self.stopping.is_set():
            with self.lock:
                due = self.waiting[0][0] if self.waiting else math.inf
                channels = self.waiting.popleft()[1] if due <= time.perf_counter() else None
            if channels:
                self.joystick.send(channels)
            else:
                time.sleep(max(0.0, min(0.001, due - time.perf_counter())))

    def close(self):
        self.stopping.set()
        self.join()
        self.joystick.close()


# ------------------------------------------------- reading in the background

class UsbLost(Exception):
    """The quad was connected, then went away."""


class Restarting(Exception):
    """We have just told the quad to restart."""


class Monitor(threading.Thread):
    """Polls the quad as fast as it answers and keeps the results."""

    COLUMNS, SECONDS = 400, 10

    def __init__(self, port, find_quad=None):
        super().__init__(daemon=True)
        self.port = port
        self.identity = next((self.identify(p) for p in list_ports.comports() if p.device == port), None)
        self.find_quad = find_quad
        self.version = (0, 0)
        self.native = None  # what find_quad says, or None while we don't know yet
        self.start_time = 0.0
        self.lock = threading.Lock()
        self.stopping = threading.Event()
        self.to_change = None  # a setting to change, as (name, value)
        self.outcome = ""  # something to tell the user about a change
        self.betaflight, self.running_since = False, math.inf
        self.threshold = TRAVEL * 0.02
        self.joystick = None
        self.state, self.message = "connecting", "Connecting…"
        self.lost, self.rssi, self.rate = False, 0, 0
        self.menu, self.menu_seen = False, -math.inf
        self.arming_blocked = False
        self.channels = []
        self.clear()

    def clear(self):
        with self.lock:
            self.detectors = [JumpDetector() for _ in STICKS]
            self.jumps, self.largest = [0] * 4, [0.0] * 4
            self.seen_low, self.seen_high = [9999] * 4, [0] * 4
            self.drops = self.usb_drops = self.restarts = 0
            self.menus = self.menu_restarts = 0
            self.watched = 0.0
            self.log = deque(maxlen=1_000_000)  # over 15 minutes at full speed
            # each column: [slot number, "", "link" or "usb" if lost, [low, high, jumped] per stick]
            self.columns = deque(maxlen=self.COLUMNS)

    def run(self):
        self.start_time = time.perf_counter()
        quad = None
        try:
            quad = self.open(self.port)
            self.betaflight = quad.ask(MSP_FC_VARIANT) == b"BTFL"
            self.version = tuple((quad.ask(MSP_FC_VERSION) or b"\0\0")[:2])
            self.block_arming(quad)
            self.look_for_joystick()
            while True:
                self.state = "running"
                self.running_since = time.perf_counter()
                try:
                    self.poll(quad)
                    break
                except Restarting as restart:
                    quad = self.reconnect(quad, planned=True)
                    if not quad:
                        break
                    self.look_for_joystick(just_switched=restart.args == (NATIVE,))
                except (serial.SerialException, OSError, UsbLost):
                    quad = self.reconnect(quad)
                    if not quad:
                        break
            self.state, self.message = "stopped", "Disconnected"
        except (serial.SerialException, OSError) as error:
            self.state, self.message = "error", self.explain(error)
        except RuntimeError as error:
            self.state, self.message = "error", str(error)
        finally:
            if quad:
                try:
                    if self.arming_blocked:
                        quad.ask(MSP_SET_ARMING_DISABLED, b"\x00\x00")
                except (serial.SerialException, OSError):
                    pass
                self.close_quietly(quad)
            self.set_joystick(None)

    @staticmethod
    def identify(port):
        """The serial number stays the same when the quad becomes a joystick, but the product number doesn't."""
        return (port.vid, port.serial_number) if port.serial_number else (port.vid, port.pid, None)

    @staticmethod
    def explain(error):
        text = str(error)
        if error.errno == errno.EACCES and not WINDOWS:
            return "Linux won't let you use this port yet. See \"Linux\" in the README."
        if (error.errno in (errno.EBUSY, errno.EACCES) or "exclusively lock" in text
                or "PermissionError" in text or "Access is denied" in text):
            return "Another program is using this port. Close Betaflight Configurator."
        return "The USB port couldn't be opened."

    @staticmethod
    def open(port):
        if port == DEMO:
            return DemoQuad()
        quad = Quad(port)
        try:
            if quad.ask(MSP_FC_VARIANT) is None and quad.ask(MSP_FC_VARIANT) is None:
                raise RuntimeError("No flight controller answered on this port. "
                                   "Close Betaflight Configurator and try again.")
        except BaseException:
            Monitor.close_quietly(quad)
            raise
        return quad

    @staticmethod
    def close_quietly(quad):
        try:
            quad.close()
        except (serial.SerialException, OSError):
            pass

    def block_arming(self, quad):
        """Stop the arm switch from arming the quad while it is on the desk."""
        self.arming_blocked = quad.ask(MSP_SET_ARMING_DISABLED, b"\x01\x00") is not None

    def can_change_settings(self):
        """Saving would also save anything the sticks changed in the menu."""
        return (self.betaflight and self.port != DEMO and self.state == "running"
                and time.perf_counter() - self.running_since > 2 and not self.menus and not self.to_change)

    def could_be_faster(self):
        """Is the quad answering at Betaflight's slow default?"""
        return self.can_change_settings() and 0 < self.rate < 150

    def could_be_joystick(self):
        """Could the quad be a good USB joystick by itself, without vJoy?"""
        return self.can_change_settings() and self.version >= FINE_JOYSTICK_SINCE and self.native == "none"

    def look_for_joystick(self, just_switched=False):
        """Find out, in the background, whether the quad is a USB joystick itself."""
        self.native = None
        if not self.find_quad or not self.identity or len(self.identity) != 2:
            self.native = "unknown"
            return

        def look():
            deadline = time.perf_counter() + 20  # a computer can take a while over a new device
            answer = self.find_quad(*self.identity)
            while (just_switched and answer in ("none", "unknown") and time.perf_counter() < deadline
                   and not self.stopping.wait(0.5)):
                answer = self.find_quad(*self.identity)
            if just_switched and not self.stopping.is_set():
                if answer == "fine":
                    self.outcome = ("Your quad is now a joystick. Choose it in your sim and calibrate it. Keep "
                                    "ELRS USB open, so your arm switch can't arm the quad.")
                else:
                    self.outcome = "This Betaflight doesn't have the better joystick yet, so it was turned off again."
                    self.to_change = NOT_NATIVE
            self.native = answer

        threading.Thread(target=look, daemon=True).start()

    def change_setting(self, quad):
        """Save the wanted setting, which restarts the quad."""
        change, self.to_change = self.to_change, None
        time.sleep(0.3)  # let it finish answering what we have already asked
        saved = quad.change_setting(*change)
        if not saved:
            self.outcome = (f"The quad didn't accept {change[0]} = {change[1]}, so nothing was changed." if
                            change != NOT_NATIVE else "The joystick couldn't be turned off again. In Betaflight's "
                            "CLI, enter: set usb_hid_cdc = OFF, then save.")
        if saved is not None:
            raise Restarting(change if saved else None)

    def reconnect(self, quad, planned=False):
        """Wait for the quad to come back on USB. Returns None if told to stop."""
        lost_at = time.perf_counter()
        self.state, self.rate, self.menu = "restarting" if planned else "usb_lost", 0, False
        self.usb_drops += not planned
        with self.lock:
            if self.joystick:
                self.joystick.feed([(CENTRE, CENTRE, CENTRE, LOW)])  # don't leave a sim turning
        self.close_quietly(quad)
        if planned:
            self.stopping.wait(1)  # don't catch it just before it goes
        while not self.stopping.wait(0.25):
            ports = [self.port] + [p.device for p in list_ports.comports()  # it may be renumbered
                                   if self.identity and p.device != self.port
                                   and self.identify(p) == self.identity]
            for port in ports:
                quad = None
                try:
                    quad = self.open(port)
                    flags = arming_flags(quad.ask(MSP_STATUS_EX))
                    # The arming block lives in the quad's memory, so if it is gone the quad restarted.
                    restarted = self.arming_blocked and flags is not None and not flags & MSP_BLOCK_FLAG
                    self.block_arming(quad)
                except (serial.SerialException, OSError, RuntimeError):
                    if quad:
                        self.close_quietly(quad)
                    continue
                self.port = port
                self.restarts += restarted and not planned
                self.menu_restarts += restarted and not planned and lost_at - self.menu_seen < 5
                with self.lock:
                    self.mark_usb_gap(lost_at, restarted)
                return quad
        return None

    def mark_usb_gap(self, lost_at, restarted):
        """Show the time without USB on the graph and in the log."""
        now = time.perf_counter()
        first, last = (int((t - self.start_time) * self.COLUMNS / self.SECONDS) for t in (lost_at, now))
        for slot in range(max(first + 1, last - self.COLUMNS), last + 1):
            self.columns.append([slot, "usb", None])
        self.log_event("usb_back_quad_restarted" if restarted else "usb_back")
        for detector in self.detectors:
            detector.reset()

    def log_event(self, name):
        self.log.append((time.perf_counter() - self.start_time, name,
                         self.lost, self.rssi, (), NO_JUMPS))

    def poll(self, quad):
        """Keep several requests waiting at the quad.

        Many flight controllers only send over USB every 5 ms. Asking for one
        reading at a time would get one per send, so 200 a second at the most.
        """
        previous = time.perf_counter()
        next_status, recent, silences = 0.0, deque(), 0
        waiting = after_status = 0  # readings asked for in all, and since the last status request
        while not self.stopping.is_set():
            if self.to_change:
                self.change_setting(quad)
                waiting = 0
            requests = []
            if time.perf_counter() >= next_status:
                next_status = time.perf_counter() + 0.2
                requests, after_status = [MSP_STATUS_EX, MSP_ANALOG], 0
            more = max(0, min(24, max(4, self.rate // 40)) - waiting)
            waiting += more
            after_status += more
            requests += [MSP_RC] * more
            if requests:
                quad.send(requests)
            answers = quad.receive()
            if not answers:
                silences, waiting = silences + 1, 0
                if silences >= 3:
                    raise UsbLost
                continue
            silences, readings = 0, []
            for command, payload in answers:
                if command == MSP_RC:
                    waiting = max(0, waiting - 1)
                    if payload and len(payload) >= 8:
                        readings.append(array.array("H", payload[:len(payload) // 2 * 2]))
                elif command == MSP_STATUS_EX:
                    waiting = min(waiting, after_status)  # any older request got lost
                    self.read_status(payload)
                elif command == MSP_ANALOG and payload and len(payload) >= 5:
                    self.rssi = struct.unpack_from("<H", payload, 3)[0] * 100 // 1023
            if not readings:
                continue
            now = time.perf_counter()
            gap = (now - previous) / len(readings)  # they were taken evenly since the last bunch
            recent.append((now, len(readings)))
            while recent[0][0] < now - 1:
                recent.popleft()
            self.rate = sum(count for _, count in recent)
            with self.lock:
                for n, channels in enumerate(readings, 1):
                    self.record(previous + gap * n - self.start_time, gap, channels)
                if self.joystick:
                    self.joystick.feed(readings)
            previous = now

    def read_status(self, payload):
        flags = arming_flags(payload)
        if flags is None:
            return  # no answer says nothing about the link or the menu
        lost, menu = bool(flags & RX_LOST_FLAGS), bool(flags & MENU_FLAG)
        if menu:
            self.menu_seen = time.perf_counter()
        if menu != self.menu:
            self.menus += menu
            with self.lock:
                self.log_event("menu_opened" if menu else "menu_closed")
        self.menu = menu
        self.drops += lost and not self.lost
        self.lost = lost

    def record(self, when, gap, channels):
        self.channels = channels
        slot = int(when * self.COLUMNS / self.SECONDS)
        if not self.columns or self.columns[-1][0] != slot:
            self.columns.append([slot, "", [[v, v, False] for v in channels[:4]]])
        column = self.columns[-1]
        if column[2] is None:
            column[2] = [[v, v, False] for v in channels[:4]]
        column[1] = "link" if self.lost else column[1]
        found = []
        if not self.lost:
            self.watched += gap
        for i, value in enumerate(channels[:4]):
            cell = column[2][i]
            cell[0], cell[1] = min(cell[0], value), max(cell[1], value)
            if self.lost:
                self.detectors[i].reset()
                found.append(0)
                continue
            self.seen_low[i] = min(self.seen_low[i], value)
            self.seen_high[i] = max(self.seen_high[i], value)
            size = self.detectors[i].add(when, value, self.threshold)
            found.append(size)
            if size:
                self.jumps[i] += 1
                self.largest[i] = max(self.largest[i], size)
                cell[2] = True
        self.log.append((when, "", self.lost, self.rssi, channels, tuple(found) if any(found) else NO_JUMPS))

    def set_joystick(self, joystick):
        with self.lock:
            old, self.joystick = self.joystick, joystick and SmoothFeed(joystick)
        if old:
            old.close()

    def save(self, path):
        with self.lock:
            rows = list(self.log)
        with open(path, "w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            aux = max((len(row[4]) for row in rows), default=4) - 4
            writer.writerow(["seconds", "event", "link_lost", "rssi_percent"]
                            + [name.lower() for name in STICKS]
                            + [f"aux{n + 1}" for n in range(aux)]
                            + [f"{name.lower()}_jump_percent" for name in STICKS])
            for when, event, lost, rssi, channels, found in rows:
                values = [*channels, *[""] * (4 + aux - len(channels))]
                writer.writerow([f"{when:.4f}", event, int(lost), rssi, *values]
                                + [f"{100 * size / TRAVEL:.1f}" if size else "" for size in found])
        return len(rows)


# --------------------------------------------------------------- the window

BG, PANEL, GRID = "#11151c", "#1a202a", "#2b3442"
TEXT, DIM = "#e8edf4", "#93a0b3"
LINE, BAD, GOOD, WARN = "#4cc2ff", "#ff5c5c", "#4ddb8b", "#ffb84d"
FONT = "Segoe UI" if WINDOWS else "Helvetica"


class App:
    def __init__(self, root):
        self.root, self.monitor = root, None
        root.title(f"ELRS USB {VERSION}")
        self.set_icon()
        root.configure(bg=BG)
        root.geometry("980x720")
        root.minsize(760, 560)
        root.protocol("WM_DELETE_WINDOW", self.quit)
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", background=BG, foreground=TEXT, font=(FONT, 10))
        style.configure("TButton", background=PANEL, bordercolor=GRID, padding=(12, 5))
        style.map("TButton", background=[("active", GRID)], foreground=[("disabled", DIM)])
        for kind in ("TCombobox", "TSpinbox"):
            style.configure(kind, fieldbackground=PANEL, background=PANEL, arrowcolor=TEXT)
            style.map(kind, fieldbackground=[("readonly", PANEL)], foreground=[("readonly", TEXT)])
        root.option_add("*TCombobox*Listbox.background", PANEL)
        root.option_add("*TCombobox*Listbox.foreground", TEXT)

        top = ttk.Frame(root, padding=(14, 12, 14, 4))
        top.pack(fill="x")
        ttk.Label(top, text="Quad").pack(side="left")
        self.port = ttk.Combobox(top, state="readonly", width=42, postcommand=self.find_ports)
        self.port.pack(side="left", padx=8)
        self.connect = ttk.Button(top, text="Connect", command=self.toggle)
        self.connect.pack(side="left")
        self.link = ttk.Label(top, foreground=DIM)
        self.link.pack(side="right")

        self.radio_line = tk.Label(root, bg=BG, fg=DIM, anchor="w", font=(FONT, 10), padx=14)
        self.radio_line.pack(fill="x")
        self.radio, self.pairs, self.linked = Radio(), deque(maxlen=60), None
        self.radio.start()

        self.verdict = tk.Label(root, bg=BG, fg=TEXT, anchor="w", font=(FONT, 15, "bold"), padx=14)
        self.verdict.pack(fill="x", pady=(6, 0))
        self.hint = tk.Label(root, bg=BG, fg=DIM, anchor="w", justify="left", font=(FONT, 10), padx=14)
        self.hint.pack(fill="x", pady=(0, 6))
        self.hint.bind("<Configure>", lambda event: self.hint.config(wraplength=event.width - 28))

        bottom = ttk.Frame(root, padding=(14, 6, 14, 12))
        bottom.pack(side="bottom", fill="x")
        ttk.Label(bottom, text="Count jumps over").pack(side="left")
        self.sensitivity = tk.StringVar(value="2")
        ttk.Spinbox(bottom, from_=1, to=20, width=4, state="readonly",
                    textvariable=self.sensitivity).pack(side="left", padx=6)
        ttk.Label(bottom, text="% of travel").pack(side="left")
        # vJoy only exists on Windows; the README has a way that works everywhere.
        self.games = ttk.Label(bottom, foreground=DIM)
        self.get_driver = ttk.Button(bottom, text="Get the driver for games",
                                     command=lambda: webbrowser.open(DOWNLOADS))
        self.go_native = ttk.Button(bottom, text="Make the quad a joystick", command=self.offer_native)
        self.games.pack(side="left", padx=(24, 8))
        self.next_try, self.offered = 0.0, False
        self.save = ttk.Button(bottom, text="Save log…", command=self.save_log)
        self.save.pack(side="right")
        self.reset = ttk.Button(bottom, text="Reset counts", command=self.clear)
        self.reset.pack(side="right", padx=8)

        self.canvas = tk.Canvas(root, bg=BG, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True, padx=14)

        self.note, self.note_until = "", 0
        self.find_ports()
        self.refresh()

    def set_icon(self):
        folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon")
        try:
            if WINDOWS:
                self.root.iconbitmap(default=os.path.join(folder, "icon.ico"))
            elif sys.platform != "darwin":  # a Mac app takes its icon from the bundle
                self.root.iconphoto(True, tk.PhotoImage(file=os.path.join(folder, "icon.png")))
        except tk.TclError:
            pass  # only the icon is missing

    def find_ports(self):
        found = sorted(list_ports.comports(), key=lambda p: p.vid not in FLIGHT_CONTROLLER_VIDS)
        self.ports = {f"{p.device}  {p.description}": p.device for p in found}
        self.ports[DEMO] = DEMO
        self.port["values"] = list(self.ports)
        if self.port.get() not in self.ports:
            self.port.current(0)

    def running(self):
        return self.monitor is not None and self.monitor.is_alive()

    def toggle(self):
        if self.running():
            self.monitor.stopping.set()
            return
        self.find_ports()
        self.next_try, self.offered = 0.0, False
        self.monitor = Monitor(self.ports[self.port.get()], self.radio.find_quad)
        self.monitor.start()

    def feed_games(self):
        """Games always see the connected quad: as itself if it can be a good joystick, or through vJoy."""
        monitor = self.monitor
        if not self.running() or monitor.stopping.is_set():
            self.show_games("")
        elif monitor.state != "running" or monitor.native is None:
            pass  # wait until we know
        elif monitor.native == "fine":
            if monitor.joystick:
                monitor.set_joystick(None)  # or games would see the quad twice
            self.show_games("Games see your quad as a joystick", GOOD)
        elif WINDOWS and not monitor.joystick and time.monotonic() >= self.next_try:
            self.next_try = time.monotonic() + 3
            try:
                monitor.set_joystick(VJoy())
                self.show_games("Games see this as \"vJoy Device\"", GOOD)
                self.say("Before you fly a sim, turn off Betaflight's stick commands, or your sticks "
                         "can change the quad's settings. See the README.")
            except VJoyMissing:
                self.show_games("Games can't see this yet", WARN,
                                need_driver=not monitor.could_be_joystick())  # that way needs no driver
            except (RuntimeError, OSError) as error:
                self.show_games(f"Games can't see this: {error}", WARN)
        self.show_button(self.go_native, self.running() and monitor.could_be_joystick())

    def offer_native(self):
        monitor = self.monitor
        if messagebox.askyesno(
                "Make the quad a joystick?",
                "Your Betaflight version can probably be a fast, precise joystick by itself, without vJoy.\n\n"
                "This changes one setting on the quad (usb_hid_cdc = ON), saves it and restarts the quad. ELRS USB "
                "then checks the joystick, and turns it off again if it isn't the better kind.\n\nDo it now?"):
            self.change(monitor, NATIVE, monitor.could_be_joystick())

    def change(self, monitor, setting, still_possible):
        if self.monitor is monitor and still_possible:
            monitor.to_change = setting
        else:
            self.say("The quad was disconnected or its menu was opened, so nothing was changed.")

    def offer_speed(self):
        """Ask before changing a setting on someone's quad."""
        monitor = self.monitor
        if monitor.outcome:
            self.say(monitor.outcome, 15)
            monitor.outcome = ""
        if self.offered or not monitor.could_be_faster():
            return
        self.offered = True
        better = "a better jitter test" if monitor.native == "fine" else (
            "smoother control in games and a better jitter test")
        if messagebox.askyesno(
                "Make it faster?",
                f"Your quad sends {monitor.rate} stick readings a second, which is Betaflight's default. "
                f"ELRS USB can speed that up, for {better}.\n\n"
                f"This changes one setting on the quad ({' = '.join(FASTER)}), saves it and "
                "restarts the quad. You only need to do it once.\n\nSpeed it up now?"):
            self.change(monitor, FASTER, monitor.could_be_faster())

    def show_games(self, text, colour=DIM, need_driver=False):
        self.games.config(text=text, foreground=colour)
        self.show_button(self.get_driver, need_driver)

    @staticmethod
    def show_button(button, wanted):
        if wanted and not button.winfo_manager():
            button.pack(side="left", padx=(0, 8))
        elif not wanted and button.winfo_manager():
            button.pack_forget()

    def clear(self):
        if self.monitor:
            self.monitor.clear()

    def save_log(self):
        if not self.monitor or not self.monitor.log:
            self.say("There is nothing to save yet.")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".csv", filetypes=[("CSV", "*.csv")],
            initialfile=time.strftime("elrs-usb-%Y%m%d-%H%M%S.csv"))
        if path:
            try:
                self.say(f"Saved {self.monitor.save(path):,} readings.")
            except OSError as error:
                self.say(f"Couldn't save the log: {error.strerror}")

    def say(self, text, seconds=8):
        self.note, self.note_until = text, time.monotonic() + seconds

    def describe_radio(self):
        name, channels, monitor = self.radio.model, self.radio.channels, self.monitor
        if not name:
            self.pairs.clear()
            self.linked = None
            return "Radio: plug it into USB as a joystick too, and its name appears here"
        if channels and self.running() and monitor.channels and not monitor.lost:
            self.pairs.append((channels, monitor.channels[:4]))
            answer = same_radio(self.pairs)
            self.linked = self.linked if answer is None else answer
        else:
            self.pairs.clear()
            self.linked = None
        if self.linked is None:
            return f"Radio on USB: {name}" + (" · move a stick to check it is the one your quad hears"
                                              if self.pairs else "")
        return f"Radio on USB: {name} · " + ("this is the radio your quad hears" if self.linked else
                                             "your quad is hearing a DIFFERENT radio")

    def refresh(self):
        monitor = self.monitor
        self.connect["text"] = "Disconnect" if self.running() else "Connect"
        self.feed_games()
        verdict, colour = "Plug your quad in and press Connect", TEXT
        hint = ("Take the props off and leave the battery unplugged. Turn your radio on. "
                "Test one stick at a time: some combinations are Betaflight commands.")
        link, link_colour = "", DIM
        if monitor:
            monitor.threshold = TRAVEL * int(self.sensitivity.get()) / 100
            if monitor.state == "running":
                verdict, colour, hint = self.judge(monitor)
                link = (f"NO RADIO LINK · {monitor.rate} readings/s" if monitor.lost else
                        f"Radio linked · RSSI {monitor.rssi}% · {monitor.rate} readings/s")
                link_colour = BAD if monitor.lost else GOOD
            elif monitor.state == "usb_lost":
                verdict, colour = "USB dropped out. Waiting for the quad to come back…", WARN
                hint = "This is the USB connection, not the radio link. " + self.usb_summary(monitor)
                link, link_colour = "NO USB", WARN
            elif monitor.state == "restarting":
                verdict, hint = "Changing the quad's setting. It's restarting…", "This takes a few seconds."
            elif monitor.state != "stopped":
                verdict = monitor.message
                colour = BAD if monitor.state == "error" else TEXT
            self.draw(monitor)
        if time.monotonic() < self.note_until:
            hint = self.note
        self.radio_line.config(text=self.describe_radio())
        self.verdict.config(text=verdict, fg=colour)
        self.hint.config(text=hint)
        self.link.config(text=link, foreground=link_colour)
        self.root.after(50, self.refresh)
        if monitor:
            self.offer_speed()

    @staticmethod
    def usb_summary(monitor):
        if not monitor.usb_drops:
            return ""
        from_menu = f" ({monitor.menu_restarts}× just after its menu was open)" if monitor.menu_restarts else ""
        restarts = (f"; the quad restarted {monitor.restarts}×{from_menu}" if monitor.restarts else
                    "" if monitor.state == "usb_lost" else "; the quad itself kept running")
        return f"USB dropped {monitor.usb_drops}×{restarts}."

    @staticmethod
    def judge(monitor):
        """Sum the test up in one line."""
        if 0 < monitor.rate < 300 and monitor.watched > 2:
            slow = " Short jumps can slip between readings; see \"Catch more jumps\" in the README."
        else:
            slow = ""
        safety = ("Arming is blocked while connected." if monitor.arming_blocked else
                  "Arming could NOT be blocked: keep the props off and don't touch the arm switch.")
        dropped = f" The radio link dropped {monitor.drops}×." if monitor.drops else ""
        if monitor.usb_drops:
            dropped += " " + App.usb_summary(monitor)
        if monitor.lost:
            return "The quad isn't hearing your radio", BAD, "Turn the radio on and check it is bound. " + safety
        if monitor.menu:
            return ("Betaflight's menu is open: your sticks can change the quad's settings", WARN,
                    "Stop moving the sticks and unplug the quad to leave without saving. "
                    "See \"Stick commands\" in the README.")
        if monitor.menus:
            dropped += f" Betaflight's menu opened {monitor.menus}×: check the quad's settings before flying."
        bad = [i for i in range(4) if monitor.jumps[i]]
        if bad:
            worst = max(bad, key=lambda i: monitor.jumps[i])
            others = f", and {len(bad) - 1} more stick{'s' * (len(bad) > 2)}" if len(bad) > 1 else ""
            return (f"{STICKS[worst]} jumped {monitor.jumps[worst]}× in {monitor.watched:.0f} s{others}",
                    BAD, f"Largest {100 * monitor.largest[worst] / TRAVEL:.1f}% of travel.{dropped} {safety}")
        still = [STICKS[i] for i in range(4)
                 if monitor.seen_high[i] - monitor.seen_low[i] < TRAVEL * 0.8]
        if still:
            return (f"No jumps in {monitor.watched:.0f} s so far", TEXT,
                    f"Move slowly from end to end: {', '.join(still)}.{dropped} {safety}")
        return f"No jumps in {monitor.watched:.0f} s, every stick tested", GOOD, (dropped + slow + " " + safety).strip()

    def draw(self, monitor):
        canvas = self.canvas
        canvas.delete("all")
        with monitor.lock:
            columns = [(slot, lost, cells and [tuple(cell) for cell in cells])
                       for slot, lost, cells in monitor.columns]
            now, jumps, largest = monitor.channels[:4], list(monitor.jumps), list(monitor.largest)
        width, height = canvas.winfo_width(), canvas.winfo_height()
        row, left = height / 4, 150
        newest = columns[-1][0] if columns else 0
        step = (width - left) / monitor.COLUMNS
        for i, name in enumerate(STICKS):
            top, bottom = i * row + 4, (i + 1) * row - 4
            canvas.create_rectangle(0, top, width, bottom, fill=PANEL, outline="")

            def y(value):
                part = min(1.0, max(0.0, (value - LOW) / TRAVEL))
                return bottom - 8 - part * (bottom - top - 16)

            canvas.create_line(left, y(1500), width, y(1500), fill=GRID)
            canvas.create_text(14, top + 10, anchor="nw", text=name, fill=TEXT, font=(FONT, 13, "bold"))
            if now:
                canvas.create_text(14, top + 34, anchor="nw", fill=DIM, font=(FONT, 11),
                                   text=f"{now[i]} µs")
            canvas.create_text(14, top + 56, anchor="nw", font=(FONT, 11), fill=BAD if jumps[i] else DIM,
                               text=f"{jumps[i]} jumps" + (f"\nmax {100 * largest[i] / TRAVEL:.1f}%"
                                                           if jumps[i] else ""))
            lines, marks = [[]], []
            for slot, lost, cells in columns:
                x = width - (newest - slot + 1) * step
                if x < left:
                    continue
                if lost:
                    canvas.create_rectangle(x, top, x + step + 1, bottom, outline="",
                                            fill="#4a3a1c" if lost == "usb" else "#4a2a2f")
                if not cells:
                    lines.append([])
                    continue
                low, high, jumped = cells[i]
                lines[-1] += [x, y(low), x, y(high)]
                if jumped:
                    marks.append(x)
            for line in filter(None, lines):
                canvas.create_line(*line, fill=LINE, width=2)
            for x in marks:
                for edge, tip in ((top, top + 9), (bottom, bottom - 9)):
                    canvas.create_polygon(x - 5, edge, x + 5, edge, x, tip, fill=BAD)

    def quit(self):
        if self.running():
            self.monitor.stopping.set()
            self.monitor.join(2)
        self.root.destroy()


def keep_up_behind_games():
    """Windows slows down programs hidden behind a full-screen game. Ask it not to."""
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    this = ctypes.c_void_p(kernel.GetCurrentProcess())
    slow_cpu, coarse_timers = 1, 4
    state = (ctypes.c_uint32 * 3)(1, slow_cpu | coarse_timers, 0)  # version, what to set, all off
    kernel.SetProcessInformation(this, 4, ctypes.byref(state), ctypes.sizeof(state))
    kernel.SetPriorityClass(this, 0x8000)  # just above normal


def main():
    sys.setswitchinterval(0.0005)  # drawing the window mustn't hold up the joystick
    if WINDOWS:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            keep_up_behind_games()
        except (AttributeError, OSError):
            pass
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
