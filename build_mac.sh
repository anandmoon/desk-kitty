#!/bin/bash
# Builds dist/Desk-Kitty-<version>.dmg   (uses .venv if present, else the python on PATH)
set -euo pipefail
cd "$(dirname "$0")"
VERSION=1.1.0
PY=python3; [ -x .venv/bin/python ] && PY=.venv/bin/python

"$PY" -m PyInstaller desk_kitty.spec --noconfirm
codesign --force --deep --sign - "dist/Desk Kitty.app"          # ad-hoc signature

STAGE=$(mktemp -d)
cp -R "dist/Desk Kitty.app" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
rm -f "dist/Desk-Kitty-$VERSION.dmg"
hdiutil create -volname "Desk Kitty" -srcfolder "$STAGE" -ov -format UDZO -imagekey zlib-level=9 \
    "dist/Desk-Kitty-$VERSION.dmg"
rm -rf "$STAGE"
echo "Done: dist/Desk-Kitty-$VERSION.dmg"
