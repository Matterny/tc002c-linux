#!/usr/bin/env python3
# Copyright (C) 2026 Matterny
# SPDX-License-Identifier: GPL-3.0-or-later
"""USB relay: iPhone <-> this Linux board (pretends to be the TC002C) <-> real TC002C, recording both ways.
Run as root:  relay.py [--udc NAME] [--cam-bus 1] [--fake] [--once]
Captures go to ./captures/relay_*.bin (all data) and .txt (events and app->camera data).
.bin record: <d time><B stream><I length> + data. Streams: 0 iap phone->cam, 1 iap cam->phone,
2 ea phone->cam, 3 ea cam->phone, 4 control/event note (text). It forwards bytes unchanged and adds no commands."""
import argparse, os, queue, signal, struct, subprocess, sys, threading, time
import usb.core, usb.util

VID, PID = 0x2ce3, 0x3828
G = "/sys/kernel/config/usb_gadget/tc002"
MNT = {"iap": "/dev/ffs-iap", "ea": "/dev/ffs-ea"}
CAP_LIMIT = 1500 * 1024 * 1024
CHUNK = 16384
PKT = 512          # high-speed bulk packet; reading one at a time keeps packet boundaries exact
PIDFILE = "/run/tc002-relay.pid"
T0 = time.time()

def sh(*a, check=True):
    return subprocess.run(a, check=check, stderr=None if check else subprocess.DEVNULL)
def put(path, val):
    with open(path, "w") as f: f.write(val)

# ---------- gadget (the copy of the camera) ----------
def teardown():
    if os.path.isdir(G):
        try: put(G + "/UDC", "\n")
        except OSError: pass
    for m in MNT.values():
        if os.path.ismount(m): sh("umount", m, check=False)
    if os.path.isdir(G):
        for n in MNT:
            if os.path.islink(f"{G}/configs/c.1/ffs.{n}"): os.unlink(f"{G}/configs/c.1/ffs.{n}")
        for d in ["configs/c.1", "functions/ffs.iap", "functions/ffs.ea", "strings/0x409", ""]:
            try: os.rmdir(f"{G}/{d}")
            except OSError: pass

def camera_strings(bus):
    d = usb.core.find(idVendor=VID, idProduct=PID, bus=bus)
    if d is None: raise SystemExit("camera not found on USB bus %d" % bus)
    s = dict(manufacturer=d.manufacturer, product=d.product, serialnumber=d.serial_number); usb.util.dispose_resources(d)
    return s

def setup(a):
    names = dict(manufacturer="TOPDON", product="TC002", serialnumber="0") if a.fake else camera_strings(a.cam_bus)
    sh("modprobe", "libcomposite"); sh("modprobe", "usb_f_fs")
    teardown()
    os.makedirs(G + "/strings/0x409"); os.makedirs(G + "/configs/c.1")
    for k, v in dict(idVendor=hex(VID), idProduct=hex(PID), bcdDevice="0x0002", bcdUSB="0x0200", bDeviceClass="0xef",
                     bDeviceSubClass="0x02", bDeviceProtocol="0x01", max_speed="high-speed").items(): put(f"{G}/{k}", v)
    for k, v in names.items():
        put(f"{G}/strings/0x409/{k}", v)
    put(G + "/configs/c.1/bmAttributes", "0x80"); put(G + "/configs/c.1/MaxPower", "100")
    for n, m in MNT.items():
        os.makedirs(f"{G}/functions/ffs.{n}"); os.makedirs(m, exist_ok=True)
        sh("mount", "-t", "functionfs", n, m)
        os.symlink(f"{G}/functions/ffs.{n}", f"{G}/configs/c.1/ffs.{n}")

def descriptors(n):
    def intf(alt, eps, proto): return struct.pack("<9B", 9, 4, 0, alt, eps, 0xff, 0xf0, proto, 1)
    def ep(a, size): return struct.pack("<BBBBHB", 7, 5, a, 2, size, 0)
    def speed(size):
        if n == "iap": return [intf(0, 2, 0), ep(0x01, size), ep(0x82, size)]
        return [intf(0, 0, 1), intf(1, 2, 1), ep(0x81, size), ep(0x02, size)]
    fs, hs = speed(64), speed(512)
    flags = 1 | 2 | (64 if n == "iap" else 0)          # full speed, high speed, all control recipients
    body = struct.pack("<II", len(fs), len(hs)) + b"".join(fs + hs)
    desc = struct.pack("<III", 3, 12 + len(body), flags) + body
    s = {"iap": b"iAP Interface\0", "ea": b"com.topdon.tios1\0"}[n]
    return desc, struct.pack("<IIIIH", 2, 18 + len(s), 1, 1, 0x409) + s

