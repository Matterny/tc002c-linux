#!/usr/bin/env python3
# Copyright (C) 2026 Matterny
# SPDX-License-Identifier: GPL-3.0-or-later
"""Turn a tc002c.py recording into a picture: render.py IN.tc2 OUT.png [FLAT.tc2]   (needs numpy and Pillow)
FLAT is a recording of something even that fills the view, in the same range. It removes the glow around the edges.
Brighter is warmer. The values are raw sensor counts, not degrees."""
import itertools, struct, sys
import numpy as np
from PIL import Image

FRAME_BYTES, SHAPE = 106080, (204, 260)                # 16-bit values, rows x columns
IMAGE = (slice(6, 202), slice(2, 258))                 # the 256 x 196 picture inside a frame


def records(path):
    with open(path, "rb") as f:
        while len(h := f.read(13)) == 13:
            t, kind, size = struct.unpack("<dBI", h)
            data = f.read(size)
            if len(data) < size:
                return
            yield t, kind, data


def frames(path):
    """Yield (time, frame). Video comes in 512-byte packets with a 6-byte header; bit 0 of byte 1 flips every frame."""
    current, last = bytearray(), None
    for t, kind, data in records(path):
        if kind != 3:
            continue
        for o in range(0, len(data), 512):
            p = data[o:o + 512]
            if len(p) < 8 or p[0] != 6 or not p[1] & 0x80:
                continue
            if last is not None and p[1] & 1 != last:
                if len(current) == FRAME_BYTES:
                    yield t, np.frombuffer(bytes(current), "<u2").reshape(SHAPE).astype(np.float32)
                current = bytearray()
            last = p[1] & 1
            current += p[6:]


def picture(path):
    """Scene minus closed shutter, with bad pixels repaired. Higher = warmer."""
    note = {d.decode(): t for t, kind, d in records(path) if kind == 4}
    all_frames = list(frames(path))
    pick = lambda a, b: [f[IMAGE] for t, f in all_frames if note[a] < t < note[b]]
    closed, scene = pick("shutter closed", "shutter opening"), pick("scene", "scene end")
    if not closed or not scene:
        raise SystemExit("no usable frames in this recording")
    d = np.mean(closed, 0) - np.mean(scene[-12:], 0)
    around = np.median([np.roll(d, s, (0, 1)) for s in itertools.product((-1, 0, 1), repeat=2)], 0)
    off = np.abs(d - around)
    fps = len(scene) / (note["scene end"] - note["scene"])
    return np.where(off > 8 * np.median(off), around, d), fps


def colour(d):
    stops = np.array([[0, 0, 20], [60, 0, 120], [180, 20, 110], [245, 100, 20], [255, 210, 60], [255, 255, 235]], float)
    lo, hi = np.percentile(d, (0.5, 99.8))
    v = np.clip((d - lo) / max(hi - lo, 1e-6), 0, 1) * 5
    i = np.minimum(v.astype(int), 4)
    g = (v - i)[..., None]
    return Image.fromarray((stops[i] * (1 - g) + stops[i + 1] * g).astype("uint8"))


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        raise SystemExit(__doc__)
    d, fps = picture(sys.argv[1])
    if len(sys.argv) == 4:
        flat, _ = picture(sys.argv[3])
        d = d - (flat - flat.mean())
    y, x = np.unravel_index(np.argmax(d), d.shape)
    print(f"{fps:.1f} frames/s, spread {np.ptp(d):.0f} counts, warmest at column {x}, row {y}")
    colour(d).resize((1024, 784), Image.BICUBIC).save(sys.argv[2])
