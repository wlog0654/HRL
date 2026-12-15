# HRL (Hearthstone Reconnect Lite)

English | [简体中文](README.zh-CN.md)

> **For AI Agents**: [llms.txt](llms.txt) · [AGENTS.md](AGENTS.md)

Lightweight **Windows & Linux** quick-action utility for **Hearthstone** (and Overwatch on Windows): one-click Battlegrounds disconnect, my-turn alerts, fast close/restart, and bounded log cleanup.

[Latest Release](https://github.com/wlog0654/HRL/releases/latest) · [Architecture](docs/architecture.en.md) · [Changelog](CHANGELOG.md)

## Features

- **Targeted Match Disconnect**: Click the topmost translucent floating button (`Drop` / `拔线`) or press the global hotkey (default `Ctrl+Shift+R`, customizable) to close only the verified live match IPv4 TCP socket — `SetTcpEntry(DELETE_TCB)` on Windows, Netlink `SOCK_DESTROY` on Linux.
- **My-Turn Alerts**: Read-only `Power.log` tailer (`PowerTaskList` `MAIN_READY` / `MAIN_ACTION`, avoids firing early during combat animations) with independent **Flash Taskbar** and **Focus Hearthstone** switches in the right-click menu. Polling stops completely when both are off.
- **Close / Restart**: Close or relaunch Hearthstone cleanly (and Overwatch + same-directory NEAC cleanup on Windows), with Battle.net window dismissal on Windows.
- **Historical Log Cleanup**: Trims Hearthstone `Logs` (>256 MiB → ~192 MiB every 30 min) while protecting active and newest sessions.
- **Bilingual UI**: English & Simplified Chinese (`Language / 语言` in right-click menu).

## Windows

Requires Windows 10/11 x64 (.NET Framework 4.8, built-in).

1. Download the ZIP from [Releases](https://github.com/wlog0654/HRL/releases/latest) and run `HRL.exe` (UAC prompt required for `SetTcpEntry`).
2. Left-click the floating button or press `Ctrl+Shift+R` to disconnect; right-click the button or tray icon for all controls.

Build & test from source (PowerShell, built-in `csc.exe`, zero NuGet deps):

```powershell
.\build.ps1                   # Build + all 15 test suites
.\build.ps1 -SkipDesktopTests # Headless / CI mode
.\package.ps1                 # Build, test, and package ZIP
```

## Linux (Proton / Wine / Faugus / Steam / Lutris, X11)

Only the ~200-line C helper (`hrl-sock-destroy`) gets `cap_net_admin=ep`; the PyQt5 desktop GUI runs unprivileged.

```bash
sudo apt install gcc python3-pyqt5 python3-xlib
cd linux && make test && make install
sudo setcap cap_net_admin=ep ~/.local/libexec/hrl-sock-destroy

~/.local/libexec/hrl-sock-destroy --self-test  # Safe loopback check
hrl-linux                                      # Or launch from App Menu
```

CLI flags: `--inspect` (read-only diagnostics), `--smoke`, `--disconnect` (Linux) / `--idle-probe` (Windows).

## Safety & Notes

- **No invasive interference**: No DLL injection, no memory reading/writing, no firewall rules, no telemetry, and no auto-editing of Hearthstone configs.
- **Turn alerts**: Requires `[Power]` in Hearthstone's `log.config` (and optionally `Log.FileSizeLimit.Int=-1` in `client.config` for long sessions). See [Architecture](docs/architecture.en.md#hearthstone-logging-setup).
- **Local data**: `%LOCALAPPDATA%\HsReconnectLite\` (Windows) · `~/.local/share/HsReconnectLite/` (Linux).

MIT License. Independent third-party utility; not affiliated with Blizzard Entertainment.
