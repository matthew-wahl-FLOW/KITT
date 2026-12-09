#!/bin/sh
# Starts the KITT Link Monitor in its terminal window. Used by kitt-link-monitor.desktop.
# Read-only: the monitor never opens a serial port or writes to a board. Not a safety device.
#
# The repo is found from this script's own location, so the checkout can live anywhere.
# Extra arguments are passed to the monitor (for example --compact or --demo).

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
cd "$REPO" || exit 1

# lxterminal --title cannot carry a space through lwrespawn (it splits its arguments), so set the
# window title here with an xterm title escape.
printf '\033]0;KITT LINK\007'

python3 -m services.pi_services.link_monitor "$@"
status=$?
if [ "$status" -ne 0 ]; then
    # Keep the error on screen and slow down lwrespawn's restart loop.
    echo
    echo "KITT Link Monitor exited with status $status. Restarting in 10 s."
    sleep 10
fi
exit "$status"
