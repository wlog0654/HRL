#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PREFIX="${PREFIX:-$HOME/.local}"
APP_HOME="$PREFIX/share/hrl-linux"
LIBEXEC_DIR="$PREFIX/libexec"
BIN_DIR="$PREFIX/bin"
DESKTOP_DIR="$PREFIX/share/applications"

SKIP_SETCAP=0
for arg in "$@"; do
    case "$arg" in
        --no-setcap) SKIP_SETCAP=1 ;;
        -h|--help)
            echo "Usage: ./install.sh [--no-setcap]"
            echo "Installs HRL Linux into \$PREFIX (default: ~/.local) and grants cap_net_admin to hrl-sock-destroy."
            exit 0
            ;;
    esac
done

# Pick Python with PyQt5 + python-xlib (prefer distro /usr/bin/python3 over conda/venv)
PY=""
for cand in /usr/bin/python3 python3; do
    if command -v "$cand" >/dev/null 2>&1 && "$cand" -c "import PyQt5, Xlib" 2>/dev/null; then
        PY="$cand"
        break
    fi
done

if [ -z "$PY" ]; then
    echo "Missing Python dependencies: PyQt5 and python-xlib." >&2
    echo "Install them first:" >&2
    echo "  Ubuntu / Debian : sudo apt install python3-pyqt5 python3-xlib" >&2
    echo "  Arch / SteamOS  : sudo pacman -S python-pyqt5 python-xlib" >&2
    echo "  Fedora          : sudo dnf install python3-qt5 python3-xlib" >&2
    exit 1
fi

install -d "$APP_HOME/hrl_linux" "$APP_HOME/assets" "$LIBEXEC_DIR" "$BIN_DIR" "$DESKTOP_DIR"

cp "$SCRIPT_DIR"/hrl_linux/*.py "$APP_HOME/hrl_linux/"
cp "$SCRIPT_DIR/hrl-linux" "$APP_HOME/hrl-linux"
chmod 0755 "$APP_HOME/hrl-linux"
cp "$SCRIPT_DIR/uninstall.sh" "$APP_HOME/uninstall.sh"
chmod 0755 "$APP_HOME/uninstall.sh"
if [ -f "$SCRIPT_DIR/assets/icon.png" ]; then
    cp "$SCRIPT_DIR/assets/icon.png" "$APP_HOME/assets/icon.png"
fi

# Install prebuilt helper; fall back to local gcc build if glibc mismatch on older distros
HELPER_DST="$LIBEXEC_DIR/hrl-sock-destroy"
install -m 0755 "$SCRIPT_DIR/bin/hrl-sock-destroy" "$HELPER_DST"
if ! "$HELPER_DST" --self-test >/dev/null 2>&1; then
    rc=0
    "$HELPER_DST" --self-test >/dev/null 2>&1 || rc=$?
    # Exit code 2 = binary runs fine, just needs CAP_NET_ADMIN; 126/127 or loader error -> rebuild
    if [ "$rc" -ne 0 ] && [ "$rc" -ne 2 ] && command -v gcc >/dev/null 2>&1 && [ -f "$SCRIPT_DIR/native/hrl_sock_destroy.c" ]; then
        echo "Rebuilding hrl-sock-destroy for local libc..."
        gcc -O2 -Wall -Wextra -std=gnu11 -fPIE -o "$HELPER_DST" "$SCRIPT_DIR/native/hrl_sock_destroy.c" -pie
        chmod 0755 "$HELPER_DST"
    fi
fi

# Install CLI wrapper and Application Menu shortcut
cat > "$BIN_DIR/hrl-linux" <<EOF
#!/bin/sh
set -eu
exec "$APP_HOME/hrl-linux" "\$@"
EOF
chmod 0755 "$BIN_DIR/hrl-linux"

cat > "$DESKTOP_DIR/hrl-linux.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=HRL (Hearthstone Reconnect Lite)
Name[zh_CN]=HRL 炉石拔线
Comment=Lightweight Hearthstone reconnect & turn reminder utility
Comment[zh_CN]=炉石传说一键拔线与回合提醒工具
Exec=$BIN_DIR/hrl-linux
Icon=$APP_HOME/assets/icon.png
Terminal=false
Categories=Game;Utility;
Keywords=Hearthstone;Battlegrounds;HRL;Reconnect;
StartupNotify=false
EOF

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$DESKTOP_DIR" 2>/dev/null || true
fi

if [ "$SKIP_SETCAP" -eq 0 ]; then
    echo "Granting CAP_NET_ADMIN to $HELPER_DST (one-time sudo prompt)..."
    sudo setcap cap_net_admin=ep "$HELPER_DST"
    echo "Running safe loopback self-test..."
    "$HELPER_DST" --self-test
fi

echo ""
echo "Installed HRL Linux successfully!"
echo "  - Launch from App Menu: search 'HRL'"
echo "  - Or run in terminal:   $BIN_DIR/hrl-linux"
echo "  - Uninstall anytime:    $APP_HOME/uninstall.sh"
