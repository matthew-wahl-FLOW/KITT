#!/bin/sh
# Writes the systemd user unit kitt-mega-feed.service for this checkout (or the one given with --repo).
#
# It only writes the unit file and reloads your user systemd. It does NOT enable or start the service,
# and it never opens the Mega's port. The owner enables it afterwards (docs/link-monitor.md):
#   systemctl --user enable --now kitt-mega-feed.service
#
# Usage: install-mega-feed.sh [--repo PATH] [--dest DIR] [--no-reload]
#   --repo PATH   the KITT checkout mega_feed runs from (default: the checkout holding this script)
#   --dest DIR    where to write the unit (default: ${XDG_CONFIG_HOME:-~/.config}/systemd/user)
#   --no-reload   do not run "systemctl --user daemon-reload" (used by the tests)

set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../.." && pwd)
DEST="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
RELOAD=1

while [ $# -gt 0 ]; do
    case "$1" in
        --repo) REPO=$(cd "$2" && pwd); shift 2 ;;
        --dest) DEST=$2; shift 2 ;;
        --no-reload) RELOAD=0; shift ;;
        -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
        *) echo "install-mega-feed: unknown argument $1" >&2; exit 2 ;;
    esac
done

if [ ! -f "$REPO/services/pi_services/mega_feed.py" ]; then
    echo "install-mega-feed: $REPO has no services/pi_services/mega_feed.py; not installed." >&2
    exit 1
fi
case "$REPO" in
    *[!A-Za-z0-9/._-]*)
        echo "install-mega-feed: the path $REPO has characters systemd would misread; not installed." >&2
        exit 1 ;;
esac

mkdir -p "$DEST"
sed "s|@REPO@|$REPO|g" "$HERE/kitt-mega-feed.service" > "$DEST/kitt-mega-feed.service.tmp"
mv "$DEST/kitt-mega-feed.service.tmp" "$DEST/kitt-mega-feed.service"
echo "Wrote $DEST/kitt-mega-feed.service (mega_feed runs from $REPO)."

if [ "$RELOAD" -eq 1 ]; then
    systemctl --user daemon-reload
fi

echo "Not enabled or started. To start it now and at every login:"
echo "  systemctl --user enable --now kitt-mega-feed.service"
