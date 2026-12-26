# TC002C protocol notes

Inferred from recordings of one camera and Topdon's iOS app.

## USB

`2ce3:3828`, high speed, 100 mA. Two vendor-specific interfaces (class ff, subclass f0):

| Interface | Name | Endpoints | Use |
|---|---|---|---|
| 0 | `iAP Interface` | 0x05 out, 0x86 in | iAP2 control link |
| 1, alt 0 | `com.topdon.tios1` | none | data channel closed |
| 1, alt 1 | `com.topdon.tios1` | 0x07 out, 0x82 in | data channel open: commands and video |

## Handshake (interface 0)

1. The camera repeats `ff 55 02 00 ee 10`. Send the same bytes back.
2. It sends a link packet with SYN. Answer SYN+ACK with the same parameters.
3. Then these control messages, each one acknowledged:

| Host sends | Camera answers | Meaning |
|---|---|---|
| AA00 | AA01 | certificate |
| AA02 + 32 random bytes | AA03 | signed challenge (these scripts don't check it) |
| AA05 | | authentication succeeded |
| 1D00 | 1D01 | identification: name, serial number, app protocol |
| 1D02 | EA02 | accepted; the camera asks for the app `com.topdon.tc002` |

4. Select alternate setting 1 on interface 1. The data channel is open.

Link packet: `ff 5a`, length (2), control, sequence, acknowledge, session, checksum, then the payload and its checksum.
A checksum makes the bytes it covers add up to 0.

## Commands (data channel)

Every command gets a short reply.

| Command | Meaning |
|---|---|
| `02 03`, `02 05` | information |
| `06 19 ...` | read the camera's memory |
| `05 12 rr rr vv` | set register rrrr to vv |
| `06 1e 00 80 00 80`, `... 00 00` | part of the reset |
| `06 1e 00 10 00 10`, `... 00 00` | close the shutter |
| `06 1e 00 40 00 40`, `... 00 00` | open the shutter |
| `03 02 01` | **start video** |
| `03 02 00` | stop video |

The app starts video by resetting the camera, sending 131 register writes and sending `03 02 01`. `settings.json` holds
that list for each range, with the app's delays. To change range it stops the video and does the same with the other list.
The lists were identical each time they were recorded (twice each, same camera). They differ in 14 registers.

The app also closes the shutter for about 0.7 s every few seconds to minutes, to correct the picture.

## Video

512-byte packets: `06`, a flag byte, 4 more header bytes, then 506 bytes of data. In the flag byte, bit 7 marks video and
bit 0 changes with every frame. A frame is 106,080 bytes: 260 x 204 little-endian 16-bit values. The picture is rows
6-201 and columns 2-257 (256 x 196). **Lower values are warmer.**

Subtract a closed-shutter frame to remove the fixed pattern, then a flat scene to remove the glow around the edges.
