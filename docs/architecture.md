# 实现与验证范围

[English](architecture.en.md) | 简体中文

程序入口负责单实例、按需 UAC 提权和只读诊断；`TrayContext` 将悬浮窗、托盘与快捷键汇入同一个异步操作，并进行防重入与两秒防连按。进程、连接及游戏日志线索每次重新读取。

`ConnectionSelector` 只选择唯一可靠的对局连接，`NativeTcp` 使用 IP Helper API 枚举 IPv4 TCP 表并通过 `SetTcpEntry(DELETE_TCB)` 关闭目标。拔线操作不会注入 DLL、读取游戏内存、修改防火墙或结束游戏进程。IPv6、UDP 与特殊代理拓扑不在当前实现范围内。

`HotkeyBinding` 限定允许的按键类型；`HotkeyRegistration` 通过消息窗口注册全局快捷键，两个 ID 轮换，先登记候选、保存设置，成功后释放旧注册。失败则释放候选、保留旧注册。录入窗口期间屏蔽回调，并检查消息键值以忽略旧消息。

Windows 会先分发已注册的快捷键，普通窗口的按键事件无法完整覆盖冲突录入。因此 `HotkeyCapture` 仅在录入窗口前台激活时安装临时低级键盘钩子，拦截支持的主键，并将后续注册、保存排入 UI 消息队列；失焦或关闭立即卸载。常规运行没有键盘钩子。退出与异步结果交错时先检查退出状态，界面结果使用 `BeginInvoke` 明确返回窗口线程。

配置文件用同目录临时文件加原子替换，兼容缺少快捷键字段的旧配置。运行日志有锁和体积轮换，读取游戏日志只取最多 256 KiB 的尾部。

`FloatingButton` 使用逐像素透明窗口，鼠标点击不激活游戏外窗口，拖动使用系统阈值；显示器变化与 DPI 变化时重新定位和绘制。默认启用「吸附到炉石窗口」（右键菜单可切换）：Windows 端由 `WindowAttachment.cs`（事件驱动 `SetWinEventHook` + 客户区坐标换算）、Linux 端由 `X11GameWindowTracker`（X11 `PropertyChangeMask` + `StructureNotifyMask`）追踪唯一炉石窗口，按相对锚点 `(relX, relY)` 跟随拖动与缩放，并在切离窗口、最小化或游戏退出时自动隐藏。菜单使用 Windows 原生弹出菜单，资源按使用周期释放。

`Strings.cs` 提供零依赖中英文切换（`UiLanguage.Zh` / `UiLanguage.En`）：启动时优先读取 `overlay.ini` 中的 `lang`，缺省时按 `CultureInfo.CurrentUICulture` 自动选择（中文系统默认中文，其他系统默认英文）。右键悬浮按钮或托盘图标中的 `Language / 语言` 可即时刷新所有菜单、托盘提示与悬浮按钮文字，并原子保存 `lang=zh|en`。

## 自动验证

`LogRetentionTests` 在独立临时目录中验证容量水位、旧到新删除、当前及最新会话保护、锁定文件跳过、取消和路径边界，不读取或删除真实游戏日志。

| 测试 | 验证范围 |
| --- | --- |
| LocalizationTests | 语言标识解析、格式化、中英文文案与按钮默认文字切换、`GameActions`/`HotkeyRegistration` 本地化错误及 `overlay.ini` `lang` 持久化 |
| LogRetentionTests | 容量水位、旧到新删除、当前及最新会话保护、锁定文件跳过、取消与路径边界 |
| TurnReminderTests | 酒馆单双人回合状态机、战斗动画期间屏蔽、重连、构筑模式、UTF-8 分片尾读与开关启停 |
| SelectionTests | 旧日志、目标 PID、登录端口、多候选与不可靠目标拒绝 |
| NativeTests | 自建本地套接字的 PID、地址、端口和状态枚举 |
| HotkeyTests | 按键规范、实际 Windows 注册冲突、失败回退、释放注册、持久化与录入 |
| HotkeyCaptureTests | 真实系统输入、已占用组合键录入、防误触其他程序及关闭/失焦释放捕获 |
| OverlayTests | 拖动阈值、负坐标、显示器位置恢复、相对窗口锚点与可见性规则及配置损坏恢复 |
| OverlayWindowTests | 实际悬浮窗交互、拖动、忙碌反馈与模拟 DPI 变化 |
| TrayIntegrationTests | 共享防重入、后台执行、错误处理与显隐 |
| DesktopUiTests | 图标尺寸、菜单状态及 USER / GDI 资源释放 |
| MenuVisualTests | 实际原生菜单打开、截图和取消 |

