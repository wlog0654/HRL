# CLAUDE.md

Read [AGENTS.md](AGENTS.md) as the primary engineering guide for this repository (complete file map, build/test commands, localization rules, and safety invariants).

Key rules to keep in mind before editing:
- **C# 5 only**: Built with system .NET Framework 4.x `csc.exe` via `.\build.ps1`. Do not use C# 6+ syntax (`?.`, `$""`, `=>` expression bodies, `nameof`, `out var`, etc.) or add NuGet/external DLL dependencies.
- **Cross-locale tests**: CI runs on `en-US` while local users may run on `zh-CN`. Localize all user-facing strings via `Strings.T(zh, en)` and never rely on ambient OS language in test assertions.
- **Safety & privacy**: Never inject DLLs, read game memory, modify firewall rules, auto-edit Hearthstone `log.config`/`client.config`, hardcode local paths, trigger live game actions in tests, or commit personal paths/BattleTags/logs.
