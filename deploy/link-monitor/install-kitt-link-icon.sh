#!/bin/sh
# Install the KITT-LINK desktop icon (a Sasquatch walking in front of snowy peaks) under the icon
# name "kitt-link", so any .desktop file with Icon=kitt-link shows it. Only installs the icon into
# ~/.local/share/icons; it does not edit any .desktop file.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
icons="$HOME/.local/share/icons/hicolor"
mkdir -p "$icons/scalable/apps"
cp "$here/kitt-link-icon.svg" "$icons/scalable/apps/kitt-link.svg"
for n in 48 64 128; do
    mkdir -p "$icons/${n}x${n}/apps"
    cp "$here/icon/kitt-link-$n.png" "$icons/${n}x${n}/apps/kitt-link.png"
done
[ -f "$icons/index.theme" ] || cp /usr/share/icons/hicolor/index.theme "$icons/index.theme" 2>/dev/null || true
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t "$icons" >/dev/null 2>&1 || true
fi
echo "Installed icon kitt-link in $icons"
