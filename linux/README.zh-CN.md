# HRL Linux（炉石传说 Linux 版拔线与回合提醒）

[English](README.md) | 简体中文 · [主 README](../README.zh-CN.md) · [`AGENTS.md`](../AGENTS.md)

HRL 的轻量 Linux 移植版，面向在 **Proton / Wine / Faugus Launcher / Steam / Lutris**（X11 桌面）下运行《炉石传说》（酒馆战棋 / 常规对战）的玩家。

## 概览

| 项目 | 说明 |
| --- | --- |
| 运行平台 | Linux x86_64（已在 Ubuntu 24.04 LTS + X11 + `CONFIG_INET_DIAG_DESTROY=y` 真机验证） |
| 运行依赖 | 系统 Python 3 + `PyQt5`（`python3-pyqt5`）+ `python3-xlib` + 极简 C 断线器（`gcc`），零 pip 依赖 |
| 权限隔离 | 仅给约 200 行代码的 C 组件 `hrl-sock-destroy` 赋 `cap_net_admin=ep`，桌面 GUI 全程普通权限运行 |
| 本机数据目录 | `~/.local/share/HsReconnectLite/`（`overlay.ini`、`launcher-cmd.txt`、`reconnect-lite.log`、`diagnostics.txt`） |
| 命令行参数 | `--inspect`（只读连接诊断）、`--smoke`（GUI 启动自检，不拔线）、`--disconnect`（单次命令行拔线） |
| 安全边界 | 不注入 DLL、不读游戏内存、不改防火墙、不自动修改炉石 `log.config` / `client.config` |

## 核心功能

- **精准对局拔线（Netlink `SOCK_DESTROY`）**：单击不抢焦点的半透明悬浮药丸按钮（`拔线` / `Drop`）或按 X11 全局快捷键（默认 `Ctrl+Shift+R`，支持软件内自定义录入），通过 Linux 内核 `NETLINK_SOCK_DIAG` 仅销毁唯一确认的炉石对局 IPv4 TCP 连接。
  - `hrl-sock-destroy` 在断线前独立二次校验：调用方同 UID、`/proc/<pid>/comm == Hearthstone.exe`、`/proc/net/tcp` 处于 `ESTABLISHED` 且该 inode 归属目标 PID。
- **到我回合提醒（`Power.log` + X11 EWMH）**：只读增量尾读 `Power.log`，仅在 `PowerTaskList` 推进到本方 `MAIN_READY` / `MAIN_ACTION` 时触发，避免酒馆战斗动画未播完提前误切。按 `_NET_WM_PID` 精确匹配炉石窗口（不依赖中英文标题），支持「任务栏闪烁」与「强制切回炉石」独立开关；双开关关闭时彻底停止后台轮询。
- **炉石关闭 / 重启**：强制关闭经身份校验的 `Hearthstone.exe`（不碰战网），重启时调用用户配置的启动命令（`launcher-cmd.txt`，已装 Faugus 时自动识别战网条目）。
- **历史日志定量清理**：每 30 分钟后台清理炉石 `Logs`（超 256 MiB 裁至约 192 MiB），保护当前与最新会话，绝不跟随软链接。
- **中英文双语界面**：默认跟随系统语言，悬浮按钮与托盘共享右键菜单内可即时切换 `Language / 语言`。

## 安装依赖（Ubuntu / Debian）

```bash
sudo apt install gcc python3-pyqt5 python3-xlib
```

## 编译、安装与一次性授权

```bash
cd linux
make
make install
sudo setcap cap_net_admin=ep ~/.local/libexec/hrl-sock-destroy
```

> 说明：`make install` 会把 `hrl-sock-destroy` 安装到 `~/.local/libexec/`（Linux 原生文件系统，即使本仓库放在双系统共享 NTFS 盘上也能正常 `setcap`），同时创建 `~/.local/bin/hrl-linux` 命令与应用程序菜单图标。

运行安全回环自测（只断开自建 `127.0.0.1` 测试连接，绝不碰运行中的炉石）：

```bash
~/.local/libexec/hrl-sock-destroy --self-test
```

## 启动与测试

```bash
hrl-linux              # 启动悬浮按钮 + 系统托盘 + 全局热键
hrl-linux --inspect    # 只读 TCP 与日志诊断（不拔线）
hrl-linux --smoke      # 桌面启动自检并退出（不拔线）
hrl-linux --disconnect # 单次命令行触发拔线

cd linux && make test  # 运行全部 17 项单元测试与本地回环枚举测试
```

## 可选：开启回合提醒日志（`Power.log`）

HRL 不会自动修改炉石配置文件。如需启用「到我回合提醒」，请先退出炉石，备份 Proton 前缀中的 `drive_c/users/steamuser/AppData/Local/Blizzard/Hearthstone/log.config` 并写入：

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

长对局如需取消 10 MB 单文件日志截断限制，可在炉石安装目录的 `client.config` 中加入 `Log.FileSizeLimit.Int=-1`，重启炉石后生效。

## 卸载

```bash
cd linux && make uninstall
```
