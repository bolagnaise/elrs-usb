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


joystick = VJoy()
for roll, pitch, throttle in ((LOW, HIGH, LOW), (CENTRE, CENTRE, CENTRE), (HIGH, LOW, HIGH)):
    joystick.send((roll, pitch, CENTRE, throttle))
    time.sleep(0.5)
    seen = read()
    print(f"sent {roll, pitch, throttle}, a game sees {seen.x, seen.y, seen.z}")
    for sent, got in ((roll, seen.x), (pitch, seen.y), (throttle, seen.z)):
        if abs((sent - LOW) / (HIGH - LOW) - got / 65535) > 0.01:
            sys.exit("The joystick doesn't match what was sent")
joystick.close()