# ---------- recording ----------
class Rec:
    def __init__(s):
        os.makedirs("captures", exist_ok=True)
        s.base = time.strftime("captures/relay_%Y%m%d_%H%M%S"); s.q = queue.Queue(); s.n = [0] * 5; s.size = 0
        s.b = open(s.base + ".bin", "wb"); s.t = open(s.base + ".txt", "w", buffering=1)
        threading.Thread(target=s.run, daemon=True).start()
    def add(s, stream, data): s.q.put((time.time(), stream, bytes(data)))
    def note(s, text): s.add(4, text.encode()); print(f"{time.time()-T0:8.3f} {text}", flush=True)
    def run(s):
        while True:
            t, k, d = s.q.get(); s.n[k] += len(d)
            if k != 3 or s.size < CAP_LIMIT:
                s.b.write(struct.pack("<dBI", t, k, len(d)) + d); s.size += len(d)
            if k == 4: s.t.write(f"{t-T0:9.4f} -- {d.decode()}\n")
            elif k in (0, 2) or (k == 1) or s.n[3] < 20000:
                s.t.write(f"{t-T0:9.4f} {['iap>cam','iap<cam','EA >cam','EA <cam'][k]} {len(d):6d} {d[:256].hex(' ')}\n")
            if s.q.empty(): s.b.flush()
    def close(s):
        end = time.time() + 5
        while not s.q.empty() and time.time() < end: time.sleep(0.05)
        time.sleep(0.1); s.b.flush(); s.t.flush()

# ---------- the camera ----------
class Cam:
    def __init__(s, bus):
        s.d = usb.core.find(idVendor=VID, idProduct=PID, bus=bus)
        if s.d is None: raise SystemExit("camera not found on USB bus %d" % bus)
    def start(s):
        s.d.reset(); time.sleep(0.3)
        try: s.d.get_active_configuration()
        except usb.core.USBError: s.d.set_configuration()
        usb.util.claim_interface(s.d, 0); usb.util.claim_interface(s.d, 1)
    def alt(s, a): s.d.set_interface_altsetting(1, a)
    def read(s, ep):
        """-> (data, ended with an empty packet). Control: one packet. Video: big reads, handed over after 50 ms."""
        if ep == 0x86: return bytes(s.d.read(ep, PKT, 0)), False
        t = time.monotonic()
        try: d = bytes(s.d.read(ep, CHUNK, 50))
        except usb.core.USBTimeoutError: return None, False
        return d, len(d) % PKT == 0 and len(d) < CHUNK and time.monotonic() - t < 0.049
    def write(s, ep, data): s.d.write(ep, data, 3000)
    def ctrl(s, *a): return s.d.ctrl_transfer(*a, timeout=2000)

