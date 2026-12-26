# The relay

`relay/relay.py` copies the camera's USB identity onto a Raspberry Pi 4's USB-C port and passes everything between the
phone and the real camera, recording both ways. It adds no commands of its own.

**If the app offers a firmware update while the relay is in use, decline it.** The relay would pass it on.

## Power

The Pi 4's USB-C port is also its power input, so the phone's cable takes its place:

- **Phone powers the Pi** (this is what was tested): one USB-C to USB-C cable from an iPhone 15 Pro. The phone gives about
  4.5 W, which was enough with the camera attached and the display, sound and Bluetooth turned off. Unplug everything else.
- **Separate 5 V supply on the GPIO pins:** then the 5 V line in the phone's cable must be blocked. Never connect both
  supplies together.

## Steps

1. With the Pi on its normal supply: `sudo bash relay/relay_mode.sh on`, then shut it down. It keeps a copy of
   `config.txt`.
2. Unplug the power and all USB devices except the camera. Connect the phone to the Pi's USB-C port.
3. Wait about a minute, then open Topdon's app. The picture should appear.
4. Recordings are in `relay/captures/`. The `.txt` file lists the commands. They contain your camera's serial number and
   whatever the camera saw, so look at them before sharing.
5. To go back: `sudo bash relay/relay_mode.sh off`, shut down, and reconnect the normal supply.

`relay/run_test.sh` tests the relay without a phone, on a virtual USB port. It needs the kernel module `dummy_hcd`, which
Raspberry Pi OS doesn't include, so it has to be built from the kernel source.
