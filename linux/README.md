# HRL Linux (Hearthstone Reconnect Lite)

English | [简体中文](README.zh-CN.md) · [Root README](../README.md) · [`AGENTS.md`](../AGENTS.md)

Lightweight Linux port of HRL for **Hearthstone** (Battlegrounds & Constructed) running under Proton / Wine / Faugus Launcher / Steam / Lutris on X11.

## Quick Facts

| Property | Value |
| --- | --- |
| Platform | Linux x86_64 (tested on Ubuntu 24.04 LTS, X11, kernel with `CONFIG_INET_DIAG_DESTROY=y`) |
| Runtime | System Python 3 + `PyQt5` (`python3-pyqt5`) + `python3-xlib` + tiny C helper (`gcc`), zero pip/third-party packages |
| Privilege model | Only the ~200-line C helper (`hrl-sock-destroy`) gets `cap_net_admin=ep`; the desktop GUI runs completely unprivileged |
| Local data directory | `~/.local/share/HsReconnectLite/` (`overlay.ini`, `launcher-cmd.txt`, `reconnect-lite.log`, `diagnostics.txt`) |
| CLI flags | `--inspect` (read-only diagnostics), `--smoke` (brief GUI check without disconnecting), `--disconnect` (one-shot CLI trigger) |
| Safety model | No DLL injection, no game memory reading, no firewall modification, no auto-editing of Hearthstone configs |

## Features

- **Targeted Match Disconnect (`SOCK_DESTROY`)**: Left-click the translucent non-activating floating pill button (`Drop` / `拔线`) or press the X11 global hotkey (default `Ctrl+Shift+R`, customizable in-app) to close only the verified live match IPv4 TCP socket via Linux Netlink `NETLINK_SOCK_DIAG` (`SOCK_DESTROY`).
  - Before destroying a socket, `hrl-sock-destroy` independently re-verifies caller UID ownership, `/proc/<pid>/comm == Hearthstone.exe`, `/proc/net/tcp` `ESTABLISHED` state, and `/proc/<pid>/fd` socket inode ownership.
- **My-Turn Alerts (`Power.log` + X11 EWMH)**: Read-only incremental `Power.log` tailer triggering only when `PowerTaskList` enters `MAIN_READY` / `MAIN_ACTION`. Matches Hearthstone's X11 window strictly by `_NET_WM_PID` (works regardless of localized window titles) to flash the taskbar (`_NET_WM_STATE_DEMANDS_ATTENTION`) or raise focus (`_NET_ACTIVE_WINDOW`). Stops polling completely when both toggles are off.
- **Hearthstone Close / Restart**: Terminates verified `Hearthstone.exe` without touching Battle.net; restarts via user-configured command (`launcher-cmd.txt`, auto-detects Faugus Battle.net entry when present).
- **Historical Log Cleanup**: Bounds Hearthstone's `Logs` directory (>256 MiB → ~192 MiB every 30 minutes), protecting the active and newest sessions without following symlinks.
- **Bilingual UI (EN / 简体中文)**: Follows system locale by default and switches live via `Language / 语言` in the unified tray/floating-button right-click menu.

## Requirements (Ubuntu / Debian)

```bash
sudo apt install gcc python3-pyqt5 python3-xlib
```

## Build, Install & One-Time Capability Setup

```bash
cd linux
make
make install
sudo setcap cap_net_admin=ep ~/.local/libexec/hrl-sock-destroy
```

> Why `make install`? Installing `hrl-sock-destroy` to `~/.local/libexec/` guarantees it lives on a native Linux filesystem (`ext4`/`btrfs`) even if this repository is cloned on a shared Windows NTFS partition (where `setcap` is unsupported). It also installs `~/.local/bin/hrl-linux` and an Application Menu shortcut.

Verify safely with the built-in loopback self-test (creates and destroys only its own `127.0.0.1` socket; never touches Hearthstone):

```bash
~/.local/libexec/hrl-sock-destroy --self-test
```

## Run & Test

```bash
hrl-linux              # Launch floating button + system tray + X11 hotkey
hrl-linux --inspect    # Read-only TCP + log diagnostics (never disconnects)
hrl-linux --smoke      # Brief GUI startup check and clean exit
hrl-linux --disconnect # One-shot CLI disconnect

cd linux && make test  # Run all 17 offline unit & loopback enumeration tests
```

## Optional: Enable `Power.log` (Turn Alerts) & Unlimited Log Size

HRL never modifies Hearthstone files automatically. To enable turn-start alerts, close Hearthstone, back up your Proton prefix's `drive_c/users/steamuser/AppData/Local/Blizzard/Hearthstone/log.config`, and add:

```ini
[GameNetLogger]
LogLevel=1
FilePrinting=True
ConsolePrinting=False
ScreenPrinting=False
Verbose=False

[Power]
LogLevel=1
FilePrinting=True
ConsolePrinting=False
ScreenPrinting=False
Verbose=False
```

To prevent Hearthstone's 10 MB per-file log truncation during long sessions, add `Log.FileSizeLimit.Int=-1` to `<Hearthstone install dir>/client.config`, then relaunch Hearthstone.

## Uninstall

```bash
cd linux && make uninstall
```
