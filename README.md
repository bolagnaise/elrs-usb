# <img src="icon/icon.png" width="48" alt=""> ELRS USB

**Use your drone as an ExpressLRS receiver for your computer.** Fly simulators through it, or check whether your sticks are jittering.

If your radio is already linked to your drone, plug the drone into USB and choose its port. You don't need another receiver.

![ELRS USB finding jitter on the yaw stick](docs/jitter.png)

- **See your sticks** as the drone really receives them over ExpressLRS.
- **Find jitter.** Every false jump is marked in red, with a count for each stick.
- **Find dropouts.** It tells a lost radio link from a USB dropout, and tells you if the drone restarted.
- **Fly simulators.** Games see your drone as a controller.

Works on Windows, Mac and Linux, with any drone running Betaflight.

## Quick start

1. **[Download it](https://github.com/bolagnaise/elrs-usb/releases/latest)** for your computer.
2. **Take the props off** and leave the flight battery unplugged.
3. Turn on your radio and plug the drone into USB. Close Betaflight Configurator.
4. Open ELRS USB, choose the drone's port and press **Connect**.

That's it: move a stick and you'll see it. If you don't have a drone to hand, choose **Demo** in the port list.

## Download

| Computer | File | First time you open it |
| --- | --- | --- |
| **Windows** | `ELRS-USB-Windows-Setup.exe` | Installs the program and the vJoy driver that lets games see your drone. If Windows warns you, choose **More info**, then **Run anyway**. |
| Windows, no install | `ELRS-USB-Windows-Portable.exe` | Just the program, without the driver. |
| **Mac** with Apple silicon | `ELRS-USB-Mac-AppleSilicon.zip` | Unzip and open it. When macOS blocks it, go to **System Settings > Privacy & Security** and choose **Open Anyway**. |
| **Mac** with Intel | `ELRS-USB-Mac-Intel.zip` | Same as above. |
| **Linux** (x86-64) | `ELRS-USB-Linux.tar.gz` | Unpack it and run `./ELRS-USB`. See [Linux setup](#linux-setup). |

The warnings appear because the program isn't code-signed.

## Check your sticks for jitter

Move **one stick at a time**, slowly, from end to end. The headline sums up the result, and turns green once every stick has been tested without a jump.

![A clean result](docs/clean.png)

A false jump is a reading that leaps away and comes back within 35 ms, which is faster than a hand can move. The swinging you get when a stick springs back to centre is left out, so for about a second after you let go, small jumps near centre aren't counted.

**If you see jumps,** plug the radio in by itself as a USB joystick and look at the same stick in your system's game controller settings. Jumps in both places point to the radio's gimbal or wiring. Jumps only through the drone point to the radio link or receiver.

**Save log…** writes every reading to a CSV file.

### Catch more jumps

Betaflight answers about 100 times a second by default. A 500 Hz ExpressLRS link sends five packets in that time, so a jump lasting one packet can be missed, and a sim feels less smooth.

When ELRS USB sees that slow default, it offers to speed the drone up. If you say yes, it sets `serial_update_rate_hz = 1000`, saves and restarts the drone. You only do this once per drone. The top right corner shows how many readings a second you get. About 1000 is normal after that, which is enough to pass every packet of a 500 Hz link to your sim.

To go back, enter this in the Betaflight CLI:

```
set serial_update_rate_hz = 100
save
```

### Which radio is it?

Plug an EdgeTX or OpenTX radio into USB as well, choose **USB Joystick** on it, and ELRS USB shows its name. Move a stick and it also tells you whether that is the radio your drone is hearing. ExpressLRS doesn't send the radio's model over the air, so it can't be named from the drone alone.

## Fly a simulator

There are two ways. **Read [Stick commands](#stick-commands) first**, because flying a sim through a drone can change the drone's settings.

### Windows, with ELRS USB

1. Install with `ELRS-USB-Windows-Setup.exe` and keep the vJoy driver ticked.
2. [Turn off stick commands](#stick-commands) on the drone.
3. Open ELRS USB and connect to the drone. The bottom of the window says when games can see it.
4. In the simulator, choose **vJoy Device** and calibrate it.

Leave ELRS USB open while you fly. Some sims show the rate that stick updates arrive: with a 500 Hz link, expect around 500 while the sticks are moving. For smoother control, say yes when it [offers to speed the drone up](#catch-more-jumps).

### Windows, Mac or Linux, with Betaflight alone

Many flight controllers can act as a USB joystick themselves. In the Betaflight CLI, enter:

```
set usb_hid_cdc = ON
save
```

Then unplug the drone, plug it in again and choose it in the simulator. ELRS USB and vJoy aren't needed. Betaflight ignores stick commands in this mode while the flight battery is unplugged, and the joystick stops while the drone is armed. If the CLI says the setting is unknown, your firmware doesn't include it.

In current Betaflight releases, each stick has only 255 steps and updates about 60 to 125 times a second, depending on the flight controller. ELRS USB passes on every step and keeps up with a 500 Hz link.

**This is about to get much better.** A proposed Betaflight change, [#16228](https://github.com/betaflight/betaflight/pull/16228), gives each stick its full 1000 steps and lets the computer read it 1000 times a second. It isn't in a Betaflight release yet. Once your drone runs a version that has it, this is the simplest way to fly a sim on any system, and you won't need the command line:

1. Connect in ELRS USB and press **Make the quad a joystick**. The button only appears if your Betaflight is new enough (2027.6 or later).
2. ELRS USB changes the setting, restarts the drone and checks the joystick. If it turns out to be the older kind, it turns it off again.
3. Choose the drone in your simulator and calibrate it. Keep ELRS USB open, because it stops your arm switch from arming the drone, which would also stop the joystick.

To go back, enter `set usb_hid_cdc = OFF` and then `save` in the Betaflight CLI.

## Stick commands

**While a drone is disarmed, Betaflight treats some stick positions as commands.** The best known is throttle in the middle, yaw left and pitch up, which opens the on-screen menu. After that your sticks move around the menu, where they can change settings, save them and restart the drone. Other positions calibrate sensors or change profiles and the video channel. Blocking arming doesn't stop any of this.

This matters most in a simulator, where you use every stick at once. Before you fly one through ELRS USB:

1. In Betaflight Configurator, save a backup of your settings.
2. Open the **Modes** tab, find **Stick Commands Disable**, and add a range on a switch.
3. Save, then flip that switch on whenever the drone is your sim receiver.

ELRS USB warns you when the menu is open:

![The menu warning](docs/menu.png)

If that happens, stop moving the sticks and unplug the drone, which leaves the menu without saving. If the menu may have saved something, compare the settings with your backup before you fly.

## If something goes wrong

![A USB dropout, shown in amber](docs/usb.png)

| What you see | What it means |
| --- | --- |
| Red band, "The quad isn't hearing your radio" | The ExpressLRS link was lost, or the radio is off. Some drones don't power the receiver from USB. |
| Amber band, "USB dropped out" | The computer lost the drone. ELRS USB reconnects by itself, then says whether the drone kept running (suspect the cable or USB port) or restarted (suspect its power, or the [menu](#stick-commands)). |
| "No flight controller answered on this port" | It's the wrong port, or the drone isn't running Betaflight. |
| "Another program is using this port" | Close Betaflight Configurator. |
| "Games can't see this yet" | The vJoy driver isn't installed. Run `ELRS-USB-Windows-Setup.exe`. |
| "another program is using vJoy" | Close other programs that feed vJoy, including a second ELRS USB. |

### Linux setup

Linux may not let you use the drone's port at first. On Debian and Ubuntu, run `sudo usermod -aG dialout $USER`, then log out and back in. On Arch the group is `uucp`.

To let ELRS USB check that the radio on USB is the one your drone hears, it also needs to read the radio:

```
echo 'KERNEL=="hidraw*", ATTRS{idVendor}=="1209", ATTRS{idProduct}=="4f54", TAG+="uaccess"' | sudo tee /etc/udev/rules.d/70-edgetx.rules
sudo udevadm control --reload
```

Then plug the radio in again. Without this you still see the radio's name.

## What it does to your drone

ELRS USB reads the sticks, link status and signal strength. It can change two settings, the [USB reading rate](#catch-more-jumps) and the [drone's own joystick](#windows-mac-or-linux-with-betaflight-alone), and it always asks first. Your sticks can change others: see [Stick commands](#stick-commands). While connected, it asks the drone to refuse to arm, and it lifts that when you disconnect. If the program is closed by force, unplug the drone to clear it.

## Run from source

```
pip install -r requirements.txt
python elrs_usb.py
```

`python -m unittest` runs the tests against a simulated drone (Linux or Mac).

## Credits

The Windows installer includes the [vJoy](https://github.com/BrunnerInnovation/vJoy) driver by Shaul Eizikovich, in the build signed by Brunner Elektronik AG. It's used under the [MIT licence](windows/vJoy-LICENSE.txt).

ELRS USB isn't affiliated with ExpressLRS or Betaflight. The screenshots use the built-in demo or simulated data.
