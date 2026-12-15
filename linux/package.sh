#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)
VERSION=$(sed -n 's/^__version__ = "\([^"]*\)"/\1/p' "$SCRIPT_DIR/hrl_linux/__init__.py")
if [ -z "$VERSION" ]; then
    echo "Could not read __version__ from hrl_linux/__init__.py" >&2
    exit 1
fi

ARCH=$(uname -m)
RELEASE_NAME="HRL-${VERSION}-linux-${ARCH}"
DIST_DIR="$REPO_ROOT/dist"
STAGE_PARENT=$(mktemp -d)
STAGE_DIR="$STAGE_PARENT/$RELEASE_NAME"

trap 'rm -rf "$STAGE_PARENT"' EXIT

cd "$SCRIPT_DIR"
make test

mkdir -p "$STAGE_DIR/bin" "$STAGE_DIR/native" "$STAGE_DIR/hrl_linux" "$STAGE_DIR/assets" "$DIST_DIR"

install -m 0755 "$SCRIPT_DIR/build/hrl-sock-destroy" "$STAGE_DIR/bin/hrl-sock-destroy"
install -m 0644 "$SCRIPT_DIR/native/hrl_sock_destroy.c" "$STAGE_DIR/native/hrl_sock_destroy.c"
install -m 0644 "$SCRIPT_DIR"/hrl_linux/*.py "$STAGE_DIR/hrl_linux/"
install -m 0755 "$SCRIPT_DIR/hrl-linux" "$STAGE_DIR/hrl-linux"
install -m 0755 "$SCRIPT_DIR/install.sh" "$STAGE_DIR/install.sh"
install -m 0755 "$SCRIPT_DIR/uninstall.sh" "$STAGE_DIR/uninstall.sh"
install -m 0644 "$REPO_ROOT/assets/icon.png" "$STAGE_DIR/assets/icon.png"
install -m 0644 "$REPO_ROOT/LICENSE" "$REPO_ROOT/README.md" "$REPO_ROOT/README.zh-CN.md" "$REPO_ROOT/CHANGELOG.md" "$STAGE_DIR/"

TAR_PATH="$DIST_DIR/${RELEASE_NAME}.tar.gz"
tar -czf "$TAR_PATH" -C "$STAGE_PARENT" "$RELEASE_NAME"

(cd "$DIST_DIR" && sha256sum "${RELEASE_NAME}.tar.gz" > "SHA256SUMS-linux.txt")
echo "Package: $TAR_PATH"
cat "$DIST_DIR/SHA256SUMS-linux.txt"
