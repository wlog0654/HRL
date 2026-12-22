# Architecture & Verification Scope

English | [简体中文](architecture.md)

## Overview

`Program.cs` handles single-instance enforcement, on-demand UAC elevation, CLI modes (`--inspect`, `--smoke`, `--idle-probe`), and `TrayContext`. `TrayContext` funnels floating button clicks, tray menu actions, and global hotkeys into a single asynchronous coordinator with re-entrancy protection and a shared 2-second cooldown. Processes, TCP tables, and Hearthstone log clues are always read fresh per trigger.

`ConnectionSelector` accepts only a single unambiguous live match TCP connection. `NativeTcp` enumerates the IPv4 TCP table via the Windows IP Helper API (`GetExtendedTcpTable`) and closes the matched entry with `SetTcpEntry(DELETE_TCB)`. Disconnect operations never inject DLLs, read game memory, modify firewall rules, or terminate the game process. IPv6, UDP, and unusual proxy topologies are outside current scope.

`HotkeyBinding` restricts allowed key combinations (`Ctrl`/`Alt`/`Shift` + letter/digit, or `F1`–`F24` excluding debugger-reserved `F12`). `HotkeyRegistration` registers global hotkeys on a message-only window using two alternating IDs: it registers the candidate, saves settings, and only then releases the previous registration. Failures release the candidate and preserve the prior binding. Callbacks are suppressed during key capture and checked against the active key/modifier payload to ignore stale `WM_HOTKEY` messages.

Because Windows dispatches already-registered hotkeys before normal window key events, `HotkeyCapture` installs a temporary low-level keyboard hook (`WH_KEYBOARD_LL`) **only** while the capture dialog is the active foreground window, forwarding supported keys to the UI message queue and uninstalling immediately on blur or close. Normal runtime uses no keyboard hook. Async results verify exiting state and marshal UI updates back to the window thread via `BeginInvoke`.

`Strings.cs` provides zero-dependency bilingual localization (`UiLanguage.Zh` / `UiLanguage.En`). On startup it uses the saved `lang` value from `overlay.ini`, falling back to `CultureInfo.CurrentUICulture` (`zh*` -> Chinese, otherwise English). Switching language from the shared right-click menu (`Language / 语言`) updates all menu items, tray tooltip, and floating button label immediately and persists `lang=zh|en` atomically to `overlay.ini`.

Configuration files use same-directory temp writes plus atomic replacement, maintaining backward compatibility with older configs missing newer keys. Runtime logs are lock-protected and size-rotated (~1 MiB, at most one `.old` backup). Disconnect log inspection reads at most the trailing 256 KiB.

`FloatingButton` is a per-pixel alpha layered window (`WS_EX_NOACTIVATE | WS_EX_TOPMOST`) that never steals focus on click, uses system drag thresholds, and rescales/repositions on monitor or per-monitor DPI changes. **Attach to Hearthstone window** is enabled by default (toggleable in the right-click menu): Windows tracks the unique Hearthstone window via event-driven `SetWinEventHook` (`WindowAttachment.cs`), and Linux X11 tracks it via `PropertyChangeMask` + `StructureNotifyMask` (`X11GameWindowTracker`), maintaining relative anchor `(relX, relY)` on move/resize and auto-hiding when Hearthstone loses focus, minimizes, or exits. Both the floating button and tray icon share one Windows native popup menu (`NativeContextMenu`), releasing USER/GDI handles deterministically.

## Automated Verification

`build.ps1` compiles `HRL.exe` and runs 15 standalone test executables (10 headless + 5 interactive desktop). Default tests never touch real game connections or real game processes.