class FakeCam:
    """Test stand-in: echoes whatever arrives on each channel."""
    def __init__(s): s.q = {0x86: queue.Queue(), 0x82: queue.Queue()}
    def start(s): pass
    def alt(s, a): pass
    def read(s, ep): return s.q[ep].get(), False
    def write(s, ep, data):
        if bytes(data) == b"STREAM":                # like video: 48 MB in big blocks
            for i in range(3000): s.q[0x82].put(struct.pack("<I", i) * (CHUNK // 4))
        else: s.q[{0x05: 0x86, 0x07: 0x82}[ep]].put(bytes(data))
    def ctrl(s, rt, rq, val, idx, x):
        if rq == 0x51: return b"control-ok"[:x]
        if rq == 0x52: s.got = bytes(x); return len(x)
        if rq == 0x53: return s.got
        raise usb.core.USBError("fake: stall")

# ---------- the relay ----------
class Relay:
    def __init__(s, a):
        s.a = a; s.rec = Rec(); s.cam = FakeCam() if a.fake else Cam(a.cam_bus)
        s.iap_on = threading.Event(); s.alt1 = threading.Event(); s.started = False; s.off_at = None; s.alt = 0; s.config_t = 0.0; s.lock = threading.Lock()
        s.fd = {}
        for n, m in MNT.items():
            s.fd[n] = os.open(m + "/ep0", os.O_RDWR)
            for blob in descriptors(n): os.write(s.fd[n], blob)
        s.iap_out, s.iap_in = (os.open(MNT["iap"] + f"/ep{i}", os.O_RDWR) for i in (1, 2))
        s.ea_in, s.ea_out = (os.open(MNT["ea"] + f"/ep{i}", os.O_RDWR) for i in (1, 2))
        for f, args in [(s.events, ("iap",)), (s.events, ("ea",)), (s.to_cam, (s.iap_out, 0x05, 0, s.iap_on)),
                        (s.to_cam, (s.ea_out, 0x07, 2, s.alt1)), (s.from_cam, (0x86, s.iap_in, 1, s.iap_on)),
                        (s.from_cam, (0x82, s.ea_in, 3, s.alt1))]:
            threading.Thread(target=f, args=args, daemon=True).start()
        put(G + "/UDC", a.udc); s.rec.note(f"ready on {a.udc}, capture {s.rec.base}")

    def to_cam(s, fd, ep, k, gate):
        while True:
            try: d = os.read(fd, PKT)
            except OSError as e: time.sleep(0.01); continue        # link reset or interface switched
            if k == 2 and not gate.wait(0.5): s.rec.note("phone is using the data channel: opening it"); s.set_alt(1)
            gate.wait(); s.rec.add(k, d)
            try: s.cam.write(ep, d)
            except (usb.core.USBError, ValueError) as e: s.rec.note(f"write to camera ep {ep:#x} failed: {e}")

    def from_cam(s, ep, fd, k, gate):
        q = queue.Queue()
        def writer():
            while True:
                d, zlp = q.get()
                for attempt in range(50):
                    try:
                        os.write(fd, d)
                        if zlp and d: os.write(fd, b"")
                        break
                    except OSError as e:
                        if attempt == 49: s.rec.note(f"dropped {len(d)} bytes for phone, stream {k}: {e}")
                        time.sleep(0.01)
        threading.Thread(target=writer, daemon=True).start()
        fails = 0
        while True:
            gate.wait()
            try: d, zlp = s.cam.read(ep); fails = 0
            except (usb.core.USBError, ValueError) as e:
                fails += 1
                if fails <= 3: s.rec.note(f"read from camera ep {ep:#x}: {e}")
                time.sleep(0.05); continue
            if d is None: continue
            s.rec.add(k, d); q.put((d, zlp))

    def events(s, n):
        names = ["BIND", "UNBIND", "ENABLE", "DISABLE", "SETUP", "SUSPEND", "RESUME"]
        while True:
            try: buf = os.read(s.fd[n], 12 * 4)
            except OSError as e: s.rec.note(f"{n} ep0: {e}"); time.sleep(0.05); continue
            for o in range(0, len(buf), 12):
                t = buf[o + 8]; s.rec.note(f"{n} {names[t]}")
                if t == 4: s.control(s.fd[n], buf[o:o + 8])
                elif n == "iap" and t == 2:
                    s.off_at = None; s.config_t = time.time()
                    if not s.started:
                        s.started = True; s.cam.start(); s.rec.note("camera restarted and connected"); s.iap_on.set()
                elif n == "iap" and t in (1, 3) and s.started: s.off_at = time.time()
                elif n == "ea" and t == 2:
                    # Setup enables both interfaces together (alt 0). Alone, it is the phone switching the data channel.
                    now = time.time(); time.sleep(0.03)
                    s.set_alt(0 if abs(s.config_t - now) < 0.1 else 1 - s.alt)
                elif n == "ea" and t in (1, 3): s.set_alt(0)

    def set_alt(s, a):
        with s.lock:
            if a == s.alt: return
            s.iap_on.wait(); s.alt1.clear()
            if a == 0: time.sleep(0.06)                 # let a pending 50 ms read finish
            try: s.cam.alt(a)
            except usb.core.USBError as e: s.rec.note(f"camera alt {a} failed: {e}")
            s.alt = a; s.rec.note(f"data channel alt {a}")
            if a: s.alt1.set()

    def control(s, fd, raw):
        rt, rq, val, idx, ln = struct.unpack("<BBHHH", raw); s.rec.note("control " + raw.hex(" "))
        s.iap_on.wait(3)
        try:
            if rt & 0x80:
                d = bytes(s.cam.ctrl(rt, rq, val, idx, ln)); s.rec.note("control reply " + d.hex(" ")); os.write(fd, d)
            else:
                d = os.read(fd, ln) if ln else b""
                if d: s.rec.note("control data " + d.hex(" "))
                s.cam.ctrl(rt, rq, val, idx, d)
                if not ln: os.read(fd, 0)
        except (usb.core.USBError, OSError) as e:
            s.rec.note(f"control refused by camera: {e}")
            try: os.read(fd, 0) if rt & 0x80 else os.write(fd, b"")     # wrong direction = stall
            except OSError: pass

def child(a):
    r = Relay(a); stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set()); signal.signal(signal.SIGINT, lambda *_: stop.set())
    while not stop.wait(0.5):
        if r.off_at and time.time() - r.off_at > 5: r.rec.note("phone disconnected"); break
    r.rec.note("bytes: iap>cam %d, iap<cam %d, EA>cam %d, EA<cam %d" % tuple(r.rec.n[:4])); r.rec.close()
    try: put(G + "/UDC", "\n")
    except OSError: pass
    os._exit(0)

def main():
    p = argparse.ArgumentParser(); p.add_argument("--udc"); p.add_argument("--cam-bus", type=int, default=1)
    p.add_argument("--fake", action="store_true"); p.add_argument("--once", action="store_true"); a = p.parse_args()
    if not a.udc:
        u = os.listdir("/sys/class/udc") if os.path.isdir("/sys/class/udc") else []
        if not u: raise SystemExit("no USB device port: the USB port is not in device mode")
        a.udc = u[0]
    stop = []; pid = 0
    def term(*_):
        stop.append(1)
        if pid:
            try: os.kill(pid, signal.SIGTERM)
            except ProcessLookupError: pass
    signal.signal(signal.SIGTERM, term); signal.signal(signal.SIGINT, term)
    put(PIDFILE, str(os.getpid())); rc = 0
    while not stop:
        setup(a); pid = os.fork()
        if pid == 0:
            try: child(a)
            except BaseException as e: print("relay failed:", repr(e), flush=True); os._exit(1)
        rc = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]); teardown()
        if a.once or rc: break
        time.sleep(1)
    sys.exit(rc)

if __name__ == "__main__": main()
