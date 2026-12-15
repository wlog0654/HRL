# HRL (Hearthstone Reconnect Lite)

[English](README.md) | 简体中文 · [Agent / LLM 指南 (`AGENTS.md`)](AGENTS.md) · [`llms.txt`](llms.txt)

支持 **Windows 与 Linux** 的《炉石传说》（及 Windows 端守望先锋 OW）轻量快捷工具：炉石一键精准拔线、回合开始提醒、游戏开关与快速重启、历史日志自动清理。Windows 端为单个免安装 `HRL.exe`；Linux 端位于 [`linux/`](linux/README.zh-CN.md)，面向 Proton / Wine / Faugus / Steam / Lutris（X11 桌面），采用最小权限 Netlink `SOCK_DESTROY` 断线器与普通权限 PyQt5 界面。

[下载最新版](https://github.com/wlog0654/HRL/releases/latest) · [反馈问题](https://github.com/wlog0654/HRL/issues) · [实现与测试](docs/architecture.md) · [更新记录](CHANGELOG.md)

## 概览

| 项目 | 说明 |
| --- | --- |
| 运行平台 | Windows 10 / 11 x64 与 Linux x86_64（X11，Proton / Wine / Faugus / Steam / Lutris） |
| 运行环境 | Windows：系统自带 .NET Framework 4.8（零外部依赖） · Linux：系统 Python 3 + `PyQt5` + `python3-xlib` + 极简 C 断线器（`gcc`） |
| 构建方式 | Windows：PowerShell + 系统 `csc.exe`（C# 5） · Linux：`make`（`gcc` + `unittest`） |
| 界面语言 | 简体中文 / English，首次按系统语言自动选择，右键菜单可随时即时切换 |
| 本机数据目录 | Windows：`%LOCALAPPDATA%\HsReconnectLite\` · Linux：`~/.local/share/HsReconnectLite/` |
| 命令行参数 | Windows：`--inspect`、`--smoke`、`--idle-probe` · Linux：`--inspect`、`--smoke`、`--disconnect` |
| 安全边界 | 不注入 DLL、不读游戏内存、不改防火墙、不上传任何遥测或日志 |
| 许可协议 | MIT（独立第三方工具，与 Blizzard Entertainment 无隶属关系） |

## 核心功能

- **炉石拔线**：单击悬浮按钮（`拔线` / `Drop`）或按全局快捷键（默认 `Ctrl+Shift+R`，支持按键自定义），通过 `SetTcpEntry(DELETE_TCB)` 仅关闭唯一确认的对局 IPv4 TCP 连接。
- **炉石回合提醒**：酒馆战棋或常规对局中，轮到自己回合（`PowerTaskList` 进入 `MAIN_READY` / `MAIN_ACTION`）且游戏不在前台时，支持在悬浮按钮右键与系统托盘右键独立开关「任务栏闪烁」和「强制切回炉石」。
- **炉石开启／关闭／重启**：支持结束炉石进程树或通过战网（`--exec="launch WTCG"`）启动／重启，检测到炉石窗口后自动向战网主窗口发送 `WM_CLOSE` 收起窗口。
- **OW 开启／关闭／重启与 NEAC 清理**：关闭指定目录的 `Overwatch.exe` 并一并清理同目录的 `OWNeacClient.exe`（任务管理器中可能显示为 `neacprotect`）与 `NeacLoader.exe`，避免战网一直显示“正在游戏中”；启动流程响应后自动收起战网。
- **历史日志定量清理**：每 30 分钟后台检查炉石 `Logs` 目录，超过 256 MiB 时按旧到新清理至约 192 MiB，始终保留当前与最新会话。
- **中英文界面**：默认跟随 Windows 显示语言；在右键菜单点击 `Language / 语言` 即可即时切换中英文并保存到本机 `overlay.ini`。

## 使用

1. 运行 `HRL.exe` 并允许管理员权限（Windows 调用 `SetTcpEntry` 关闭 TCP 连接需要管理员权限）。
2. 右键悬浮按钮或系统托盘图标可进行所有操作：
   - **拔线一次**（也可单击悬浮按钮或按 `Ctrl+Shift+R`）
   - **设置快捷键…**（支持 `Ctrl`/`Alt`/`Shift` 加字母/数字，或 `F1`–`F24`，`F12` 除外）
   - **显示悬浮按钮**（可拖动并记住坐标；隐藏后快捷键仍有效）
   - **到我回合：任务栏闪烁** ／ **到我回合：强制切回炉石**（两项独立开关，设置保存在本机）
   - **关闭炉石** ／ **重启炉石**（**游戏未运行时，点“重启”即可启动**）
   - **关闭ow** ／ **重启ow**（启动等待期间显示“取消等待”）
   - **保存连接诊断**（只读导出 `diagnostics.txt`，不执行拔线）
   - **Language / 语言**（即时切换中英文界面）

### 路径配置

| 功能 | 路径怎么配置 |
| --- | --- |
| 拔线、回合提醒、日志清理 | 自动读取正在运行的炉石位置，无需手填 |
| 开启／重启炉石 | 首次选择战网的 `Battle.net.exe`；关闭无需配置 |
| 关闭／重启 OW | 首次选择 OW 的 `_retail_\Overwatch.exe`；开启、重启还需选择战网 |

路径保存在本机 `%LOCALAPPDATA%\HsReconnectLite\`，支持中文和空格。软件移动或卸载导致路径失效时会重新弹出选择框；取消选择不会关闭游戏。NEAC 路径自动取自所选 OW 目录，无需单独配置。

## 行为与限制

HRL **不会做**以下事情：
- 不注入 DLL、不 Hook 渲染、不读写游戏内存、不修改游戏文件、不修改 Windows 防火墙。
- 无法确认唯一连接目标或 1119 端口缺少当前会话 `GotoGameServe()` 日志匹配时拒绝猜测。
- 闲置时不轮询网络连接；回合提醒两项开关均关闭时完全停止后台日志读取。
- 不自动修改炉石的 `log.config` 或 `client.config`，不发系统气泡通知，不上传任何数据。

使用提示：
- **拔线**：仅支持 IPv4 TCP，两秒内连按只算一次；悬浮按钮建议配合窗口或无边框模式。提示“已拔”只说明连接已关闭，不代表游戏已经重连成功。
- **回合提醒与炉石日志**：需在炉石 `log.config` 启用 `[Power]`（`Verbose=True`）；长对局建议在游戏目录 `client.config` 设置 `Log.FileSizeLimit.Int=-1` 避免 10 MB 单文件截断。详见[炉石日志配置](docs/architecture.md#炉石日志配置)。
- **收起战网**：相当于点击战网窗口的叉（发送一次 `WM_CLOSE`），遵循战网自己的关闭设置，不强制结束战网进程。
- **OW 清理**：仅限所选目录的 `OWNeacClient.exe` 与 `NeacLoader.exe`，不会在 OW 运行中清理 NEAC，也不触碰系统服务或驱动。

## 构建与测试

在 Windows PowerShell 中运行（使用系统自带 .NET Framework 4.x `csc.exe`，无需 Visual Studio 或 .NET SDK）：

```powershell
# 完整构建与 15 组测试（需要可交互桌面）
.\build.ps1

# CI / 无桌面模式（跳过 5 组桌面交互测试）
.\build.ps1 -SkipDesktopTests

# 构建、测试并生成 dist\HRL-<版本>-win-x64.zip 与 SHA256SUMS.txt
.\package.ps1
```

构建产物输出至 `build\HRL.exe`。默认测试不关闭真实游戏连接，也不会启动或关闭真实游戏。

## Linux 版（Proton / Wine / Faugus / Steam / Lutris）

Linux 版位于 [`linux/`](linux/README.zh-CN.md)（[English](linux/README.md)），完整复刻炉石核心体验（Netlink `SOCK_DESTROY` 精准断单条对局 TCP、`Power.log` + X11 `_NET_WM_PID` 回合提醒、半透明不抢焦点悬浮按钮、托盘右键菜单、X11 全局热键、历史日志定量清理、强关/重启炉石与中英双语切换）。仅给约 200 行 C 断线器 `hrl-sock-destroy` 赋 `cap_net_admin=ep`，GUI 主进程全程普通权限运行。

```bash
# Ubuntu / Debian 依赖
sudo apt install gcc python3-pyqt5 python3-xlib

# 编译、跑单测、安装到 ~/.local（即使仓库在双系统 NTFS 盘也可正常 setcap）并一次性授权
cd linux
make test
make install
sudo setcap cap_net_admin=ep ~/.local/libexec/hrl-sock-destroy

# 安全回环自测与启动（也可直接从应用程序菜单搜索 "HRL" 启动）
~/.local/libexec/hrl-sock-destroy --self-test
hrl-linux
```

## 文档导航

- [English README](README.md) · [Linux 使用指南 (中文)](linux/README.zh-CN.md) · [Linux Guide (EN)](linux/README.md)
- [实现与验证范围 (中文)](docs/architecture.md) · [Architecture & Verification (English)](docs/architecture.en.md)
- [AI Agent 仓库指南 (`AGENTS.md`)](AGENTS.md) · [`llms.txt`](llms.txt)
- [参与贡献](CONTRIBUTING.md) · [安全说明](SECURITY.md) · [更新记录](CHANGELOG.md)

MIT License。独立第三方工具，与 Blizzard Entertainment 无隶属关系。
