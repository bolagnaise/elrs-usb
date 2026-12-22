"""Drives the real vJoy driver and reads it back the way a game would. Run on Windows."""
import ctypes
import sys
import time
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from elrs_usb import CENTRE, HIGH, LOW, VJoy  # noqa: E402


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
        joystick.last.clear()  # send it again even though it hasn't changed
        joystick.send((roll, pitch, CENTRE, throttle))
        time.sleep(0.1)
        seen = read()
        if matches((roll, pitch, throttle), seen) or time.monotonic() > deadline:
            break
    print(f"sent {roll, pitch, throttle}, a game sees {seen.x, seen.y, seen.z}")
    if not matches((roll, pitch, throttle), seen):
        sys.exit("The joystick doesn't match what was sent")
joystick.close()
