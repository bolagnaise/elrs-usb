"""Drives the real vJoy driver and reads it back the way a game would. Run on Windows."""
import ctypes
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

import hid

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from elrs_usb import CENTRE, HIGH, LOW, Radio, SmoothFeed, VJoy, has_fine_axes  # noqa: E402


class JoyInfo(ctypes.Structure):
    _fields_ = [(name, wintypes.DWORD) for name in (
        "size", "flags", "x", "y", "z", "r", "u", "v", "buttons", "button", "pov", "reserved1", "reserved2")]


def read():
    for number in range(16):
        info = JoyInfo(size=ctypes.sizeof(JoyInfo), flags=0xFF)
        if ctypes.windll.winmm.joyGetPosEx(number, ctypes.byref(info)) == 0:
            return info
    sys.exit("Windows shows no joystick")


def matches(sent, seen):
    return all(abs((value - LOW) / (HIGH - LOW) - got / 65535) < 0.01
               for value, got in zip(sent, (seen.x, seen.y, seen.z)))


joystick = VJoy()
read()  # Windows only starts listening to a joystick when something first asks for it
for roll, pitch, throttle in ((LOW, HIGH, LOW), (CENTRE, CENTRE, CENTRE), (HIGH, LOW, HIGH)):
    deadline = time.monotonic() + 5
    while True:
        joystick.last = None  # send it again even though it hasn't changed
        joystick.send((roll, pitch, CENTRE, throttle))
        time.sleep(0.1)
        seen = read()
        if matches((roll, pitch, throttle), seen) or time.monotonic() > deadline:
            break
    print(f"sent {roll, pitch, throttle}, a game sees {seen.x, seen.y, seen.z}")
    if not matches((roll, pitch, throttle), seen):
        sys.exit("The joystick doesn't match what was sent")


# The check for a quad that is a joystick itself, tried on the only joystick there is here.
path = next(found["path"] for found in hid.enumerate(0x1234, 0xBEAD))
if not has_fine_axes(Radio.descriptor(path)):
    sys.exit("Couldn't see that vJoy has fine axes")
print("vJoy is recognised as a fine joystick")

# A 500 Hz radio link, handed over in bunches every 5 ms. Count what reaches a game's side of the driver.
class Listener(threading.Thread):
    def run(self):
        self.reports, self.done = [], False
        device = hid.device()
        device.open_path(next(found["path"] for found in hid.enumerate(0x1234, 0xBEAD)))
        while not self.done:
            report = device.read(128, 100)
            if report:
                self.reports.append((time.perf_counter(), bytes(report)))
        device.close()


listener, feed = Listener(), SmoothFeed(joystick)
listener.start()
time.sleep(0.5)
start, packet = time.perf_counter(), 0
while time.perf_counter() < start + 4:
    time.sleep(0.004)
    new = int((time.perf_counter() - start) * 500)
    if new > packet:
        feed.feed([(1200 + n % 600,) * 4 for n in range(packet + 1, new + 1)])
        packet = new
listener.done = True
listener.join()
moves = [when for (_, before), (when, now) in zip(listener.reports, listener.reports[1:]) if now != before]
waits = sorted(after - before for before, after in zip(moves, moves[1:]))
rate = len(moves) / (moves[-1] - moves[0])
print(f"{packet / 4:.0f} packets a second in, {rate:.0f} updates a second out, "
      f"typically {waits[len(waits) // 2] * 1000:.1f} ms apart, 95% within {waits[len(waits) * 19 // 20] * 1000:.1f} ms")
if rate < 400:
    sys.exit("The joystick is too slow")
feed.close()