| Test Suite | Coverage |
| --- | --- |
| `LocalizationTests` | Language token parsing, formatting, `Strings.T` / button label switching, localized `GameActions` / `HotkeyRegistration` errors, `overlay.ini` `lang` persistence |
| `LogRetentionTests` | High/low watermarks, oldest-first deletion, active & newest session protection, locked file skipping, cancellation, reparse-point & path-boundary rejection |
| `TurnReminderTests` | Battlegrounds Solo/Duos turn state machine, combat animation gating, reconnect handling, Constructed fallback, UTF-8 split-line tailing, toggle start/stop |
| `OverwatchTests` | Process identity verification (`QueryFullProcessImageName`), NEAC cleanup order (`OWNeacClient` -> `NeacLoader`), cross-directory isolation, PID exit race |
| `GameActionTests` | Close/restart state machine, launcher validation before close, bounded retries, cancellation, Battle.net `WM_CLOSE` policy, Unicode/space paths, bilingual messages |
| `GameMenuTests` | Shared floating/tray menu wiring, turn alert toggles, live EN/ZH language toggle, mutual exclusion during pending actions, cancel wait |
| `HotkeyTests` | Key rules, real Windows hotkey conflicts, rollback on save failure, release on dispose, config migration, dialog capture |
| `HotkeyCaptureTests` | Real system input, capturing occupied hotkeys without triggering other apps, hook release on close/blur |
| `SelectionTests` | Stale logs, target PID filtering, port `1119` exact-match rules, login port exclusion, multi-candidate rejection |
| `NativeTests` | Self-owned local socket PID, address, port, and TCP state enumeration |
| `OverlayTests` | Drag threshold, negative multi-monitor coordinates, off-screen clamping, relative game-window anchor & visibility matrix, `overlay.ini` persistence & corruption recovery |
| `OverlayWindowTests` | Live layered window interaction, drag vs click, busy feedback, simulated DPI change |
| `TrayIntegrationTests` | Shared re-entrancy & 2-second cooldown, off-UI worker execution, cross-thread safety, overlay show/hide |
| `DesktopUiTests` | Icon sizing, menu state sync, USER/GDI handle cleanup |
| `MenuVisualTests` | Live native popup menu rendering, screenshot capture, focus restoration on cancel |

GitHub Actions CI (`windows-latest`, `en-US`) runs `.\package.ps1 -SkipDesktopTests`, skipping the 5 interactive-desktop suites (`GameMenuTests`, `HotkeyCaptureTests`, `OverlayWindowTests`, `TrayIntegrationTests`, `MenuVisualTests`). Optional `build\NativeTests.exe --close-test` (Administrator required) tests closing a self-owned loopback socket and is not run by default.

