# Copyright (C) 2026 Matterny
# SPDX-License-Identifier: GPL-3.0-or-later
"""Plays the phone against the relay's virtual copy of the camera: test_phone.py BUS   (see run_test.sh)"""
import os, struct, sys, time
import usb.core, usb.util
d = usb.core.find(idVendor=0x2ce3, idProduct=0x3828, bus=int(sys.argv[1])); assert d, "no virtual camera"
eps = {(i.bInterfaceNumber, e.bEndpointAddress >> 7): e.bEndpointAddress for i in d.get_active_configuration() for e in i}
print("interfaces:", [usb.util.get_string(d, i.iInterface) for i in d.get_active_configuration()])
m = {0x05: eps[0, 0], 0x86: eps[0, 1], 0x82: eps[1, 1], 0x07: eps[1, 0]}
d.set_configuration(); time.sleep(0.3)          # a second setup must not be mistaken for a channel switch
usb.util.claim_interface(d, 0); usb.util.claim_interface(d, 1); time.sleep(0.5); bad = 0
print("control in:", bytes(d.ctrl_transfer(0xC1, 0x51, 0, 0, 10)))
d.ctrl_transfer(0x41, 0x52, 1, 0, b"hello"); print("control out:", bytes(d.ctrl_transfer(0xC1, 0x53, 0, 0, 5)))
try: d.ctrl_transfer(0xC1, 0x7f, 0, 0, 4); print("control refuse: WRONG, accepted")
except usb.core.USBError as e: print("control refuse: ok,", e)
def echo(o, i, n):
    global bad
    x = os.urandom(n); d.write(m[o], x, 3000); y = b""
    while len(y) < n: y += bytes(d.read(m[i], n - len(y) if (n - len(y)) % 512 == 0 else (n - len(y)) // 512 * 512 + 512, 3000))
    if x != y: bad += 1; print("MISMATCH", hex(o), n, len(y))
for n in (1, 6, 9, 511, 512, 513, 1024, 5000, 8192, 16383): echo(0x05, 0x86, n)
d.set_interface_altsetting(1, 1); time.sleep(0.3)
for n in (1, 6, 9, 511, 512, 513, 1024, 5000, 8192, 16383): echo(0x07, 0x82, n)
for n in (9, 512, 700): echo(0x05, 0x86, n)
for a in (0, 1, 0, 1): d.set_interface_altsetting(1, a); time.sleep(0.2)
echo(0x07, 0x82, 777)
t = time.time(); N = 200
for _ in range(N): echo(0x07, 0x82, 16000)
print("mismatches:", bad, " data channel %.1f MB/s each way" % (N * 16000 / 1e6 / (time.time() - t)))

d.write(m[0x07], b"STREAM", 3000); t = time.time(); got = bytearray(); want = 3000 * 16384
while len(got) < want: got += d.read(m[0x82], 65536, 5000)
ok = all(got[i * 16384:(i + 1) * 16384] == struct.pack("<I", i) * 4096 for i in range(3000))
print("video test: %d MB, %s, %.0f MB/s" % (want // 1000000, "all correct" if ok and len(got) == want else "CORRUPT", want / 1e6 / (time.time() - t)))
