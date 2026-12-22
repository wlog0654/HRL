# AGENTS.md

Instructions and engineering reference for AI coding agents and automated reviewers working on **HRL (Hearthstone Reconnect Lite)**.

## 1. Project Snapshot

- **What it is**: Cross-platform utility for Hearthstone (one-click match TCP disconnect, my-turn taskbar flash / force-focus alerts, close/restart, historical log retention) and Overwatch on Windows (close/restart + same-directory NEAC cleanup).
  - **Windows** (`src/`): Single-file portable Windows x64 `HRL.exe` built on .NET Framework 4.8 (zero external NuGet/DLLs).
  - **Linux** (`linux/`): Privilege-isolated Linux x86_64 port for Proton / Wine / Faugus / Steam / Lutris on X11 — a ~200-line C Netlink `SOCK_DESTROY` helper (`linux/native/hrl_sock_destroy.c`, `cap_net_admin=ep`) paired with an unprivileged Python 3 + PyQt5 + `python3-xlib` desktop UI.
- **Runtime**: .NET Framework 4.8 (built-in on Windows 10/11). **Zero external NuGet packages or third-party DLLs.** Only `System.Windows.Forms.dll` and `System.Drawing.dll` are referenced.
- **UI**: Topmost translucent floating button (`FloatingButton`) + system tray icon (`NotifyIcon`) sharing a single `ContextMenuStrip` rendered via Windows native popup menu (`NativeContextMenu`). Bilingual UI (`zh` / `en`) via `Strings.cs`.
- **Local user data**: `%LOCALAPPDATA%\HsReconnectLite\` (`overlay.ini`, `battle-net-path.txt`, `overwatch-path.txt`, `reconnect-lite.log`, `diagnostics.txt`).

## 2. Critical Compiler Constraint (C# 5 Only!)

`build.ps1` compiles directly with Windows built-in `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe`, which supports **C# 5 only**.

**DO NOT use C# 6+ syntax**, including:
- String interpolation (`$"..."`) -> use `"a" + b` or `String.Format(...)`
- Null-conditional / null-coalescing assignment (`?.`, `?[`, `??=`) -> use explicit `if (x != null)`
- Expression-bodied members (`int X => 1;`, `void F() => ...;`) -> use `{ return ...; }`
- `nameof(...)`, `out var`, `is Type x` pattern matching, tuple literals `(a, b)`, `using static`, auto-property initializers (`public int X { get; } = 1;`), target-typed `new()`, `switch` expressions

When adding a new `.cs` file under `src/`, you **must** register it explicitly in `build.ps1` (in `$uiSources`, `$connectionSources`, or `$appSources`, plus any relevant `$testSpecs` source lists).

## 3. Build, Test & Package Commands

Run from repository root in Windows PowerShell:

```powershell
# Full build + all 15 test suites (requires interactive Windows desktop)
.\build.ps1

# Headless / CI mode (runs 10 non-desktop suites; skips 5 GUI suites)
.\build.ps1 -SkipDesktopTests

# Build, test, and package dist\HRL-<ver>-win-x64.zip
.\package.ps1
.\package.ps1 -SkipDesktopTests

# Rebuild multi-resolution icon from tools\IconBuilder.cs
.\tools\build-icon.ps1
```

CLI flags supported by `build\HRL.exe`:
- `--inspect`: Write read-only TCP + log diagnostics to `%LOCALAPPDATA%\HsReconnectLite\diagnostics.txt` without disconnecting.
- `--smoke`: Launch tray + floating button briefly and exit cleanly without disconnecting.
- `--idle-probe`: Extended smoke window (7 s) for idle-resource checks.

GitHub Actions (`.github/workflows/build.yml`) runs `.\package.ps1 -SkipDesktopTests` on `windows-latest` (**`en-US` locale**).

## 4. Repository Map

### `src/` (20 files)
| File | Responsibility |
| --- | --- |
| `Program.cs` | Entry point, single-instance mutex, UAC elevation, CLI flags, `TrayContext`, menu wiring, background coordination, diagnostics |
| `Strings.cs` | Zero-dependency bilingual i18n (`UiLanguage.Zh` / `En`), system locale detection, `Strings.T(zh, en)`, `TryParse` / `Format` |
| `ConnectionSelector.cs` | Pure-logic match TCP candidate selector (exact port-1119 `GotoGameServe()` verification, multi-candidate rejection) |
| `NativeTcp.cs` | Win32 IP Helper API P/Invoke (`GetExtendedTcpTable`, `SetTcpEntry(DELETE_TCB)`) for IPv4 TCP |
| `TurnReminder.cs` | Read-only `Power.log` tailer (`TurnLogParser`, `PowerLogTailer`, `TurnReminderMonitor`) + `FlashWindowEx` / system notification / focus-restore win32 alerts |
| `GameActions.cs` | Hearthstone & OW close/restart state machine, bounded retries, Battle.net `WM_CLOSE` policy, `LauncherPreferences` |
| `OverwatchRuntime.cs` | `Overwatch.exe` + same-directory `OWNeacClient.exe` / `NeacLoader.exe` handle-verified termination & NEAC launch detection |
| `LogRetention.cs` | Bounded historical Hearthstone `Logs` cleanup (>256 MiB -> ~192 MiB), active/newest session & reparse-point safety |
| `OverlayInteraction.cs` | Drag gesture threshold, multi-monitor clamping, `RelativeOverlayPlacement`, atomic `overlay.ini` persistence (`enabled`, `attachToGame`, `x`, `y`, `relX`, `relY`, `hotkey`, `modifiers`, `flashOnTurn`, `notifyOnTurn`, `focusOnTurn`, `lang`) |
| `WindowAttachment.cs` | Event-driven `WindowsGameWindowTracker` (`SetWinEventHook` + client-rect tracking) for game-attached floating button visibility and follow |
| `FloatingButton.cs` | Per-pixel alpha topmost non-activating overlay window, drag/click handling, DPI rescaling, localized status badges |
| `LayeredSurface.cs` | `UpdateLayeredWindow` alpha rendering helper |
| `NativeContextMenu.cs` | Windows native popup menu bridge from WinForms `ContextMenuStrip` (shared by floating button and tray icon) |
| `DesktopUi.cs` | Per-monitor DPI helpers and scaling utilities |
| `Branding.cs` | Embedded multi-resolution icon loader (`HsReconnectLite.AppIcon.ico`) |
| `Hotkey.cs` | `HotkeyBinding` validation + `HotkeyRegistration` dual-ID message-window global hotkey manager |
| `HotkeyCapture.cs` | Foreground-only temporary `WH_KEYBOARD_LL` hook during hotkey capture |
| `HotkeyDialog.cs` | Localized key-capture modal dialog |
| `AssemblyInfo.cs` | Assembly metadata & semantic version (`package.ps1` derives ZIP version from `AssemblyFileVersion`) |
| `app.manifest` | Per-monitor DPI awareness and Windows compatibility manifest |

### `tests/` (15 suites)
- **Headless (run in CI & locally)**: `LocalizationTests`, `LogRetentionTests`, `TurnReminderTests`, `OverwatchTests`, `GameActionTests`, `HotkeyTests`, `SelectionTests`, `NativeTests`, `OverlayTests`, `DesktopUiTests`.
- **Interactive desktop (skipped by `-SkipDesktopTests`)**: `GameMenuTests`, `HotkeyCaptureTests`, `OverlayWindowTests`, `TrayIntegrationTests`, `MenuVisualTests`.

### Docs & Packaging
- `README.md` (English), `README.zh-CN.md` (Simplified Chinese)
- `docs/architecture.en.md` (English), `docs/architecture.md` (Simplified Chinese)
- `CONTRIBUTING.md`, `SECURITY.md`, `CHANGELOG.md`, `LICENSE`, `llms.txt`
- `package.ps1`: Uses an **explicit allowlist** to assemble `dist\HRL-<ver>-win-x64.zip`. Never package test binaries, build caches, or machine-local configs.

## 5. Hard Safety, Privacy & Architectural Invariants

1. **No invasive game interference**: Never inject DLLs, hook DirectX/Unity, read/write game memory, modify game files, touch Windows Firewall, or stop kernel drivers/services.
2. **Never auto-edit Hearthstone configs**: Do not make `HRL.exe` automatically write to `%LOCALAPPDATA%\Blizzard\Hearthstone\log.config` or `<game>\client.config`; document manual steps instead.
3. **No path hardcoding**: Never hardcode drive letters or local install paths. Resolve Hearthstone from the live process or user-configured launcher path; derive OW NEAC paths strictly from the selected `Overwatch.exe` directory.
4. **No live game side effects in tests**: Default tests must use fakes, temp folders, or self-owned local sockets. Never kill/launch real games or disconnect real game sockets in `build.ps1`.
5. **No unsolicited toast notifications or background network polling**: Keep disconnect/action feedback on the floating button badge and `reconnect-lite.log` (system notifications fire only when the user explicitly enables `notifyOnTurn`). Turn-alert log polling must stop completely when all three turn-alert switches are off.
6. **Privacy hygiene**: Never commit real personal paths, usernames, BattleTags, `GameAccountId` values, or raw personal logs in code, tests, docs, or release ZIPs.

## 6. UI, Localization & Testing Conventions

- **All user-visible strings must be bilingual**: Use `Strings.T(zh, en)` (or `Strings.DefaultButtonLabel()` for the button default). Avoid hardcoding Chinese-only or English-only UI/error text.
- **Keep floating button & tray menus unified**: Both share `TrayContext.menu` via `NativeContextMenu.Show`. Any new menu item automatically appears on both right-click menus and must be refreshed in `RefreshLocalizedText()`.
- **Cross-locale tests**: CI runs on `en-US` while many contributors run on `zh-CN`. Never assert a hardcoded single-language string without setting `Strings.Current` (and restoring it in `finally`) or asserting via `Strings.T(...)`.
- **Atomic config persistence**: New `overlay.ini` fields must have safe defaults when absent or corrupted and preserve backward compatibility with existing configs.
- **Version bumps**: Update `AssemblyVersion` & `AssemblyFileVersion` in `src/AssemblyInfo.cs` and `__version__` in `linux/hrl_linux/__init__.py`, document changes in `CHANGELOG.md`, and keep `README.md`, `README.zh-CN.md`, `llms.txt`, and `docs/architecture*.md` in sync.

## 7. Linux Subproject (`linux/`)

- **Build & Test**: `cd linux && make test` compiles `build/hrl-sock-destroy` (`gcc -O2 -Wall -Wextra -Werror`) and runs 19 offline unit tests (including live self-owned loopback `/proc/net/tcp` enumeration; never touches Hearthstone).
- **Install & Capability Boundary**: `cd linux && make install` installs the helper to `~/.local/libexec/hrl-sock-destroy` (a native Linux filesystem, required when the repo lives on NTFS), `~/.local/bin/hrl-linux`, and `~/.local/share/applications/hrl-linux.desktop`. Only `hrl-sock-destroy` receives `sudo setcap cap_net_admin=ep`; the PyQt5 GUI must stay unprivileged.
- **Helper Defense-in-Depth**: `hrl-sock-destroy` must always re-verify caller UID ownership, `/proc/<pid>/comm == Hearthstone.exe` (except `--self-test`), `/proc/net/tcp` `ESTABLISHED` state, and `/proc/<pid>/fd` socket inode ownership before sending Netlink `SOCK_DESTROY`.
- **Windows Packaging Isolation**: `package.ps1` uses an explicit allowlist, so `linux/` never leaks into Windows release ZIPs. GitHub Actions (`.github/workflows/build.yml`) runs both `windows-latest` and `ubuntu-24.04` (`cd linux && make test`).
