#!/bin/sh
# SPDX-License-Identifier: MIT
# Example: install the Pixel 6 retro wallpapers (native palettes) into a root
# file system, so GNOME Settings / Phosh can offer them.
#   install.sh [ROOT]      (default ROOT=/)
# Other palettes work the same way: copy pixel6/<design>-<palette>[-dark].png
# and point the XML (or gsettings) at them. Choosing one by hand, for example:
#   gsettings set org.gnome.desktop.background picture-uri \
#     file:///usr/share/backgrounds/pixelbian/retro/tidewater-blue.png
#   gsettings set org.gnome.desktop.background picture-uri-dark \
#     file:///usr/share/backgrounds/pixelbian/retro/tidewater-blue-dark.png
set -eu
ROOT=${1:-/}
HERE=$(cd "$(dirname "$0")" && pwd)
DEST="$ROOT/usr/share/backgrounds/pixelbian/retro"
install -d "$DEST" "$ROOT/usr/share/gnome-background-properties"
for f in $(sed -n 's|.*<filename\(-dark\)\{0,1\}>/usr/share/backgrounds/pixelbian/retro/\([^<]*\)<.*|\2|p' \
        "$HERE/pixelbian-retro.xml"); do
    install -m644 "$HERE/pixel6/$f" "$DEST/$f"
done
install -m644 "$HERE/pixelbian-retro.xml" "$ROOT/usr/share/gnome-background-properties/"
