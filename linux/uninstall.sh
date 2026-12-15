#!/bin/sh
set -eu

PREFIX="${PREFIX:-$HOME/.local}"
rm -rf "$PREFIX/share/hrl-linux"
rm -f "$PREFIX/libexec/hrl-sock-destroy" \
      "$PREFIX/bin/hrl-linux" \
      "$PREFIX/share/applications/hrl-linux.desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$PREFIX/share/applications" 2>/dev/null || true
fi

echo "Uninstalled HRL Linux from $PREFIX (user config in ~/.local/share/HsReconnectLite/ preserved)."
