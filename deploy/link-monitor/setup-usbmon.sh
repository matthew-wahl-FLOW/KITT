#!/bin/sh
# One-time setup so KITT LINK can see the CSB1's USB traffic, whichever program has the port open
# (KITT itself, DecoderPro while programming, or any other program). Run it yourself, from the desktop user:
#
#     sudo sh deploy/link-monitor/setup-usbmon.sh          # set up
#     sudo sh deploy/link-monitor/setup-usbmon.sh --undo   # remove it again
#
# What it does (nothing else):
#   1. /etc/modules-load.d/kitt-usbmon.conf  loads the kernel's USB monitor (usbmon) at boot
#   2. /etc/udev/rules.d/99-kitt-usbmon.rules lets your user's own group read /dev/usbmonN (0640)
#   3. loads usbmon now and applies the rule
#
# usbmon is a passive copy: it changes nothing on any USB link. The monitor opens /dev/usbmonN
# read-only and keeps only the CSB1 adapter's traffic. Be aware that anything running as your user
# can then read ALL USB traffic on the Pi, including what a USB keyboard types. Undo removes it.
# No package is installed.
set -eu

[ "$(id -u)" -eq 0 ] || { echo "run with sudo" >&2; exit 1; }
user="${SUDO_USER:-}"
[ -n "$user" ] && [ "$user" != root ] || { echo "run with sudo from the desktop user, not as root" >&2; exit 1; }
group="$(id -gn "$user")"
modules=/etc/modules-load.d/kitt-usbmon.conf
rules=/etc/udev/rules.d/99-kitt-usbmon.rules

if [ "${1:-}" = "--undo" ]; then
    rm -f "$modules" "$rules"
    udevadm control --reload
    modprobe -r usbmon 2>/dev/null || echo "usbmon is in use; it unloads at the next reboot"
    echo "removed: KITT LINK can no longer read the CSB1's USB traffic"
    exit 0
fi

printf 'usbmon\n' > "$modules"
cat > "$rules" <<EOF
# KITT LINK: read-only USB capture of the CSB1 link for $user (deploy/link-monitor/setup-usbmon.sh)
SUBSYSTEM=="usbmon", KERNEL=="usbmon[0-9]*", GROUP="$group", MODE="0640"
EOF
udevadm control --reload
modprobe usbmon
udevadm trigger --subsystem-match=usbmon --action=add
udevadm settle
ls -l /dev/usbmon*
echo "done: KITT LINK picks this up within a few seconds, no restart needed"