API references: [RegisterHotKey](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-registerhotkey), [WM_HOTKEY](https://learn.microsoft.com/en-us/windows/win32/inputdev/wm-hotkey), [WM_CLOSE](https://learn.microsoft.com/en-us/windows/win32/winmsg/wm-close), [PostMessage](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-postmessagew).

## Settings & Diagnostics

### Executable Paths

HRL never hardcodes drive letters or installation paths. `battle-net-path.txt` and `overwatch-path.txt` store user-selected absolute paths under `%LOCALAPPDATA%\HsReconnectLite\` and are never shipped in release packages.

- Closing Hearthstone requires no path; restarting Hearthstone launches via the configured `Battle.net.exe` (`--exec="launch WTCG"`).
- Battle.net requires `Battle.net.exe`; Overwatch requires `_retail_\Overwatch.exe` (not a shortcut or `OWNeacClient.exe`). Missing or invalid paths open a file picker; cancelling never closes the game.
- `OWNeacClient.exe` and `NeacLoader.exe` are always derived from the selected `Overwatch.exe` directory; same-named processes in other directories are untouched.
- Disconnect, diagnostics, and historical log cleanup resolve the Hearthstone install directory directly from the single running `Hearthstone.exe` process.

### Hearthstone Logging Setup

Some match servers use port `1119`. HRL requires the current session's `Network.GotoGameServe()` log endpoint to match the live TCP connection uniquely. If your Hearthstone logs are not enabled, close Hearthstone, back up `%LOCALAPPDATA%\Blizzard\Hearthstone\log.config`, and add/update (preserving existing tracker sections):

```ini
[GameNetLogger]
LogLevel=1
FilePrinting=True
ConsolePrinting=False
ScreenPrinting=False
Verbose=False
```

For turn alerts, `[Power]` must also be enabled with `FilePrinting=True` and `Verbose=True` (already configured by tools such as Hearthstone Deck Tracker; see the [HDT log.config guide](https://github.com/HearthSim/Hearthstone-Deck-Tracker/wiki/Setting-up-the-log.config)). HRL never modifies `log.config` automatically.

#### Avoiding the 10 MB Log Truncation Limit

Hearthstone's default per-file log cap is 10,000 KB (`Truncating log, which has reached the size limit of 10000KB`). To prevent long sessions from truncating `Power.log` or network logs, close Hearthstone, back up `client.config` in the Hearthstone installation directory (next to `Hearthstone.exe`), and add or update:

```ini
Log.FileSizeLimit.Int=-1
```

Restart Hearthstone to apply. HRL never modifies `client.config` automatically, and historical log cleanup protects the active session.

### Local Data Files

Stored in `%LOCALAPPDATA%\HsReconnectLite\`:
- `overlay.ini`: Floating button visibility (`enabled`), game-window attachment (`attachToGame`, default on, plus relative anchor `relX`/`relY`), free-floating position (`x`, `y`), hotkey (`hotkey`, `modifiers`), turn alerts (`flashOnTurn`, `notifyOnTurn`, `focusOnTurn`), and UI language (`lang=zh|en`). Missing or invalid keys fall back to defaults.
- `battle-net-path.txt` / `overwatch-path.txt`: User-selected executable paths.
- `reconnect-lite.log` (+ `.old`): Local runtime log rotated around 1 MiB.
- `diagnostics.txt`: Written on demand via **Save diagnostics** or `HRL.exe --inspect` (read-only, never disconnects). Scrub paths, PIDs, and IPs before attaching to public issues.

## Historical Log Cleanup

Runs at HRL startup and every 30 minutes in the background when a single `Hearthstone.exe` process is running. Inspects only regular `.log` files directly inside `Hearthstone_yyyy_MM_dd_HH_mm_ss` folders under the active game's `Logs` directory. When total size exceeds 256 MiB, deletes oldest sessions down to ~192 MiB without truncating individual files. Never follows reparse points/junctions, never deletes outside matched session folders, and always preserves the active session, sessions since process start (-10s margin), and the newest session.

## Close / Restart Hearthstone & Battle.net Dismissal

Closing Hearthstone ends the `Hearthstone.exe` process tree via `taskkill` (up to 5 s wait). Restarting waits an additional 3 s if the game was running, then invokes `Battle.net.exe --exec="launch WTCG"` up to 6 times (2 s observation each). Once Hearthstone is running, HRL waits up to 10 s for a visible main window and then sends a single `WM_CLOSE` to the uniquely matched visible unowned Battle.net main window (`Battle.net`, `Blizzard Battle.net`, or `战网`) belonging to the exact configured executable path.

## Overwatch Close, Restart & NEAC Cleanup

Both **Close OW** and **Restart OW** terminate only the verified `Overwatch.exe` path, then clean up `OWNeacClient.exe` and `NeacLoader.exe` from the same directory (re-verifying executable path on the open handle via `QueryFullProcessImageName` before termination to avoid PID reuse races). Restart sends up to 4 `--exec="launch Pro"` requests (4 s observation each), stops retrying once `Overwatch.exe` or same-directory NEAC launch receipt appears, and sends `WM_CLOSE` to Battle.net without waiting for the game window.

## Turn-Start Alerts (Taskbar Flash, System Notification & Force Focus)

`TurnReminder.cs` incrementally tails only the active Hearthstone session's `Power.log` in read-only shared mode (`FileShare.ReadWrite | FileShare.Delete`), without DLL injection or memory reads. All three switches (`My turn: Flash taskbar`, `My turn: System notification`, `My turn: Focus Hearthstone`) live on the shared right-click menu (floating button + tray icon) and persist immediately to `overlay.ini`. When all three switches are off, the monitor stops completely with zero background polling.

`TurnLogParser` identifies the local player from `GameState.DebugPrintPower()` / `GameState.DebugPrintGame()` (using `BACON_DUMMY_PLAYER` + `GameAccountId` in Battlegrounds Solo/Duos, falling back to `DebugPrintEntityChoices` in Constructed), and fires **only** when `PowerTaskList.DebugPrintPower()` (the client animation queue) transitions into the local player's `STEP=MAIN_READY` / `MAIN_ACTION`. This prevents premature alerts while Battlegrounds combat animations are still playing. Initial attach silently replays to EOF without alerting historical turns, and line tailing advances only on complete newlines to protect multi-byte UTF-8 characters.

Before alerting, HRL verifies the Hearthstone main window handle and process ownership; if Hearthstone is already the active non-minimized foreground window, no flash, notification, or focus change occurs. Flash uses `FlashWindowEx(FLASHW_ALL | FLASHW_TIMERNOFG)`. System notification uses native Windows toast banners (`NotifyIcon.ShowBalloonTip` with native notification sound) on Windows, and persistent D-Bus `org.freedesktop.Notifications` via `PyQt5.QtDBus` (native theme sound, in-place `replaces_id` update, falling back to `notify-send` / `QSystemTrayIcon.showMessage`) on Linux — **clicking the notification focuses Hearthstone on both platforms**. Force focus restores minimized windows (`SW_RESTORE`) and brings Hearthstone forward via `SetForegroundWindow` / `AttachThreadInput` / `SwitchToThisWindow`, falling back to notification/flash if OS foreground policy blocks activation.
