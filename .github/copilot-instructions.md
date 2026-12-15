# GitHub Copilot Instructions

Follow [AGENTS.md](../AGENTS.md) as the single source of truth for this repository.

Critical constraints:
1. **C# 5 compatibility**: `build.ps1` uses built-in .NET Framework 4.x `csc.exe` with zero external packages. Avoid all C# 6+ syntax (`?.`, `$""`, expression-bodied members, `nameof`, `out var`, pattern matching, etc.).
2. **Bilingual UI & cross-locale tests**: Wrap all user-facing text in `Strings.T(zh, en)` (`src/Strings.cs`). Ensure `.\build.ps1` (full) and `.\build.ps1 -SkipDesktopTests` (CI `en-US`) pass cleanly.
3. **Safety & privacy boundaries**: No DLL injection, no game memory reads, no firewall changes, no auto-editing of Hearthstone configs, no hardcoded paths, no live game actions in tests, and no private data in commits or `package.ps1` output.