CI 明确跳过五组需要交互桌面的测试。测试通过不能代替真实对局兼容性验证；新版本不自动触发真实游戏拔线。不同物理显示器间的拖动、全部 Windows / 区服 / 代理组合仍需用户反馈。

API 依据：[RegisterHotKey](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-registerhotkey)、[WM_HOTKEY](https://learn.microsoft.com/en-us/windows/win32/inputdev/wm-hotkey)。F12 为调试保留键，因此不允许录入。

## 设置与诊断

### 程序路径

HRL 不依赖固定盘符或作者的安装目录。`battle-net-path.txt` 与 `overwatch-path.txt` 分别保存当前 Windows 用户选择的战网、OW 可执行文件绝对路径，位于 `%LOCALAPPDATA%\HsReconnectLite\`，不随发行包分发。

- 关闭炉石不需要任何路径；重启炉石通过用户所选战网的游戏库启动，不需要单独填写炉石安装位置。
- 战网要求选择 `Battle.net.exe`，OW 要求选择游戏目录中的 `_retail_\Overwatch.exe`，不要选择快捷方式或 `OWNeacClient.exe`。首次未配置或文件已不存在时会弹出选择框。
- 选择、校验和保存路径成功后才开始游戏操作；取消选择或保存失败不会关闭游戏。中文、空格路径通过程序路径参数传递，不拼接执行 shell 命令。
- OW 的 `OWNeacClient.exe` 和 `NeacLoader.exe` 始终从所选 `Overwatch.exe` 的同一目录推导，只处理匹配路径的进程；另一安装目录的同名进程不清理。
- 已保存路径仍存在但想切换安装位置时，先退出 HRL，将对应的路径配置文件改名备份，再打开 HRL 使用相应菜单重新选择。
- 拔线、连接诊断及历史日志清理由唯一运行中的炉石进程获取实际安装目录。无法唯一确认或访问路径时跳过，不扫描其他磁盘猜测位置。未运行炉石时不清理游戏日志。

### 炉石日志配置

某些对局服务器使用 1119，HRL 需要当前会话的 `Network.GotoGameServe()` 日志地址与实时连接精确匹配。只在本机手动修改过的游戏配置不会随 HRL 发布包传播；首次使用者若日志没有持续更新，可在关闭炉石后备份 `%LOCALAPPDATA%\Blizzard\Hearthstone\log.config`，在保留原有记牌器配置的基础上补充（已存在则更新，勿重复）：

```ini
[GameNetLogger]
LogLevel=1
FilePrinting=True
ConsolePrinting=False
ScreenPrinting=False
Verbose=False
```

重新打开炉石后生效。[HDT 配置说明](https://github.com/HearthSim/Hearthstone-Deck-Tracker/wiki/Setting-up-the-log.config)解释了日志配置位置及重启要求。HRL 当前不会自动修改此文件，也不修改游戏的单文件日志大小限制。遇到日志停止更新时，仍会拒绝猜测其他 1119 连接；清理历史日志不能恢复当前已停止写入的日志。

#### 日志达到大小上限时

2026-11-15 的本机排查发现：启用 `GameNetLogger` 后仍出现日志地址滞后，`Power.log` 同时记录了 `Truncating log, which has reached the size limit of 10000KB`。这是已确认的日志上限事件，但尚未证明它导致网络日志停止更新。

针对该上限，可在退出炉石后，备份实际游戏安装目录（与 `Hearthstone.exe` 同目录）的 `client.config`，保留其他内容，新增或更新下面这一行：

```ini
Log.FileSizeLimit.Int=-1
```

此配置用于取消日志文件大小限制，[已有开源记牌工具使用同一配置](https://github.com/mharrell/bobs-ledger#turn-on-hearthstones-logging)。重新打开游戏后才能生效，不能恢复已经停止写入的当前会话。只应编辑实际安装目录，不使用固定盘符。文件原先不存在时可新建；如需撤销，恢复备份，或仅删除新增的这一行。

该设置会允许当前会话日志持续增长；HRL 的容量清理保留当前会话，因此不是当前日志的硬容量上限。此次处理只在本机写入配置并核验内容，未验证重启后持续跨局的日志写入和拔线效果，不能据此承诺问题已彻底修复。HRL 可执行程序没有增加自动修改此配置的行为，发行包也不包含本机游戏配置。

炉石历史日志清理在 HRL 启动时及其后每 30 分钟于后台检查一次；未找到唯一炉石进程则跳过，不猜测安装位置。仅统计实际游戏安装目录 `Logs` 下符合 `Hearthstone_yyyy_MM_dd_HH_mm_ss` 命名的会话中直接包含的普通 `.log` 文件；总量超过 256 MiB 时，从最旧会话开始删除至不高于 192 MiB，单个文件不会被截断。当前进程启动前 10 秒至今的会话、创建时间落在此区间的会话以及最新会话全部保留；可清理文件不足时允许高于水位。

清理不跟随路径上的重解析点，不递归删除目录，不处理其他扩展名；删除前复核路径、长度及修改时间，变化或锁定文件跳过。退出时取消后续清理，清理失败与拔线互不影响。只写本地结果，不显示系统通知。该功能不修改游戏日志配置，不解除客户端的 10 MB 单文件上限，也不能让已停止写入的日志恢复。

运行数据保存在 `%LOCALAPPDATA%\HsReconnectLite\`，沿用旧版目录以兼容已有配置。`overlay.ini` 保存快捷键、按钮显示状态、吸附开关与相对位置（`attachToGame`、`relX`、`relY`，默认开启吸附）、自由悬浮位置、回合提醒开关（`flashOnTurn`、`notifyOnTurn`、`focusOnTurn`，默认关闭）以及界面语言（`lang=zh|en`，缺省时跟随系统语言）；缺少或损坏的字段回退到默认值。保存失败不会破坏原文件，快捷键保存失败则保留原绑定。

`reconnect-lite.log` 为本地运行日志，超过约 1 MiB 时轮换，最多保留一份 `.old`。右键“保存连接诊断”或执行 `HRL.exe --inspect` 可生成 `diagnostics.txt`，该操作只读取连接信息，不拔线。日志和诊断可能包含路径、PID 与服务器地址，提交 Issue 前请先脱敏；程序不会自动上传。

快捷键支持 Ctrl / Alt / Shift 加字母、数字，以及 F1–F24（F12 除外）。录入后即时保存，Esc 关闭录入窗口；恢复默认也会检查冲突。启动时绑定被占用，按钮仍可使用，也可右键重新设置快捷键。

## 构建与打包

使用 Windows PowerShell 5.1 与系统自带的 .NET Framework C# 编译器，无需 Visual Studio、.NET SDK 或 NuGet 包。

```powershell
# 完整构建与测试，需要可交互桌面
.\build.ps1
# CI：跳过五组桌面交互测试
.\build.ps1 -SkipDesktopTests
# 构建、测试并生成 ZIP 与 SHA-256 清单
.\package.ps1
# 从绘图源码重新生成多尺寸图标
.\tools\build-icon.ps1
```

默认测试不会关闭游戏连接。可选的 `build\NativeTests.exe --close-test` 需要管理员权限，只关闭测试进程自建的回环连接，不由默认构建运行。

## 关闭与重启炉石

右键菜单的“只关闭炉石（强制）”与“重启炉石”是独立于拔线的显式操作，会结束 Hearthstone.exe 进程树。后台调用系统 taskkill，最多等待约 5 秒退出；若原来运行着游戏，重启前额外等待 3 秒。通过战网 `--exec="launch WTCG"` 启动，最多发送 6 次请求，每次观察 2 秒，检测到进程后停止重试；进程出现不代表已经进入对局。

战网路径保存在本机 `%LOCALAPPDATA%\HsReconnectLite\battle-net-path.txt`，无效时通过文件选择器重新指定。先验证启动器路径，再关闭游戏。路径不包含在公开仓库或通用发布包中。

这些操作与拔线共用忙碌状态和两秒防连按保护；运行中禁用其他游戏操作，避免关闭、启动与拔线交错。退出 HRL 会取消等待及后续启动请求，已经执行的关闭操作无法撤销。只在操作期间短时查询进程，闲置不增加轮询。

`GameActionTests` 使用模拟运行环境验证关闭、启动、超时、有限重试、取消及路径配置；`GameMenuTests` 用无害回调验证菜单接线、防重入和恢复。默认测试不执行真实的游戏关闭或重启。

## 重启后收起战网窗口

检测到炉石进程后，最多再等待 10 秒确认可见游戏主窗口。确认后，仅向配置路径下、标题为“战网”或 Battle.net 的唯一可见无属主主窗口发送一次 WM_CLOSE 请求。发送前重新核对主窗口句柄与所属进程，身份不确定则保留窗口。其效果遵循战网自己的点叉设置，不强制终止战网进程，也不修改战网设置。

该步骤只在重启操作内执行，没有常驻监控。启动失败、窗口等待超时或取消时不关闭战网；战网已自行退出或关闭请求未能发送，不会将已成功启动的炉石报告为启动失败。发送请求不代表战网已经处理完成。

API 依据：[WM_CLOSE](https://learn.microsoft.com/en-us/windows/win32/winmsg/wm-close)、[PostMessage](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-postmessagew)。模拟测试验证窗口出现前后、超时、取消、窗口身份过滤与进程退出竞态，不自动重启游戏或操作真实战网窗口。

## OW 关闭、重启与 NEAC 残留

OW 提供关闭和重启两项操作。两者都先关闭指定路径的 Overwatch.exe，再清理同目录 OWNeacClient.exe 与 NeacLoader.exe，等待退出。关闭操作到此结束，不需要战网路径；重启操作再使用战网产品代码 Pro 启动游戏。OWNeacClient 在任务管理器中可能显示为 neacprotect。不会停止服务、修改驱动或绕过游戏保护，也不会在已运行的 OW 中单独清理 NEAC。

路径保存在本机 `overwatch-path.txt`。进程读取使用 QueryFullProcessImageName 的有限查询权限，终止前在同一个进程句柄上重新验证路径，避免 PID 复用误关。同名不同目录的进程不清理；读取身份或关闭失败会停止重启并提示。已退出进程视为已完成，清理后最多等待 10 秒。

OW 最多发送 4 次启动请求，每次观察 4 秒。只有尚未检测到实际 OW 或同目录 NEAC 进程时才补发，避免战网重新初始化时忽略首个请求。收到启动响应后立即请求收起战网并恢复菜单，不等待游戏窗口。未响应则在有限时间后结束，并记录错误；等待期间可以取消。独立操作取消与退出取消分开管理，取消后可继续使用其他操作。所有等待仅发生在手动操作期间。

测试覆盖启动不打断正在运行的游戏、NEAC 清理顺序、路径过滤、取消和进程退出竞态。1.5.0 开发时，经用户授权在空闲 OW 中实际检查了退出、残留清理、重启和战网收起；未修改游戏文件、账号或系统保护设置。

## 回合开始提醒（任务栏闪烁、系统通知与强制切回）

`TurnReminder.cs` 通过只读增量追踪唯一运行中炉石会话的 `Power.log` 检测本方回合开始，不注入 DLL、不读游戏内存。三个开关（`到我回合：任务栏闪烁`、`到我回合：系统通知`、`到我回合：强制切回炉石`）共享同一份右键菜单，因此悬浮按钮右键与系统托盘图标右键均可独立切换并即时保存到 `overlay.ini`。三项开关均关闭时后台监控完全停止，不轮询进程或日志。

解析器 `TurnLogParser` 基于 `GameState.DebugPrintPower()` / `GameState.DebugPrintGame()` 识别本方玩家（酒馆模式通过 `BACON_DUMMY_PLAYER` 与 `GameAccountId` 唯一区分，构筑模式回退至 `DebugPrintEntityChoices`），但仅在客户端实际动画队列 `PowerTaskList.DebugPrintPower()` 进入本方回合的 `STEP=MAIN_READY` / `MAIN_ACTION` 时触发，避免在酒馆战斗动画尚未播完时因服务端提前下发数据包而误切回。首次挂载已有日志时先静默回放至文件末尾，不对历史回合误报；尾读器按完整换行推进偏移，防止写入中的 UTF-8 多字节字符被截断。

提醒触发前先核验炉石主窗口句柄与进程归属；若炉石已处于前台且未最小化则不操作。任务栏闪烁使用 `FlashWindowEx(FLASHW_ALL | FLASHW_TIMERNOFG)`；系统通知在 Windows 端走系统托盘原生横幅通知（含系统提示音），Linux 端通过常驻 D-Bus `org.freedesktop.Notifications`（`PyQt5.QtDBus`）发送原生桌面通知（含系统主题提示音、保留在通知中心并通过 `replaces_id` 原地替换，不可用时回退 `notify-send` / 托盘消息），**双端均支持点击通知直接切回炉石窗口**；强制切回在最小化时先 `SW_RESTORE` 再通过 `SetForegroundWindow` / `AttachThreadInput` / `SwitchToThisWindow` 切至前台。同时开启强制切回与通知/闪烁时，若切回成功则不重复弹窗或闪烁，若被系统前台策略拦截则自动回退。若 `Power.log` 触发客户端 10000KB 截断上限，会在 `reconnect-lite.log` 记录一次提示。
