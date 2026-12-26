#!/usr/bin/env python3
# Copyright (C) 2026 Matterny
# SPDX-License-Identifier: GPL-3.0-or-later
"""Topdon TC002C (iPhone USB-C thermal camera) on Linux, without a phone.

The camera is an Apple accessory, not a webcam. This plays the phone's part of the iAP2 handshake, sends the
settings Topdon's app sends (settings.json) and reads the raw video. Needs pyusb only.

    sudo python3 tc002c.py out.tc2 [--range low|high] [--seconds 4]
    python3 render.py out.tc2 picture.png
"""
import argparse, json, os, queue, struct, threading, time
import usb.core, usb.util

VID, PID = 0x2CE3, 0x3828
HELLO = bytes.fromhex("ff550200ee10")               # "I speak iAP2", sent by both sides
START, STOP = "03 02 01", "03 02 00"
SHUTTER_CLOSE = ("06 1e 00 10 00 10", "06 1e 00 10 00 00")
SHUTTER_OPEN = ("06 1e 00 40 00 40", "06 1e 00 40 00 00")
SYN, ACK = 0x80, 0x40


class CameraError(Exception):
    pass


def checksum(data):
    return -sum(data) & 0xFF


class Link:
    """The iAP2 link: numbered, acknowledged packets carrying control messages."""

    def __init__(self, dev, ep_out, ep_in):
        self.dev, self.ep_out, self.ep_in = dev, ep_out, ep_in
        self.seq, self.peer, self.session = 0x20, None, 0
        self.buf, self.running = b"", True
        self.acked, self.messages = queue.Queue(), queue.Queue()

    def _packet(self, ctrl, seq, ack, session=0, payload=b""):
        size = 9 + (len(payload) + 1 if payload else 0)
        head = struct.pack(">HHBBBB", 0xFF5A, size, ctrl, seq, ack, session)
        data = head + bytes([checksum(head)])
        if payload:
            data += payload + bytes([checksum(payload)])
        self.dev.write(self.ep_out, data, 2000)

    def _next(self, timeout):
        """One packet as (ctrl, seq, ack, payload), or None."""
        end = time.monotonic() + timeout
        while True:
            start = self.buf.find(b"\xff\x5a")
            if start >= 0 and len(self.buf) >= start + 9:
                size = struct.unpack_from(">H", self.buf, start + 2)[0]
                if size < 9 or checksum(self.buf[start:start + 8]) != self.buf[start + 8]:
                    self.buf = self.buf[start + 2:]
                    continue
                if len(self.buf) >= start + size:
                    p, self.buf = self.buf[start:start + size], self.buf[start + size:]
                    return p[4], p[5], p[6], p[9:-1]
            if time.monotonic() > end or not self.running:
                return None
            try:
                self.buf += bytes(self.dev.read(self.ep_in, 512, 200))
            except usb.core.USBTimeoutError:
                pass

    def connect(self):
        self.dev.write(self.ep_out, HELLO, 2000)
        p = self._next(4)
        while p and not p[0] & SYN:
            p = self._next(4)
        if not p:
            raise CameraError("no answer to the handshake: unplug the camera, plug it back in and try again")
        self.peer, params = p[1], p[3]
        self.session = params[10]                       # id of the control session
        self._packet(SYN | ACK, self.seq, self.peer, 0, params)      # accept the camera's settings
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        """Acknowledge what the camera sends, for as long as the link is open."""
        while self.running:
            try:
                p = self._next(1)
            except usb.core.USBError:
                time.sleep(0.05)
                continue
            if not p:
                continue
            ctrl, seq, ack, payload = p
            if ctrl & ACK:
                self.acked.put(ack)
            if payload:
                new = seq != self.peer
                self.peer = seq
                try:
                    self._packet(ACK, self.seq, seq)
                except usb.core.USBError:
                    pass
                if new:
                    self.messages.put(payload)

    def send(self, message, *params):
        """Send a control message; params are (id, bytes)."""
        body = b"".join(struct.pack(">HH", 4 + len(d), i) + d for i, d in params)
        self.seq = (self.seq + 1) & 0xFF
        self._packet(ACK, self.seq, self.peer, self.session, struct.pack(">HHH", 0x4040, 6 + len(body), message) + body)
        end = time.monotonic() + 3
        while time.monotonic() < end:
            try:
                if self.acked.get(timeout=0.2) == self.seq:
                    return
            except queue.Empty:
                pass
        raise CameraError(f"message {message:#06x} was not acknowledged")

    def expect(self, message, timeout=3):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                p = self.messages.get(timeout=0.2)
            except queue.Empty:
                continue
            if len(p) >= 6 and struct.unpack_from(">H", p, 4)[0] == message:
                return p[6:]
        raise CameraError(f"the camera did not send message {message:#06x}")


