# Contributing / 参与贡献

## English

Compatibility fixes, clearer error messages, localization improvements, and measured resource-usage optimizations are welcome. Keep HRL manual-first, single-EXE, C# 5 compatible (`csc.exe` on .NET Framework 4.x), and free of third-party runtime dependencies or heavy frameworks.

1. Read [README.md](README.md), [docs/architecture.en.md](docs/architecture.en.md), and [AGENTS.md](AGENTS.md) before making changes.
2. Run `.\build.ps1` locally to verify all 15 test suites (CI skips 5 interactive-desktop suites; UI/window changes must be verified on an interactive desktop).
3. Tests must never touch real game connections, launch/terminate real games, or rely on local machine paths.
4. Keep user-facing text bilingual (`Strings.T(zh, en)`) and ensure tests pass under both `zh-CN` and `en-US` locales.
5. In PRs, describe the problem, new behavior, verification performed, and untested environments. Never commit personal logs, BattleTags/account IDs, decompiled code, game assets, or build artifacts.
6. In bug reports, include HRL version, Windows version, proxy/accelerator usage, reproduction steps, and scrubbed diagnostics.

---

## 简体中文

欢迎修复兼容性问题、改进错误提示、完善双语文案，以及有测量依据的资源占用优化。保持手动操作、单 EXE、兼容系统 `csc.exe`（C# 5）且无第三方运行时依赖；新增功能应有清晰用途，避免引入不必要的常驻轮询和大型框架。

1. 修改前请先阅读 [README.zh-CN.md](README.zh-CN.md)、[docs/architecture.md](docs/architecture.md) 与 [AGENTS.md](AGENTS.md)。
2. 本地运行 `.\build.ps1` 验证全部 15 组测试；修改窗口或菜单行为时需在交互桌面测试（CI 会跳过 5 组桌面交互测试）。测试不得操作真实游戏连接或真实游戏进程。
3. 新增用户可见文案需通过 `Strings.T(zh, en)` 同时提供中英文，并确保测试在 `zh-CN` 与 `en-US` 环境下均可通过。
4. 提交 PR 时说明问题、修改后行为、验证结果与尚未验证的环境。修复连接识别时请使用匿名样例；不要提交私人日志、战网 ID、本机路径、反编译源码、游戏资源或编译缓存。
5. 提交 Issue 请提供程序版本、Windows 版本、是否使用代理/加速器、复现步骤和脱敏后的诊断文件。
