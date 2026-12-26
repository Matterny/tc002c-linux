#!/bin/bash
# Copyright (C) 2026 Matterny
# SPDX-License-Identifier: GPL-3.0-or-later
# relay_mode.sh on|off - a Raspberry Pi 4's USB-C port as a device, low power, relay starts at boot; or undo it exactly. Then reboot.
set -e; HERE=$(cd "$(dirname "$0")" && pwd); C=${CONFIG:-/boot/firmware/config.txt}; B=$C.before-relay; U=/etc/systemd/system/tc002-relay.service
case "$1" in
on) [ -e $B ] && { echo "already on"; exit 1; }
    cp $C $B; sed -i 's/^dtoverlay=vc4-kms-v3d/#&/; s/^dtparam=audio=on/#&/; s/^\(camera\|display\)_auto_detect=1/#&/' $C   # no display, sound
    cat >> $C <<'E'

[all]
# TC002 relay mode (relay_mode.sh off restores the old file)
dtoverlay=dwc2,dr_mode=peripheral
dtoverlay=disable-bt
arm_boost=0
arm_freq=1000
initial_turbo=0
hdmi_blanking=2
E
    sync; [ -n "$CONFIG" ] && exit 0
    cat > $U <<E
[Unit]
Description=TC002C relay between the iPhone and the camera
ConditionPathExistsGlob=/sys/class/udc/*
[Service]
WorkingDirectory=$HERE
ExecStart=/usr/bin/python3 relay.py
Restart=on-failure
RestartSec=3
[Install]
WantedBy=multi-user.target
E
    systemctl daemon-reload; systemctl enable tc002-relay; sync; echo "Relay mode set. Reboot to apply.";;
off) [ -e $B ] || { echo "not on"; exit 1; }
    cp $B $C; rm $B; sync; [ -n "$CONFIG" ] && exit 0
    systemctl disable --now tc002-relay 2>/dev/null || true; rm -f $U; systemctl daemon-reload; sync; echo "Normal mode set. Reboot to apply.";;
*) echo "use: relay_mode.sh on|off"; exit 1;;
esac
