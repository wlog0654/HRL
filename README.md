# HRL (Hearthstone Reconnect Lite)

English | [简体中文](README.zh-CN.md) · [Agent / LLM Guide (`AGENTS.md`)](AGENTS.md) · [`llms.txt`](llms.txt)

Lightweight **Windows & Linux** quick-action utility for **Hearthstone** (and Overwatch on Windows): one-click Battlegrounds disconnect, my-turn alerts, fast close/restart, and historical log cleanup — packaged as a single portable `HRL.exe` on Windows and a privilege-isolated Netlink `SOCK_DESTROY` + PyQt5/X11 tool under [`linux/`](linux/README.md) for Proton / Wine / Faugus / Steam / Lutris.

[Download Latest Release](https://github.com/wlog0654/HRL/releases/latest) · [Report an Issue](https://github.com/wlog0654/HRL/issues) · [Architecture & Tests](docs/architecture.en.md) · [Changelog](CHANGELOG.md)

## Quick Facts

| Property | Value |
| --- | --- |
| Platform | Windows 10 / 11 x64 & Linux x86_64 (X11, Proton / Wine / Faugus / Steam / Lutris) |
| Runtime | Windows: built-in .NET Framework 4.8 (zero NuGet/DLL deps) · Linux: system Python 3 + `PyQt5` + `python3-xlib` + tiny C Netlink helper (`gcc`) |
| Build toolchain | Windows: system `csc.exe` (C# 5) via PowerShell · Linux: `make` (`gcc` + `unittest`) |
| UI Languages | English & Simplified Chinese (`zh` / `en`), auto-detected from OS locale, live-switchable in right-click menu |
| Local data directory | Windows: `%LOCALAPPDATA%\HsReconnectLite\` · Linux: `~/.local/share/HsReconnectLite/` |
| CLI flags | Windows: `--inspect`, `--smoke`, `--idle-probe` · Linux: `--inspect`, `--smoke`, `--disconnect` |
| Safety model | No DLL injection, no game memory reading, no firewall modification, no telemetry or network uploads |
| License | MIT (independent third-party tool, not affiliated with Blizzard Entertainment) |

## Features

- **Hearthstone Disconnect**: Click the topmost translucent floating button (`Drop` / `拔线`) or press the global hotkey (default `Ctrl+Shift+R`, customizable in-app) to close only the verified live match IPv4 TCP connection via `SetTcpEntry(DELETE_TCB)`.
- **My-Turn Alerts (Battlegrounds & Constructed)**: When Hearthstone is in the background and your turn begins (`PowerTaskList` enters `MAIN_READY` / `MAIN_ACTION`), independently toggle **Taskbar Flash** and **Force Focus Hearthstone** from either the floating button right-click menu or the system tray icon right-click menu.
- **Hearthstone Close / Restart**: Terminate the Hearthstone process tree or launch/restart via Battle.net (`--exec="launch WTCG"`), automatically sending `WM_CLOSE` to the verified Battle.net main window once the Hearthstone window appears.
- **Overwatch Close / Restart + NEAC Cleanup**: Close the verified `Overwatch.exe` and clean up `OWNeacClient.exe` (`neacprotect`) and `NeacLoader.exe` from the same installation directory so Battle.net does not stay stuck on "Playing Now"; restart via Battle.net (`--exec="launch Pro"`) and dismiss Battle.net once launch receipt is detected.
- **Automatic Historical Log Cleanup**: Keeps Hearthstone's `Logs` directory bounded (trims oldest sessions from >256 MiB down to ~192 MiB every 30 minutes) while always protecting the active session and newest session.
- **Bilingual UI (EN / 简体中文)**: Automatically follows the Windows display language on first launch; switch live anytime via `Language / 语言` in the right-click menu (persisted in `overlay.ini`).

## Usage

1. Run `HRL.exe` and approve the UAC Administrator prompt (required by Windows `SetTcpEntry` to close TCP entries).
2. Right-click the floating button or the system tray icon to access all controls:
   - **Disconnect once** (or left-click the floating button / press `Ctrl+Shift+R`)
   - **Set hotkey…** (press any `Ctrl`/`Alt`/`Shift` + letter/digit or `F1`–`F24` except `F12`)
   - **Show floating button** (draggable with saved coordinates; hotkey still works when hidden)
   - **My turn: Flash taskbar** / **My turn: Focus Hearthstone** (independent switches, saved locally)
   - **Close Hearthstone** / **Restart Hearthstone** (if not running, **Restart** launches it)
   - **Close OW** / **Restart OW** (shows **Cancel wait** during startup wait)
   - **Save diagnostics** (writes read-only `diagnostics.txt`, never disconnects)
   - **Language / 语言** (switches UI between English and Simplified Chinese immediately)

### Path Configuration

| Feature | Path Setup |
| --- | --- |
| Disconnect, turn alerts, log cleanup | Auto-detected from the running `Hearthstone.exe` process; no manual path needed |
| Start / Restart Hearthstone | Prompted once to pick `Battle.net.exe`; closing Hearthstone needs no path |
| Close / Restart Overwatch | Prompted once to pick `_retail_\Overwatch.exe`; restart also uses `Battle.net.exe` |

Paths are stored locally in `%LOCALAPPDATA%\HsReconnectLite\` and support Unicode and spaces. If a configured executable is moved or removed, HRL prompts again and cancels cleanly without closing the game. `OWNeacClient.exe` and `NeacLoader.exe` paths are always derived from the selected Overwatch directory.

## Behavior, Scope & Non-Goals

What HRL **does NOT do**:
- Does **not** inject DLLs, hook DirectX/Unity, read/write game memory, modify game files, or touch Windows Firewall rules.
- Does **not** guess connections when multiple candidates exist or when port `1119` cannot be uniquely matched to the active session's `GotoGameServe()` log entry.
- Does **not** poll network connections in the background; turn-alert log tailing stops completely when both turn-alert toggles are off.
- Does **not** automatically edit Hearthstone's `log.config` or `client.config`, and never sends Windows toast notifications or uploads data.

Additional notes:
- **Disconnect**: IPv4 TCP only, 2-second shared cooldown across button/hotkey/menu. Floating button works best in Windowed or Borderless Windowed mode. The `Done` badge indicates the TCP entry was closed, not that the game has finished reconnecting.
- **Turn alerts & Hearthstone logs**: Requires `[Power]` (`Verbose=True`) in Hearthstone's `log.config`. For long sessions, setting `Log.FileSizeLimit.Int=-1` in the game folder's `client.config` prevents Hearthstone's 10 MB per-file truncation. See [Hearthstone Logging Setup](docs/architecture.en.md#hearthstone-logging-setup).
- **Battle.net window close**: Sends a single `WM_CLOSE` to the uniquely matched main Battle.net window, respecting your Battle.net close-button preference; it never force-kills Battle.net.
- **Overwatch cleanup**: Strictly restricted to `OWNeacClient.exe` and `NeacLoader.exe` in the exact selected Overwatch directory; never cleans NEAC while Overwatch is still running and never touches services or drivers.

## Build & Test

Requires Windows PowerShell and built-in .NET Framework 4.x (`csc.exe`). No Visual Studio, .NET SDK, or NuGet packages needed:

```powershell
# Full build + all 15 test suites (interactive desktop required)
.\build.ps1

# CI / headless mode (skips 5 interactive desktop GUI suites)
.\build.ps1 -SkipDesktopTests

# Build, test, and package dist\HRL-<version>-win-x64.zip + SHA256SUMS.txt
.\package.ps1
```

Outputs `build\HRL.exe`. Default tests never close real game connections or launch/terminate real games.

## Linux (Proton / Wine / Faugus / Steam / Lutris)

Linux support lives under [`linux/`](linux/README.md) ([简体中文说明](linux/README.zh-CN.md)) with full Hearthstone feature parity (targeted Netlink `SOCK_DESTROY` disconnect, `Power.log` + X11 `_NET_WM_PID` turn alerts, translucent non-activating floating button, tray menu, X11 global hotkeys, historical log cleanup, close/restart, and bilingual EN/ZH UI). Only the tiny ~200-line C helper (`hrl-sock-destroy`) gets `cap_net_admin=ep`; the desktop GUI runs completely unprivileged.

```bash
# Ubuntu / Debian dependencies
sudo apt install gcc python3-pyqt5 python3-xlib

# Build, test, install to ~/.local (safe even if repo is cloned on NTFS), and grant capability once
cd linux
make test
make install
sudo setcap cap_net_admin=ep ~/.local/libexec/hrl-sock-destroy

# Safe loopback self-test & launch
~/.local/libexec/hrl-sock-destroy --self-test
hrl-linux
```

## Documentation

- [简体中文 README](README.zh-CN.md) · [Linux Guide (EN)](linux/README.md) · [Linux 使用指南 (中文)](linux/README.zh-CN.md)
- [Architecture & Verification (English)](docs/architecture.en.md) · [实现与验证范围 (中文)](docs/architecture.md)
- [AI Agent Engineering Guide (`AGENTS.md`)](AGENTS.md) · [`llms.txt`](llms.txt)
- [Contributing](CONTRIBUTING.md) · [Security Policy](SECURITY.md) · [Changelog](CHANGELOG.md)

MIT License. Independent third-party utility; not affiliated with Blizzard Entertainment.
