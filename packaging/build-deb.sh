#!/usr/bin/env bash
# Build a .deb for Debian and Ubuntu.
#
# Deliberately hand-rolled rather than dh-python: Tuckbox is a single
# pure-Python package with no pip dependencies, so the whole job is
# copying a directory into dist-packages and writing a control file.
# Needs only dpkg-deb, which is on every Debian-family machine.
set -euo pipefail

cd "$(dirname "$0")/.."
ROOT=$(pwd)
VERSION=$(python3 - <<'VER'
import pathlib, re
text = pathlib.Path("tuckbox/__init__.py").read_text()
match = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', text, re.M)
if not match:
    raise SystemExit("could not find __version__ in tuckbox/__init__.py")
print(match.group(1))
VER
)
ARCH=all
STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT

PKG="$STAGE/tuckbox_${VERSION}_${ARCH}"
SITE="$PKG/usr/lib/python3/dist-packages"

mkdir -p "$PKG/DEBIAN" "$SITE" "$PKG/usr/bin" \
         "$PKG/usr/share/applications" \
         "$PKG/usr/share/icons/hicolor/scalable/apps" \
         "$PKG/usr/share/doc/tuckbox"

cp -r tuckbox "$SITE/tuckbox"
find "$SITE/tuckbox" -name '__pycache__' -prune -exec rm -rf {} + 2>/dev/null || true

cat > "$PKG/usr/bin/tuckbox" <<'LAUNCH'
#!/usr/bin/env python3
import sys
from tuckbox.cli import main
sys.exit(main())
LAUNCH
chmod 0755 "$PKG/usr/bin/tuckbox"

cp packaging/io.tuckbox.Tuckbox.desktop "$PKG/usr/share/applications/"
sed -i 's|^Exec=.*|Exec=tuckbox manage|' \
    "$PKG/usr/share/applications/io.tuckbox.Tuckbox.desktop"

python3 - \
  "$PKG/usr/share/icons/hicolor/scalable/apps/io.tuckbox.Tuckbox.svg" \
  "$ROOT" <<'ICON'
import sys
sys.path.insert(0, sys.argv[2])
from tuckbox import integration
with open(sys.argv[1], "w") as fh:
    fh.write(integration.ICON_SVG)
ICON

cp README.md LICENSE "$PKG/usr/share/doc/tuckbox/"
gzip -9n "$PKG/usr/share/doc/tuckbox/README.md"

cat > "$PKG/DEBIAN/control" <<CONTROL
Package: tuckbox
Version: $VERSION
Section: utils
Priority: optional
Architecture: $ARCH
Maintainer: Khavish Auckaloo <301292531+a-khavish@users.noreply.github.com>
Depends: python3 (>= 3.10), python3-gi, gir1.2-gtk-4.0
Recommends: wl-clipboard | xclip, python3-openpyxl, libnotify-bin,
 desktop-file-utils
Suggests: ydotool, wtype, xdotool
Homepage: https://github.com/khavishauckaloo/tuckbox
Description: Searchable snippet library with a global hotkey picker
 Tuckbox keeps the short text you retype — signatures, addresses, account
 numbers, commands, emoji, templates and small files — and puts it one key
 combination away. Press the hotkey in any application, type part of what
 you want, and it goes on your clipboard, or straight into the window you
 were using.
 .
 Entries are stored in a single SQLite file on your own machine. Tuckbox
 has no account, no sync and makes no network connections.
CONTROL

# A system package is removed with apt, not by the app's own uninstaller.
# Leaving a marker is cheaper than the app guessing from its own path.
mkdir -p "$PKG/usr/share/tuckbox"
echo "deb" > "$PKG/usr/share/tuckbox/install-method"

cat > "$PKG/DEBIAN/postinst" <<'POST'
#!/bin/sh
set -e
if [ "$1" = "configure" ]; then
    update-desktop-database -q /usr/share/applications 2>/dev/null || true
    gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor 2>/dev/null || true
fi
exit 0
POST
chmod 0755 "$PKG/DEBIAN/postinst"

cat > "$PKG/DEBIAN/postrm" <<'POSTRM'
#!/bin/sh
set -e
if [ "$1" = "remove" ] || [ "$1" = "purge" ]; then
    update-desktop-database -q /usr/share/applications 2>/dev/null || true
fi
exit 0
POSTRM
chmod 0755 "$PKG/DEBIAN/postrm"

find "$PKG" -type d -exec chmod 0755 {} +
find "$PKG/usr/lib" "$PKG/usr/share" -type f -exec chmod 0644 {} +
chmod 0755 "$PKG/usr/bin/tuckbox" "$PKG/DEBIAN/postinst" "$PKG/DEBIAN/postrm"

mkdir -p "$ROOT/dist"
dpkg-deb --build --root-owner-group "$PKG" \
         "$ROOT/dist/tuckbox_${VERSION}_${ARCH}.deb" >/dev/null
echo "dist/tuckbox_${VERSION}_${ARCH}.deb"
