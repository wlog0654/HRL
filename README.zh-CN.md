# HRL (Hearthstone Reconnect Lite)

[English](README.md) | 简体中文

> **For AI Agents**: [llms.txt](llms.txt) · [AGENTS.md](AGENTS.md)

支持 **Windows 与 Linux** 的《炉石传说》（及 Windows 端守望先锋 OW）轻量快捷工具：酒馆一键精准拔线、到我回合提醒、快速关/重启与历史日志自动清理。

[下载最新版](https://github.com/wlog0654/HRL/releases/latest) · [实现与测试](docs/architecture.md) · [更新记录](CHANGELOG.md)

## 核心功能

- **精准对局拔线**：单击不抢焦点的半透明悬浮按钮（`拔线` / `Drop`）或按全局快捷键（默认 `Ctrl+Shift+R`，可自定义），仅关闭唯一确认的对局 IPv4 TCP 连接（Windows 走 `SetTcpEntry`，Linux 走内核 Netlink `SOCK_DESTROY`）。
- **悬浮窗吸附游戏**：默认开启（右键菜单可切换「吸附到炉石窗口」）。悬浮按钮按相对比例跟随炉石窗口移动与缩放，切到其他窗口、最小化或关闭游戏时自动隐藏；取消勾选可恢复桌面自由悬浮。
- **到我回合提醒**：只读增量解析 `Power.log`（等 `PowerTaskList` 进入 `MAIN_READY` / `MAIN_ACTION` 再触发，避免酒馆战斗动画未播完误切），右键可独立开关「任务栏闪烁」「系统通知（带系统提示音）」与「强制切回炉石」，三项均关闭时完全停止轮询。
- **游戏开关与重启**：强制关闭或快速重启炉石（Windows 端同时支持 OW 退出后清理同目录 NEAC 残留及重启后自动收起战网）。
- **历史日志清理**：每 30 分钟后台清理炉石 `Logs`（超 256 MiB 裁至约 192 MiB），始终保留当前与最新会话。
- **中英文界面**：默认跟随系统语言，右键菜单 `Language / 语言` 可即时切换。

## Windows 使用与构建

需 Windows 10 / 11 x64（系统自带 .NET Framework 4.8，零外部依赖）。

1. 前往 [Releases](https://github.com/wlog0654/HRL/releases/latest) 下载压缩包，解压后运行 `HRL.exe` 并同意管理员权限。
2. 单击悬浮按钮或按 `Ctrl+Shift+R` 拔线；右键悬浮按钮或系统托盘图标使用全部功能。

源码构建（PowerShell + 系统自带 `csc.exe`，无需 VS 或 .NET SDK）：

```powershell
.\build.ps1                   # 完整构建与 15 组测试
.\build.ps1 -SkipDesktopTests # 无桌面 / CI 模式
.\package.ps1                 # 构建、测试并打包 ZIP
```

## Linux 使用与构建（Proton / Wine / Faugus / Steam / Lutris，X11）

仅给约 200 行 C 断线器 `hrl-sock-destroy` 赋 `cap_net_admin=ep`，桌面 GUI 全程普通权限运行。使用方式与 Windows 版完全一致（单击悬浮按钮或按 `Ctrl+Shift+R` 拔线，右键图标设置全部功能）。

1. 前往 [Releases](https://github.com/wlog0654/HRL/releases/latest) 下载 `HRL-<版本>-linux-x86_64.tar.gz` 并解压。
2. 安装 Python 桌面依赖后运行 `./install.sh`（自动安装到 `~/.local`、创建应用菜单图标、执行一次 `setcap` 授权并做回环自测，无需自己编译）：

```bash
# Ubuntu / Debian（Arch: python-pyqt5 python-xlib ｜ Fedora: python3-qt5 python3-xlib）
sudo apt install python3-pyqt5 python3-xlib

./install.sh
```

3. 在应用程序菜单搜索 **HRL** 点击启动（或在终端运行 `hrl-linux`）。卸载执行 `~/.local/share/hrl-linux/uninstall.sh`。

从源码构建并打包：`sh linux/package.sh`（编译、跑完 19 项测试并生成 `dist/HRL-*-linux-*.tar.gz`）。

命令行参数：`--inspect`（只读连接诊断）、`--smoke`（启动自检）、`--disconnect`（Linux 单次拔线）/ `--idle-probe`（Windows）。

## 安全边界与说明

- **不侵入游戏与系统**：不注入 DLL、不读写内存、不改防火墙、不上传数据、不自动修改炉石 `log.config` / `client.config`。
- **回合提醒日志**：需手动在炉石 `log.config` 开启 `[Power]`（长对局可在 `client.config` 加 `Log.FileSizeLimit.Int=-1` 防 10 MB 截断），详见[实现与测试](docs/architecture.md#炉石日志配置)。
- **本机数据目录**：Windows `%LOCALAPPDATA%\HsReconnectLite\` · Linux `~/.local/share/HsReconnectLite/`。

MIT License。独立第三方工具，与 Blizzard Entertainment 无隶属关系。
