#!/bin/bash
# Copyright (C) 2026 Matterny
# SPDX-License-Identifier: GPL-3.0-or-later
# Test relay.py without a phone, on a virtual USB port. Run as root with the dummy_hcd kernel module loaded.
# First a fake camera that echoes everything, then the real camera streaming through the relay.
cd "$(dirname "$0")"; for b in /sys/bus/usb/devices/usb*; do grep -qi dummy $b/product && B=$(cat $b/busnum); done
[ -n "$B" ] || { echo "load dummy_hcd first"; exit 1; }
relay() { timeout 60 python3 relay.py --udc dummy_udc.0 --once $1 > relay_test.log 2>&1 & sleep 3; }
finish() { sleep 1; kill -TERM $(cat /run/tc002-relay.pid); wait; echo "--- relay log"; grep -v control relay_test.log | tail -12; }
echo "### fake camera"; relay --fake; timeout 40 python3 test_phone.py $B; finish
echo "### real camera"; relay; timeout 40 python3 ../tc002c.py --bus $B --seconds 2 through_relay.tc2; finish