class Camera:
    """with Camera() as cam: cam.start("low"); ...  Raw video goes to on_video(bytes) from a background thread."""

    def __init__(self, on_video=lambda data: None, bus=None):
        match = {"idVendor": VID, "idProduct": PID}
        if bus is not None:
            match["bus"] = bus
        self.dev = usb.core.find(**match)
        if self.dev is None:
            raise CameraError("camera not found")
        self.on_video, self.running, self.replies = on_video, False, queue.Queue()
        self.link = self.reader = None
        try:
            self._connect()
        except Exception:
            self.close()
            raise

    def _connect(self):
        d = self.dev
        # The same USB ID is used by some endoscopes, so check the interface names before sending anything
        ctl, data = usb.util.find_descriptor(d[0], bInterfaceNumber=0), \
            usb.util.find_descriptor(d[0], bInterfaceNumber=1, bAlternateSetting=1)
        if data is None or not (usb.util.get_string(d, data.iInterface) or "").startswith("com.topdon."):
            raise CameraError("this USB device is not a TC002C")
        ep = lambda i, way: next(e.bEndpointAddress for e in i if e.bEndpointAddress & 0x80 == way)
        d.reset()
        time.sleep(0.3)
        usb.util.claim_interface(d, 0)
        self.link = link = Link(d, ep(ctl, 0), ep(ctl, 0x80))
        link.connect()
        link.send(0xAA00); link.expect(0xAA01)                            # ask for its certificate
        link.send(0xAA02, (0, os.urandom(32))); link.expect(0xAA03)       # challenge; the answer is not verified
        link.send(0xAA05)                                                 # authentication succeeded
        link.send(0x1D00); link.expect(0x1D01)                            # ask it to identify itself
        link.send(0x1D02)                                                 # identification accepted
        usb.util.claim_interface(d, 1)
        d.set_interface_altsetting(1, 1)                                  # opens the app's data channel
        self.ep_out, self.ep_in, self.running = ep(data, 0), ep(data, 0x80), True
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        while self.running:
            try:
                b = bytes(self.dev.read(self.ep_in, 16384, 100))
            except usb.core.USBTimeoutError:
                continue
            except usb.core.USBError:
                time.sleep(0.02)
                continue
            if len(b) >= 512 and b[0] == 6 and b[1] & 0x80:
                self.on_video(b)
            else:
                self.replies.put(b)

    def command(self, text, timeout=0.1):
        """Send one command (hex text) on the data channel and return the reply, or None."""
        while not self.replies.empty():
            self.replies.get()
        self.dev.write(self.ep_out, bytes.fromhex(text), 1000)
        try:
            return self.replies.get(timeout=timeout)
        except queue.Empty:
            return None

    def start(self, range_="low"):
        """Load the app's settings for a range and start video. Also switches range. -> commands without a reply"""
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "settings.json")) as f:
            steps = json.load(f)[range_]
        self.command(STOP)
        missing = 0
        for gap, text in steps:                         # the last one is START
            t = time.monotonic()
            missing += self.command(text) is None
            time.sleep(max(0, gap - (time.monotonic() - t)))
        return missing

    def shutter(self, closed):
        first, second = SHUTTER_CLOSE if closed else SHUTTER_OPEN
        self.command(first, 0.02)
        time.sleep(0.06)
        self.command(second, 0.02)

    def close(self):
        if self.running:
            try:
                self.command(STOP)
            except usb.core.USBError:
                pass
            self.running = False
            self.reader.join()
        if self.link:
            self.link.running = False
            time.sleep(0.3)
        usb.util.dispose_resources(self.dev)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def main():
    p = argparse.ArgumentParser(description="Record raw video from a TC002C")
    p.add_argument("out")
    p.add_argument("--range", default="low", choices=["low", "high"])
    p.add_argument("--seconds", type=float, default=4)
    p.add_argument("--bus", type=int, help="USB bus number, if there is more than one")
    a = p.parse_args()
    with open(a.out, "wb") as f:
        lock, size = threading.Lock(), [0]

        def record(kind, data):                         # time, kind (3 video, 4 note), length, data
            with lock:
                f.write(struct.pack("<dBI", time.time(), kind, len(data)) + data)
                size[0] += len(data)
        with Camera(lambda b: record(3, b), a.bus) as cam:
            print("connected")
            missing = cam.start(a.range)
            print(f"{a.range} range, video started, {missing} commands without a reply")
            time.sleep(0.9)
            cam.shutter(True)
            time.sleep(0.35); record(4, b"shutter closed"); time.sleep(0.35); record(4, b"shutter opening")
            cam.shutter(False)
            time.sleep(0.4); record(4, b"scene"); time.sleep(a.seconds); record(4, b"scene end")
        print(f"{size[0] / 1e6:.1f} MB saved to {a.out}")


if __name__ == "__main__":
    try:
        main()
    except CameraError as e:
        raise SystemExit(f"error: {e}")
