# ELRS USB

See the stick positions your quad **really receives** over ExpressLRS. Plug the quad into USB, turn your radio on, and ELRS USB draws every stick live, marks each false jump in red and tells you which stick is jittering. It can also pass the sticks to a simulator, so your quad becomes the receiver.

![ELRS USB showing yaw jitter](screenshot.png)

## Download

Get `ELRS-USB.exe` from the [latest release](https://github.com/bolagnaise/elrs-usb/releases/latest). There is nothing to install. The program isn't code-signed, so Windows may warn you the first time: choose **More info**, then **Run anyway**.

You need a quad running Betaflight, with an ExpressLRS receiver bound to your radio.

## Test your sticks

1. **Take the props off** and leave the flight battery unplugged.
2. Plug the quad into USB and close Betaflight Configurator.
3. Turn on your radio. If the program says there is no radio link, your receiver may not get power from USB on this quad.
4. Pick the quad's port and press **Connect**.
5. Move one stick at a time, slowly, from end to end.

The line at the top sums up the result. **Save log…** writes every reading to a CSV file. No quad to hand? Choose **Demo** in the list to see what jitter looks like.

A false jump is a reading that leaps away and comes back within 35 ms, which is faster than a hand can move. The swinging you get when a stick springs back to centre is left out, so for about a second after you let go, small jumps near centre aren't counted. Slow, steady movement gives the best test. If you see jumps here, try the radio alone as a USB joystick too. Jumps in both places point to the radio's gimbal or wiring; jumps only here point to the radio link or receiver.

### If something drops out

- **Red band, "The quad isn't hearing your radio":** the ExpressLRS link was lost. The USB connection is fine.
- **Amber band, "USB dropped out":** the computer lost the quad. ELRS USB reconnects by itself, then tells you whether the quad kept running (suspect the cable, socket or USB port) or restarted (suspect its power). When a quad restarts, a receiver powered by it loses the radio link too.

### Which radio is it?

Plug an EdgeTX or OpenTX radio into USB as well, choose **USB Joystick** on it, and ELRS USB shows its name. Move a stick and it also tells you whether that is the radio your quad is hearing. ExpressLRS doesn't send the radio's model over the air, so it can't be named from the quad alone.

ELRS USB doesn't change any settings. While connected, it asks the quad to refuse to arm, and it lifts that when you disconnect. If the program is closed by force, unplug the quad to clear it.

## Catch more jumps

Betaflight answers about 100 times a second by default. A 500 Hz ExpressLRS link sends five packets in that time, so a jump lasting one packet can be missed. To read faster, enter this in the Betaflight CLI:

```
set serial_update_rate_hz = 1000
save
```

The top right corner shows how many readings a second you get. Set it back to `100` when you have finished testing.

## Fly a simulator with your quad

**With ELRS USB.** Install [vJoy](https://github.com/BrunnerInnovation/vJoy/releases), connect to the quad, tick **Use as joystick for sims** and choose *vJoy Device* in the simulator. Sticks keep their full resolution, but arrive at the reading rate above, so do the CLI step first.

**With Betaflight alone.** Many flight controllers can act as a USB joystick themselves, with no extra program and updating with every radio packet. In the CLI, enter:

```
set usb_hid_cdc = ON
save
```

Then unplug the quad and plug it in again. This has less delay, but each stick has only 255 steps, and it stops while the quad is armed. If the CLI says the setting is unknown, your firmware doesn't include it.

## Run from source

```
pip install -r requirements.txt
python elrs_usb.py
```

`python -m unittest` runs the tests against a simulated quad (Linux or macOS).
