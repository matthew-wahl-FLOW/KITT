#!/bin/sh
# Starts the KITT Link Monitor. Used by kitt-link-monitor.desktop, which passes --gui for the
# graphical window; without --gui it runs in the terminal it was started from. Nothing restarts it:
# once closed it stays closed until it is started again (menu, login, or this script).
# Read-only: the monitor never opens a serial port or writes to a board. Not a safety device.
#
# The repo is found from this script's own location, so the checkout can live anywhere.
# Extra arguments are passed to the monitor (for example --compact or --demo).

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
cd "$REPO" || exit 1

# One graphical window at a time: a second copy could not listen on the tap socket anyway.
if [ "${1:-}" = "--gui" ] && pgrep -u "$(id -u)" -f '^python3 -m services[.]pi_services[.]link_monitor --gui' >/dev/null; then
    echo "KITT Link Monitor is already open." >&2
    exit 0
fi

# In a terminal, title the window.
if [ -t 1 ]; then
    printf '\033]0;KITT LINK\007'
fi

python3 -m services.pi_services.link_monitor "$@"
status=$?
if [ "$status" -ne 0 ] && [ -t 1 ]; then
    # Keep the error on screen for a moment in a terminal window.
    echo
    echo "KITT Link Monitor exited with status $status."
    sleep 10
fi
exit "$status"
