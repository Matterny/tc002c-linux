# tc002c-linux

Use the **Topdon TC002C** (the iPhone / iPad USB-C thermal camera) on Linux, without a phone.

The camera is sold as iOS-only. It isn't a webcam (no `/dev/video*`): it is an Apple accessory that waits for an iPhone.
These scripts play the phone's part, start the video and record it.

![Thermal picture of a pen-shaped object on a desk](docs/example.png)

*Decoded from raw video recorded through the relay while the app was running. Brighter is warmer.*

## What works

| | |
|---|---|
| Handshake and video without a phone | Yes, 25 frames/s, 256 x 196 picture |
| Low range (-20 to 150 °C) and high range (150 to 550 °C) | Yes, both start |
| Removing the glow around the edges | Partly: with a flat recording taken shortly before or after. It changes as the camera warms up |
| **Temperatures in degrees** | **No.** Values are raw sensor counts |
| Live view | No, it records and then makes a picture |

Tested with **one camera**, on a Raspberry Pi 4 (Debian 13, Python 3.13). The settings were recorded from that camera and
its app, and may not suit every unit. The Android-compatible TC002C **Duo** is a different product and is not covered.

## Is this your camera?

`lsusb` should show `2ce3:3828 TOPDON TC002` (it leaves out the C). Some cheap endoscopes use the same ID, so the
script checks for the interface name `com.topdon...` and stops if it isn't there.

## Use

```bash
sudo apt install python3-usb python3-numpy python3-pil

sudo python3 tc002c.py scene.tc2 --range low --seconds 4   # record
python3 render.py scene.tc2 scene.png                      # make a picture
```

To remove the glow around the edges, record something flat and even that fills the view (a wall, or tissue over the
lens) in the same range just before or after, and add it:

```bash
sudo python3 tc002c.py flat.tc2 --range low
python3 render.py scene.tc2 scene.png flat.tc2
```

`tc002c.py` needs only pyusb, so you can record on a small board and make the pictures elsewhere. From Python:

```python
from tc002c import Camera
with Camera(on_video=handle_bytes) as cam:
    cam.start("low")        # call again with "high" to change range
    cam.shutter(True)       # closed: every pixel sees the same temperature
```

**If it doesn't answer:** unplug the camera, plug it back in, and make sure nothing else is using it.

## How it was worked out

`relay/` makes a Raspberry Pi 4 pretend to be the camera. The phone connects to the Pi, the real camera sits in one of
the Pi's USB-A ports, and everything between them is passed on and recorded. The app doesn't notice.
That gave the start-up commands. The protocol is described in [docs/protocol.md](docs/protocol.md), and the relay in
[docs/relay.md](docs/relay.md).

## Please note

- Unofficial, not connected with Topdon or Apple. Use it at your own risk.
- It only sends commands that were recorded from the app. Don't guess others: this family of cameras also has commands
  that could change what is stored in the camera.
- The meanings in the protocol notes are inferred from recordings, not from documentation.
- The code and notes were written with an AI assistant (Claude) and tested on real hardware.

## Thanks

[p2pro-ios-viewer](https://github.com/maggo1404/p2pro-ios-viewer) did this first, for the Thermal Master P2 Pro on Windows.
It showed that the iAP2 handshake works without Apple hardware. The first tests here used its handshake code, and the frame
layout and shutter commands come from its work. The code in this repo was then rewritten, because that project has no license.

If you have a P2 Pro, or want to see a full app (live view, estimated temperatures, measuring tools, streaming), go there.

### What's different here

- A different camera, the Topdon TC002C, on Linux
- Both temperature ranges, and how the app switches between them
- The app was recorded with a Raspberry Pi 4 passing the data through, not a hardware USB analyzer
- A shorter start: 137 commands, without the large data upload that the P2 Pro's app sends
- A flat recording can be used to reduce the glow around the edges

## License

Copyright (C) 2026 Matterny. GPL v3 or later, see [LICENSE](LICENSE): if you share a changed version or a program built on
this code, share its source under the same license. There is no warranty.
