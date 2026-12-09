#!/bin/sh
# Starts the KITT Link Monitor. Used by kitt-link-monitor.desktop, which passes --gui for the
# graphical window; without --gui it runs in the terminal it was started from.
# Read-only: the monitor never opens a serial port or writes to a board. Not a safety device.
#
# The repo is found from this script's own location, so the checkout can live anywhere.
# Extra arguments are passed to the monitor (for example --compact or --demo).

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
cd "$REPO" || exit 1

# In a terminal, title the window (lxterminal --title cannot carry a space through lwrespawn).
if [ -t 1 ]; then
    printf '\033]0;KITT LINK\007'
fi

python3 -m services.pi_services.link_monitor "$@"
status=$?
if [ "$status" -ne 0 ]; then
    # Keep the error on screen and slow down lwrespawn's restart loop.
    echo
    echo "KITT Link Monitor exited with status $status. Restarting in 10 s."
    sleep 10
fi
exit "$status"
