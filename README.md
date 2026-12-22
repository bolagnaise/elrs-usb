# ELRS USB

See the stick positions your quad **really receives** over ExpressLRS. Plug the quad into USB, turn your radio on, and ELRS USB draws every stick live, marks each false jump in red and tells you which stick is jittering. It can also pass the sticks to a simulator, so your quad becomes the receiver.

![ELRS USB showing yaw jitter](screenshot.png)

## Download

Get the file for your computer from the [latest release](https://github.com/bolagnaise/elrs-usb/releases/latest). There is nothing to install.

| Computer | File | First time you open it |
| --- | --- | --- |
| Windows | `ELRS-USB-Windows.exe` | If Windows warns you, choose **More info**, then **Run anyway**. |
| Mac with Apple silicon | `ELRS-USB-Mac-AppleSilicon.zip` | Unzip and open it. When macOS blocks it, go to **System Settings > Privacy & Security** and choose **Open Anyway**. |
| Mac with Intel | `ELRS-USB-Mac-Intel.zip` | Same as above. |
| Linux (x86-64) | `ELRS-USB-Linux.tar.gz` | Unpack it and run `./ELRS-USB`. See [Linux](#linux). |

The warnings appear because the program isn't code-signed.

You need a quad running Betaflight, with an ExpressLRS receiver bound to your radio.

### Linux

Linux may not let you use the quad's port at first. On Debian and Ubuntu, run `sudo usermod -aG dialout $USER`, then log out and back in. On Arch the group is `uucp`.

To let ELRS USB check that the radio on USB is the one your quad hears, it also needs to read the radio:

```
echo 'KERNEL=="hidraw*", ATTRS{idVendor}=="1209", ATTRS{idProduct}=="4f54", TAG+="uaccess"' | sudo tee /etc/udev/rules.d/70-edgetx.rules
sudo udevadm control --reload
```

Then plug the radio in again. Without this you still see the radio's name.

## Test your sticks

1. **Take the props off** and leave the flight battery unplugged.
2. Plug the quad into USB and close Betaflight Configurator.
3. Turn on your radio. If the program says there is no radio link, your receiver may not get power from USB on this quad.
4. Pick the quad's port and press **Connect**.
5. Move **one stick at a time**, slowly, from end to end. Don't stir all the sticks together: see [Stick commands](#stick-commands).

The line at the top sums up the result. **Save log…** writes every reading to a CSV file. No quad to hand? Choose **Demo** in the list to see what jitter looks like.

A false jump is a reading that leaps away and comes back within 35 ms, which is faster than a hand can move. The swinging you get when a stick springs back to centre is left out, so for about a second after you let go, small jumps near centre aren't counted. Slow, steady movement gives the best test. If you see jumps here, try the radio alone as a USB joystick too. Jumps in both places point to the radio's gimbal or wiring; jumps only here point to the radio link or receiver.

## Stick commands

**While a quad is disarmed, Betaflight treats some stick positions as commands.** The best known is throttle in the middle, yaw left and pitch up, which opens the on-screen menu. After that your sticks move around the menu, where they can change settings, save them and restart the quad. Other positions calibrate sensors or change profiles and the video channel. Blocking arming doesn't stop any of this.

This matters most in a simulator, where you use every stick at once. Before you fly one:

1. In Betaflight Configurator, save a backup of your settings.
2. Open the **Modes** tab, find **Stick Commands Disable**, and add a range on a switch.
3. Save, then flip that switch on whenever the quad is your sim receiver.

ELRS USB warns you when the menu is open. If that happens, stop moving the sticks and unplug the quad, which leaves the menu without saving. If a menu may have saved something, compare the settings with your backup before you fly.

### If something drops out

- **Red band, "The quad isn't hearing your radio":** the ExpressLRS link was lost. The USB connection is fine.
- **Amber band, "USB dropped out":** the computer lost the quad. ELRS USB reconnects by itself, then tells you whether the quad kept running (suspect the cable, socket or USB port) or restarted (suspect its power, or the menu above). When a quad restarts, a receiver powered by it loses the radio link too.

### Which radio is it?

Plug an EdgeTX or OpenTX radio into USB as well, choose **USB Joystick** on it, and ELRS USB shows its name. Move a stick and it also tells you whether that is the radio your quad is hearing. ExpressLRS doesn't send the radio's model over the air, so it can't be named from the quad alone.

ELRS USB doesn't change any settings itself, but your sticks can: see below. While connected, it asks the quad to refuse to arm, and it lifts that when you disconnect. If the program is closed by force, unplug the quad to clear it.

## Catch more jumps

Betaflight answers about 100 times a second by default. A 500 Hz ExpressLRS link sends five packets in that time, so a jump lasting one packet can be missed. To read faster, enter this in the Betaflight CLI:

```
set serial_update_rate_hz = 1000
save
```

The top right corner shows how many readings a second you get. Set it back to `100` when you have finished testing.

## Fly a simulator with your quad

**With Betaflight alone (try this first).** This works on Windows, Mac and Linux. Many flight controllers can act as a USB joystick themselves, with no extra program and updating with every radio packet. In the CLI, enter:

```
set usb_hid_cdc = ON
save
```

Then unplug the quad and plug it in again. In this mode Betaflight also ignores [stick commands](#stick-commands), as long as the flight battery is unplugged. Each stick has only 255 steps, and it stops while the quad is armed. If the CLI says the setting is unknown, your firmware doesn't include it.

**With ELRS USB (Windows only).** Turn off [stick commands](#stick-commands) first. Install [vJoy](https://github.com/BrunnerInnovation/vJoy/releases), connect to the quad, tick **Use as joystick for sims** and choose *vJoy Device* in the simulator. Sticks keep their full resolution, but arrive at the reading rate above, so do the CLI step there first.

## Run from source

```
pip install -r requirements.txt
python elrs_usb.py
```

`python -m unittest` runs the tests against a simulated quad (Linux or macOS).
