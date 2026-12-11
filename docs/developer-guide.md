# QSerialTool 当前实现开发指南

> 文档版本：1.2  
> 软件版本：0.1.0  
> 对应基线提交：`5549f9e`  
> 更新时间：2026-11-04  
> 适用读者：维护者、测试人员和参与扩展的开发者

## 1. 文档职责

本指南记录当前代码的实际结构、接口、数据流和运行约束，不代替产品规划文档：

- 产品范围与原始设计：`docs/implementation-plan.md`
- 当前用户操作：`docs/user-guide.md`
- 关键架构决策：`docs/adr/`
- 构建与发布：`docs/build-and-release.md`
- 当前行为最终真值：源码和自动化测试

实现、接口、线程模型、配置 schema 或日志格式发生变化时，必须在同一提交中更新本指南；用户可见行为变化还必须更新用户手册。

## 2. 总体架构

代码采用 `src` 布局，依赖方向如下：

```text
bootstrap -> ui -> application -> domain
     |           |            |
     +---------->+------------+-> infrastructure implements domain ports
```

- `domain` 只依赖 Python 标准库，定义不可变模型、状态、错误、编解码、缓冲和外部能力协议。
- `application` 编排会话、Worker、日志和状态，不依赖 PySide6。
- `infrastructure` 实现 `Transport`、`PortScanner`、`ConfigStore`、`LogSink` 和 `Clock` 协议。
- `ui` 依赖 PySide6 与 application 控制器，通过不可变快照和记录更新界面。
- `bootstrap` 组装真实对象并启动 Qt 应用。

不能把串口 I/O、文件 I/O 或 Qt 类型放入 domain；也不能让 infrastructure 反向依赖 UI。

## 3. 关键公共模型与协议

### 3.1 `SerialConfig`

不可变串口配置，主要字段和默认值：

| 字段 | 默认值 | 约束 |
|---|---|---|
| `port` | 空字符串 | 未连接时可为空，连接前必须非空 |
| `baudrate` | `115200` | 正整数 |
| `bytesize` | `8` | `5`、`6`、`7`、`8` |
| `parity` | `N` | `N`、`E`、`O`、`M`、`S` |
| `stopbits` | `1.0` | `1`、`1.5`、`2` |
| `flow_control` | `none` | `none`、`xonxoff`、`rtscts`、`dsrdtr` |
| `dtr` / `rts` | `True` | 布尔值 |
| `encoding` | `utf-8` | `utf-8`、`gb18030`、`ascii` |

`validate()` 检查不依赖连接状态的字段；`validate_for_connect()` 额外要求端口非空。

### 3.2 记录与快照

- `LogRecord` 保存 UTC 时间、方向、原始 `bytes`、文本编码、文本和会话 ID；`hex_text` 不是存储字段，而是从 `raw` 按需派生的只读属性。
- `LogRecord.from_bytes()` 是创建串口记录的标准入口：构造和缓冲阶段不会预先格式化 HEX，只有 CSV 导出或 HEX 显示实际读取 `hex_text` 时才调用 `format_hex()`，避免每条记录常驻约 3 倍原始字节的 HEX 文本。`text` 省略时按编码完整解码，接收路径则传入 `decode_partial()` 跨块补全后的文本。
- `decode_partial(data, encoding)` 解码数据块中完整的前缀字符，返回 `(文本, 未完成的尾字节)`，不保留跨块状态；`IncrementalTextDecoder` 面向有状态的流式解码，两者共享同一套解码循环和 `<XX>` 占位规则。
- `SessionSnapshot` 保存会话 ID、标题、状态、配置、最后错误、RX/TX 字节数和累计淘汰记录数。
- 回调跨线程传递时只使用不可变 `LogRecord` 和 `SessionSnapshot`。
- `SessionPreferences.view_mode` 保存每个标签的 `split`/`terminal` 视图模式，默认 `split`；旧配置缺少该字段时按 `split` 迁移。
- `SessionPreferences.line_ending` 保存发送换行策略，默认 `lf`；旧配置缺少该字段时按 `lf` 迁移，显式保存的 `none` 不会被改写。
- `SessionPreferences.highlight_enabled` 保存终端视图高亮开关，默认 `True`；旧配置缺少该字段时按开启迁移。
- `SessionPreferences.wrap_enabled` 保存接收区自动换行开关，默认 `True`；旧配置缺少该字段时按开启迁移。
- `SessionPreferences.terminal_timestamp` 保存终端视图行时间戳开关，默认 `False`；旧配置缺少该字段时按关闭迁移。
- `SessionPreferences.terminal_input_mode` 保存终端输入方式，`line` 为本地行缓冲、`raw` 为逐键发送，默认 `raw`；旧配置缺少该字段时按逐键发送迁移，显式保存的 `line` 保持不变。逐键模式按文本编码发送并忽略发送格式，终端“格式”菜单固定显示文本且禁用；HEX 仍可用于行缓冲和分栏视图，切换终端输入方式不会覆盖分栏保存的 HEX 设置。
- `QuickCommand` 保存全局快捷发送名称、内容与 `text`/`hex` 格式，名称必填且全局唯一、最多 `40` 个字符，最多 `50` 条、每条内容最多 `2048` 个字符；构造时校验名称、内容、格式和 HEX 合法性。`AppConfig.quick_commands` 是全局共享列表，名称按 `casefold()` 判重；旧配置缺少该字段或名称时自动迁移，不提升 schema 版本。

### 3.3 终端模型

- `domain/terminal.py` 提供独立的行式滚动缓冲终端模型，不依赖 Qt 与 pyserial。
- `TerminalScreen.feed(text, *, timestamp=None)` 增量解析文本与 ANSI 转义序列，跨记录分片由内部待处理缓冲区拼接；`timestamp` 记为本次写入行的“首次出现时间”（CR 覆盖不更新，`reset()`、顶部淘汰和擦除到行尾删除行时随之丢弃，部分擦除的行保留），`row_time(index)` 供渲染方读取；`lines()`/`cursor` 返回只读快照供渲染，`reset()` 清空画面与解析状态。
- 渲染方按需取行：`row_count` 与 `row(index)` 避免整屏复制；`dirty_range()` 返回自 `clear_dirty()` 以来内容变化的行区间（右开），滚动淘汰只改变行索引、内容未变的行不算脏，索引随裁剪同步前移，渲染方可据此只改写变化行。
- `TerminalStyle`（`domain/terminal_style.py`）只保存语义样式（`fg`/`bg` 的 0-255 索引与 `bold`），由 UI 映射到当前主题，换主题无需重放数据；0-15 映射主题语义色，16-255 使用 xterm 调色板（16-231 色立方、232-255 灰度）；`TerminalCell` 带 `trailing` 标记双宽字符的右半格。
- 语义约定：LF 换行并回到行首，CR 仅回行首，BS 左移不擦除，HT 跳到下一个 8 列制表位；SGR 支持 0/1/22/30-37/39/40-47/49/90-97/100-107 与 `38;5;n`/`48;5;n` 的 256 色；`38;2;r;g;b`/`48;2;r;g;b` 真彩、斜体等未支持参数整组跳过，缺失后续参数时停止解析且不改动已有属性；CSI 支持 A/B/C/D/H/f/G 与 J/K，越界钳制。
- 未知、私有与带中间字节的序列整体吞掉；真彩、alternate screen、滚动区域和 OSC 不在范围内。
- 行数上限默认 5000，单行超过 500 列自动折行，超出上限裁剪最旧行。

### 3.4 外部能力协议

`domain/ports.py` 定义：

- `Transport`：打开/关闭、读取、待读字节数、完整写入、DTR/RTS 和打开状态。
- `PortScanner`：返回不可变的 `PortInfo` 元组（`device` 设备名 + `description` 友好描述；描述缺失或与设备名重复时为空串）。
- `Clock`：返回带时区 UTC 时间和单调时钟。
- `ConfigStore`：加载和保存应用配置。
- `LogSink`：打开、写入、刷新和关闭日志。

测试使用 Fake 实现替换这些协议，不依赖真实硬件。

## 4. 会话状态机

`SessionState` 的稳定值：

```text
disconnected -> connecting -> connected -> disconnecting -> disconnected
                      |                         |
                      +------> error <-----------+
```

`SessionStateMachine` 只允许以下显式转换：

- `connect()`：`disconnected/error -> connecting`
- `mark_connected()`：`connecting -> connected`
- `mark_connect_failed()`：`connecting -> error`
- `begin_disconnect()`：`connected -> disconnecting`
- `mark_disconnected()`：`disconnecting -> disconnected`
- `mark_cleanup_failed()`：`disconnecting -> error`
- `reset()`：`error -> disconnected`
- `close(force=False)`：`disconnected/error` 可关闭；活动状态必须显式 `force=True`

非法转换统一抛出 `InvalidStateTransitionError`，不得直接改写状态。

## 5. 线程、队列与并发边界

- Qt 主线程负责所有窗口和控件操作。
- 每个连接创建一个标准库 `threading.Thread`，名称为 `qserialtool-serial-worker`，不是 `QThread`。
- Worker 默认读取块大小为 `8192` 字节，读取超时 `50 ms`，关闭超时 `1 s`。
- 发送队列最大 `256` 个写入任务；队列满时抛出 `SendQueueFullError`，不阻塞 UI。
- Worker 每个 I/O 轮次先应用最新 DTR/RTS 状态并清空发送队列，再执行一次有界读取：突发写入在同一轮次连续写出，不被读取等待逐条限速；每完成一条写入后查询 `Transport.bytes_available`，若已有待读数据则以零超时读取一块并派发，避免持续发送时接收长期得不到调度。任一写入失败或已收到停止请求时立即结束本批写出。
- DTR/RTS 只保留最新状态：连续切换合并为一份，由锁保护，不再使用无界控制队列。
- `SessionController` 和 `SessionManager` 使用 `RLock` 保护共享状态。
- Worker 通过 `WorkerEventHandler` 回调 controller；UI 由 `QtSessionBridge` 把回调转换为 Qt 信号，并以 queued connection 投递到主线程。
- 控件不得读取 Worker 内部状态，只能读取 controller 的不可变快照或缓冲副本。

## 6. 关键数据流

### 6.1 连接

1. UI 从连接面板构造并验证 `SerialConfig`。
2. `SessionManager` 检查进程内是否已有其他活动会话占用同一端口。
3. `SessionController` 把状态切换为 `connecting`，创建并启动 `SerialWorker`。
4. Worker 创建 `SerialTransport`、调用 `open()`、应用 DTR/RTS。
5. 成功时 controller 进入 `connected`，关闭旧日志（若存在），并按偏好创建本次自动日志。
6. 失败时进入 `error`，发布用户可读错误快照，界面允许修改参数后重试。

### 6.2 接收

1. Worker 循环读取最多 `8192` 字节，单次超时 `50 ms`。
2. `on_bytes_received()` 用 `decode_partial()` 把上一块的残留尾字节与本次数据拼接后解码：完整字符立即成记录，未成形的尾字节保留到下一块，多字节字符不会因读取边界被拆散。
3. 断开、强制关闭或 Worker 停止时，残留尾字节按 `<XX>` 占位补一条接收记录，字节不会静默消失。
4. controller 同时写入有界内存缓冲和活动日志。
5. 记录通过回调发布，`QtSessionBridge` 将事件投递到 UI；日志记录逐条投递，状态快照在桥接层按 `50 ms` 合并，首个立即生效、后续只保留最新，避免高频接收时反复刷新状态条。
6. 接收面板根据暂停、RX/TX 过滤和文本/HEX 模式决定是否显示。

### 6.3 发送

1. UI 将文本编码或解析 HEX，再追加所选 CR/LF；构造出的 payload 为空时不调用 controller，也不弹空数据错误。
2. controller 要求状态为 `connected`，把非空 `bytes` 放入 Worker 的固定大小写队列。
3. Worker 在一个 I/O 轮次内连续取出并写出队列中的全部任务（单任务写入超时 `1 s`）；每完成一条写入后若 `Transport.bytes_available` 非零，则以零超时读取一块并派发，然后继续下一条；队列清空后回到常规读取。任一任务失败即停止本批写出并上报错误。
4. 成功后创建方向为 `tx` 的 `LogRecord`，进入和接收相同的缓冲、日志和 UI 数据流。

### 6.4 断开和退出

1. controller 状态切换到 `disconnecting`，Worker 设置停止事件并等待最多 `1.5 s`。
2. Worker 退出循环，关闭 `Transport`，最后触发 `on_stopped()`。
3. controller 刷新并关闭活动日志，然后把状态改回 `disconnected`。
4. 超时则进入 `error` 并记录“等待串口线程退出超时”。
5. 关闭标签时先调用 `begin_close(force=True)` 异步释放；标签保留并显示“正在断开”，收到 `SessionTab.closed` 后再从 `SessionManager` 注销并 `deleteLater()` 排队销毁，释放其控件树、端口轮询定时器和最多 `32 MiB` 的记录缓冲。退出程序时先对所有会话调用 `begin_close()`，由窗口的 `QTimer` 每 `50 ms` 检查 `is_closed`，全部完成后再 `close_all(timeout=0)` 并关闭窗口；超过 `2 s` 未完成则记录警告、强制收尾，避免 UI 线程同步等待。

## 7. 缓冲、配置与日志实现

### 7.1 内存缓冲

`RecordBuffer` 默认同时限制 `100,000` 条记录和 `32 MiB` 原始字节。字节上限可由 `AppConfig.receive_buffer_bytes` 配置为 `16 MiB`、`32 MiB` 或 `64 MiB`，切换后立即应用到全部会话并淘汰超限旧记录；超过任一限制时从最旧记录开始淘汰，单条记录超过总字节上限时抛出 `BufferCapacityError`。`clear()` 只删除当前记录，不重置累计淘汰数。`ReceivePanel` 只渲染最近 `2000` 条并把隐藏条数写成提示行，`QPlainTextEdit` 文档块上限固定为 `2002`，避免整表重插阻塞主线程。

### 7.2 配置持久化

`JsonConfigStore` 实现 schema version `1`：

- Windows：`%APPDATA%\QSerialTool\settings.json`
- Linux：`${XDG_CONFIG_HOME:-$HOME/.config}/QSerialTool/settings.json`
- 保存前先把现有文件复制为 `.bak`，再写入 `.tmp`，执行 `fsync()` 后用原子替换提交。
- atomically 替换失败时抛出 `ConfigIOError`。
- 读取到不可解析或不受支持的内容时，复制为 `settings.corrupt.<UTC时间>.json` 并返回 `None`。
- 单个无效会话会被跳过，其他有效会话继续加载。
- 配置 schema 版本由 `domain.types.CONFIG_SCHEMA_VERSION` 统一提供，基础设施和 UI 不各自硬编码。
- `AppConfig.data_font_size` 保存全局数据字号（默认 `0` 表示跟随系统），有效值为 `0` 或 `8..28`；旧配置缺少该字段时按 `0` 迁移，非法值会被拒绝。
- `AppConfig.receive_buffer_bytes` 保存全局接收缓存字节上限，允许 `1 MiB..512 MiB`，界面提供 `16/32/64 MiB` 三档，默认 `32 MiB`；旧配置缺少该字段时按默认值迁移。
- `AppConfig.quick_commands` 按顺序保存全局快捷命令；`JsonConfigStore` 逐条解码并跳过非法条目，超过 `MAX_QUICK_COMMANDS` 时截断，旧命令缺少名称时用内容预览或“快捷命令 N”补齐，重名自动追加序号；旧配置缺少该字段时按空列表迁移。
- `AppConfig.quick_send_visible` 保存右侧快捷发送面板的展开状态，默认 `False`；旧配置缺少该字段时按收起迁移。
- `MainWindow` 使用 `500 ms` 单次定时器合并保存请求，保存前用最近一次成功的 `AppConfig` 与当前快照比较，完全相同时跳过写盘，并在退出时先保存；退出保存失败会弹窗说明影响并询问是否仍要退出，自动保存失败只显示状态栏提示。标签标题取自 `SessionController.title`，可通过 `rename()` 修改（去空白后非空、最长 `MAX_SESSION_TITLE_LENGTH = 40`）；改名后广播快照并随 `SessionPreferences.title` 持久化。`view_mode` 也随标签保存；终端视图会暂存分栏比例，切回分栏时恢复。

### 7.3 自动日志

`LogService` 管理单个会话的连接期日志：

- 默认目录 Windows 为 `~/Documents/QSerialTool/Logs`；Linux 等平台为 `${XDG_DATA_HOME:-$HOME/.local/share}/QSerialTool/Logs`，可由用户覆盖。
- 连接成功时创建文件，断开时刷新并关闭。
- 文件名为 `QSerialTool_<清理后的端口>_YYYYMMDD_HHMMSS.<csv|txt>`；同名时追加数字后缀。
- 单个文件默认达到 `64 MiB` 后轮转：刷新并关闭当前文件，再用同一 sink 打开下一个分片，文件名依次追加 `_1`、`_2`；旧分片不会自动删除。`LogSink.bytes_written` 提供当前文件累计字节数，CSV 含表头。
- 每累计 `256 KiB` 或经过 `1 s` 时刷新一次，具体取决于先达到的条件；轮转前也会强制刷新。
- 日志错误（含轮转失败）保存为会话错误并停用自动日志，但不会中断串口 I/O。
- 日志偏好与错误协调：`SessionLogCoordinator`（`application/session_log.py`）管理偏好与 `LogService` 生命周期，`SessionRecorder`（`application/session_recorder.py`）维护缓冲、收发累计字节与跨读取块解码尾巴，`SessionErrorTracker`（`application/session_errors.py`）提供“只记首个错误”的共享槽位；控制器可选参数与标题校验集中在 `application/session_options.py`。

CSV 输出使用 `utf-8-sig` 和 RFC 4180 字段：`timestamp`、`direction`、`encoding`、`text`、`hex`。TXT 使用 UTF-8，格式为 `[本地时间] 方向 [编码] 文本`。

### 7.4 诊断日志与未捕获异常

`bootstrap/diagnostics.py` 在 `main()` 启动早期装配应用级诊断：

- `configure_logging()` 幂等地挂载滚动文件处理器，写入 `%APPDATA%\QSerialTool\logs\app.log`（Linux 为 `${XDG_CONFIG_HOME:-$HOME/.config}/QSerialTool/logs/app.log`），单文件上限 `1 MB`、保留 `3` 份备份，格式为“本地时间 级别 [线程名] 记录器: 消息”。
- `install_exception_hooks()` 接管 `sys.excepthook` 与 `threading.excepthook`，主线程和串口工作线程的未捕获异常带 traceback 写入诊断日志。
- `install_qt_message_handler()` 把 Qt 内部消息按级别转发到 `qserialtool.qt` 记录器。
- 串口打开失败、I/O 错误、自动日志写入失败、配置保存失败和端口枚举异常会分别写入 `WARNING` 或 `DEBUG` 级记录，便于事后排查。
- 诊断日志与用户可配置的“自动日志”相互独立：前者记录应用自身事件，后者逐条保存串口数据。
- `bootstrap/app.py` 的 `configure_desktop_entry()` 在创建 `QApplication` 后声明
  `setDesktopFileName("qserialtool")`，供 Linux 桌面环境把运行中的窗口关联到
  `scripts/install-desktop.sh` 安装的 `.desktop` 入口（见 `docs/build-and-release.md`
  的「Linux 桌面图标」）；其他平台该调用无副作用。

## 8. UI 层职责

- `MainWindow`：单行头部，不创建 `QMenuBar` 与 `QToolBar`；标签行兼作窗口标题栏——Windows 下去掉系统标题栏（`WS_CAPTION`）但保留可缩放边框（`WS_THICKFRAME`），`nativeEvent()` 把 Windows 原生消息转发给 `ui/window_chrome.py`：`WM_NCCALCSIZE` 在最大化时把客户区固定为显示器工作区，`WM_NCHITTEST` 在标签行空白处返回 `HTCAPTION`（标签、“+”与滚动按钮等控件交回默认处理），因此拖动、双击最大化/还原、右键系统菜单、边缘缩放、Aero Snap 与 DWM 阴影都保持原生行为；非 Windows 或离屏平台（`QT_QPA_PLATFORM=offscreen`）不启用原生钩子并回退系统标题栏，窗口按钮控件仍会装配，测试可完整检查控件树；标签栏右上角角落控件依次承载作用于当前标签的“收起设置”“终端/分栏”按钮（`main_actions._build_sidebar_button()`/`_build_view_button()` 创建，均为“图标 + 文字”的可勾选按钮，固定 `HEADER_BUTTON_SIZE_PX` 高；勾选态分别表示侧栏已收起与终端视图）、“☰”菜单（固定 `HEADER_BUTTON_SIZE_PX` 方形，与标签栏“+”同高；新建会话/关闭当前会话/清空接收区/主题/字号/使用帮助/关于/退出，其中“主题/字号”是互斥的可勾选子菜单）和窗口按钮（`WindowButtons`：最小化/最大化（还原）/关闭，objectName `windowControls`，按钮 40×28、objectName `windowMinButton`/`windowMaxButton`/`windowCloseButton`，tooltip 为“最小化/最大化（还原）/关闭”，最大化按钮按窗口 `WindowStateChange` 在 `window-maximize.svg`/`window-restore.svg` 间换图标并同步 tooltip，关闭按钮图标由 QSS `image` 规则绘制、悬停换白），菜单动作额外用 `addAction()` 挂到窗口以保留 `Ctrl+T/W/Q/L`（`Ctrl+L` 经 `_clear_current_receive()` 转发到当前标签的 `ReceivePanel.request_clear()`）（头部控件与“☰”菜单的构建位于 `ui/main_actions.py`：`build_main_actions()` 返回 `MainActions`，回调经 `MainActionCallbacks` 显式传入，“主题/字号”子菜单的每个可勾选动作用 `setData()` 携带配置值、经 `toggled` 把新值回传给回调（互斥竞争失败的取消勾选一侧忽略），`MainWindow._select_font_size()` 供放大/缩小/恢复默认动作同步勾选态，字号档位步进、惰性窗口置前与标签页外观应用等辅助也在该模块）；两个会话按钮的点击由 `MainWindow` 转发到当前标签的 `set_sidebar_visible()`/`set_view_mode()`，`_sync_header_buttons()` 在标签切换（`tabs.currentChanged`）、标签的 `sidebar_visibility_changed`/`view_mode_changed` 信号、新建与关闭标签后同步勾选态、文案与图标，无标签时禁用；新建按钮由 `ui/tab_bar.py` 的 `SessionTabBar` 提供：“+”是标签栏子控件，固定 `HEADER_BUTTON_SIZE_PX`（28px），objectName 为 `newTabButton`，图标是白色矢量加号 `ui/assets/plus.svg`（16px，白色在两套主题同值的 `accent_fill` 底上满足对比度），实心底、悬停、按下三态由 `style_qss.py` 的 `QToolButton#newTabButton` 规则取 `accent_fill`/`accent_fill_hover`/`accent_fill_pressed` 令牌；标签增删、改名、拖动排序、标签栏缩放与恢复显示时都会重新贴到最后一个标签右侧（`tabLayoutChange()`、`resizeEvent()`、`showEvent()`），标签总宽超出标签栏（QTabBar 启用内部滚动按钮）或按钮放不下时隐藏，点击发出 `new_tab_requested` 信号并由 `MainWindow` 接到新建会话；标签栏通过事件过滤器处理双击重命名与右键菜单（重命名…/关闭当前会话/新建会话），菜单动作作用于被点击的标签，右键坐标取 `QContextMenuEvent.pos()/globalPos()`（该类没有 `position()`/`globalPosition()`），重命名对话框用 `dialog.findChild(QLineEdit)` 设置长度上限（`QInputDialog.lineEdit()` 在 PySide6 未暴露），弹菜单与弹对话框分别抽成 `_show_tab_menu()`/`_ask_session_title()` 便于测试替换；负责标签、窗口状态与配置保存（内容未变化时跳过写盘），窗口最小尺寸 900×600；全部标签关闭后内容区显示空态引导（`ui/empty_state.py` 的 `build_empty_state()` 生成居中 `QLabel#emptyState`，与接收区“暂无数据”共用 muted 样式，覆盖标签行下方区域；文案里的“新建会话”是 `linkActivated` 链接，`MainWindow._on_empty_state_link()` 按 `NEW_SESSION_HREF` 转发到 `new_session()`（链接颜色在富文本解析时固化进字符格式，主题切换后由 `refresh_empty_state()` 先清空再设回文案强制重新解析），该标签不设 `WA_TransparentForMouseEvents`——无会话时内容区没有需要穿透的控件，接收区“暂无数据”空态仍保持穿透，另有“+”/`Ctrl+T` 与 `F1` 提示；`_sync_empty_state()` 在标签增删后显隐并 `raise_()`，`eventFilter` 捕获标签控件 Resize 时经 `_place_empty_state()` 跟随摆放；`SessionTabBar.sizeHint()` 在空标签时沿用最近观察到的行高，否则 QTabWidget 会按空 QTabBar 的尺寸把标签行连同“+”、☰ 与窗口按钮一起压成零高）；主题变化后对每个 `SessionTab` 重新应用数据区字号并调用 `refresh_theme()`。
- `HelpWindow`：由 ☰ 菜单“使用帮助”（`F1`）打开的非模态帮助窗口，左侧 `QListWidget` 目录、右侧只读 `QTextBrowser` 正文，中间用 `QSplitter` 分隔；正文由 `setMarkdown()` 渲染随包分发的 `ui/assets/user-guide.md`（与 `docs/user-guide.md` 逐字节一致，由单元测试守卫），目录取 `headingLevel() == 2` 的标题块并用 `block.position()` 记录位置，选中目录项时把 `QTextCursor` 移到该位置后 `ensureCursorVisible()`；资源缺失时只显示一行降级提示而不抛错；`MainWindow._show_help()` 懒创建并复用单实例。
- `AboutDialog`：由 ☰ 菜单“关于 QSerialTool”打开的非模态对话框，显示应用图标、标题、版本（`qserialtool.__version__`）、作者、GitHub 仓库与第三方组件声明链接、运行环境（`platform.python_version()` 与 `qVersion()`）和版权、许可证信息；链接经 `linkActivated` 交给 `QDesktopServices.openUrl()` 用系统浏览器打开而不是 `setOpenExternalLinks(True)`，便于单元测试替换 `QDesktopServices`；链接颜色取调色板 `Link` 角色（`_palette_roles` 用主题 `accent` 令牌填充，浅色深色都满足对比度测试）；尺寸按内容 `sizeHint()` 取固定值，系统字体变化时不裁字；`MainWindow._show_about()` 懒创建并复用单实例。
- `SessionTab`：用水平 `QSplitter` 组合左侧设置面板和右侧收发区；设置面板是 `QScrollArea`（objectName `sessionSidebar`，浅色面板底 + 右侧 1px 分隔线，卡片浮在面板上），内容控件挂在 `sidebar_content` 上并顶部对齐（末尾 `addStretch(1)`，多余高度留在面板背景而不是分组框内部），侧栏内容依次是“串口设置”“接收设置”（`ReceivePanel.settings_card`）和“日志与导出”三张卡片，侧栏内容与右侧收发区均以 `(8, 6, 8, 8)` 外边距留白、底部状态条在根布局保持通栏贴底；“收起设置”与“终端/分栏”是标签行顶部的全局按钮（`main_actions` 构建、`MainWindow` 接线），作用于当前标签并在新建、关闭与切换标签时同步文案、勾选态与禁用状态（侧栏用 `sidebar.svg`，终端/分栏随模式切换 `terminal.svg`/`split.svg`，均为“图标 + 文字”按钮）；终端视图隐藏 `SendPanel`、收起垂直分隔条，接收区末尾使用原始流内联输入；切回分栏恢复原比例，视图模式随标签持久化，底部状态条由 `state_indicator` 色点和 `status_label` 组成；快照标题变化时发出 `title_changed(str)`，由窗口据此刷新标签文本与 tooltip；快照状态变化时发出 `state_changed(SessionState)`，窗口用 `icons.state_icon()` 把标签图标换成对应状态色的实心圆点（颜色语义与状态条一致，随主题切换重绘），多标签并行时在标签栏即可定位出错或已连接的会话；工作线程按记录广播快照，但只有状态或配置变化时才刷新 `ConnectionPanel`、发送按钮和 `LogPanel`，状态点颜色变化时才重设样式表，其余快照只更新底部状态文本。`SessionTab` 另发 `sidebar_visibility_changed(bool)` 与 `view_mode_changed(str)`，`set_sidebar_visible()`/`set_view_mode()` 是窗口顶部按钮的唯一下游入口。视图切换（接收/发送分栏的显示与比例记忆）由 `ui/view_mode.py` 的 `ViewModeController` 承担并通过 `mode_changed(str)` 通知标签页，终端“发送设置”菜单为 `ui/terminal_send_menu.py` 的 `TerminalSendMenu`（只发选择信号，由标签页接线到收发面板；按钮挂在接收设置卡片的工具行，仅终端视图显示；菜单含“输入/格式/换行/历史”，逐键模式下格式菜单禁用，历史条目由标签页直接发送而不是回填草稿），底部状态条由 `ui/status_strip.py` 的 `StatusStrip` 承担：文本按“状态 | 端口 | 参数速览 | RX | TX”用 `" | "` 拼接，已连接时由 `format_serial_params()` 输出 `115200 8N1` 形式（启用流控时追加 `RTS/CTS` 等标签），`format_byte_count()` 按 1024 进制换算并保留一位小数（不足 1 KiB 显示 `B`），出错时在末尾追加 `last_error` 摘要；另有状态点颜色缓存与复制提示计时。
- `ConnectionPanel`：端口刷新、配置校验、连接/断开、DTR/RTS 和文本编码选择；`encoding_combo` 提供 `UTF-8`/`GB18030`/`ASCII` 三选一，`build_config()` 读取其 `userData`，并与其余连接参数一同在连接中禁用。表单标签右对齐，端口集合不变时不重建下拉框以保留输入光标；`set_refresh_active()` 按标签可见性启停轮询，自动枚举周期为 30 s，端口行右侧 `refresh_button` 可手动立即枚举（连接中与端口控件一同禁用；图标为 `refresh.svg`）。连接按钮的文字与图标随状态切换（`plug.svg`/`unplug.svg`/灰色 `unplug-disabled.svg`，仅“正在断开”禁用）。下拉项显示「设备名 · 描述」并用 `userData` 存设备名，端口框只显示设备名；`current_port()` 解析真正的端口值，`describe_port()` 供状态栏显示带描述的文本，弹窗宽度按最长项自适应（上限 480 px）。
- `ReceivePanel`：内存缓冲显示，并把显示/过滤控件集中到挂进左侧栏的“接收设置”卡片（`settings_card`，objectName `receiveSettings`；格式、时间戳、终端时间戳、方向过滤、暂停、清屏、高亮、自动换行、自动滚动，其中暂停/清屏为带图标按钮，暂停态在 `pause.svg`/`play.svg` 间切换）；输出控件为 `TerminalOutput`，`set_terminal_input_mode()`/`terminal_input_mode` 转发行缓冲/逐键模式，`set_terminal_input_enabled()` 在会话未连接时禁用逐键发送；空态不用 `setPlaceholderText`，而是挂在输出视口上的居中提示 `empty_state`（objectName `emptyState`，加粗“暂无数据”加一行说明，带 `WA_TransparentForMouseEvents` 不影响选中与滚动，视口尺寸变化时经 `eventFilter` 重新居中），`_sync_empty_state()` 在重渲染、追加渲染、清屏与终端/分栏切换后按“分栏模式且文档为空”显隐，终端视图保持隐藏以免与块状光标重叠。高频数据按 `30 ms` 合并窗口批量渲染：空闲后的第一条立即显示以保留输入回显，同一窗口内到达的记录先攒着再由单次定时器一次插入；暂停、清屏和整屏重绘前调用 `_discard_pending()` 丢弃尚未渲染的记录，避免陈旧内容晚到。卡片按视图模式整行显隐：`set_terminal_mode()` 切换格式/时间戳/RX/TX 行与高亮/终端时间戳行，工具行（`add_settings_tool()` 追加的终端“发送设置”按钮）只在终端视图出现；控件在构造时即挂到面板上，任何可见性写入都发生在有父级之后，避免 Qt 把无父控件显示成带系统标题栏的顶层窗口（启动期小窗闪烁）。终端模式把 RX 文本连同记录时间戳喂给 `TerminalScreen` 后按网格渲染，可选的终端行时间戳由仅终端模式可见的 `terminal_timestamp_check` 控制（默认关闭、随标签保存并同步到 `TerminalOutput.set_show_timestamps()`），RX/TX 过滤仍隐藏且不应用；首次进入终端视图时用最近 2000 条 RX 文本（含时间戳）重建模型，切换回分栏时丢弃，暂停时继续喂模型但冻结渲染，清屏同时重置模型；草稿不写入记录缓冲或导出。取色走 `theme_manager.data_colors()`，分栏视图按方向分层着色：时间戳用 `system` 灰、`RX`/`TX` 前缀用 `rx`/`tx` 方向色加粗、正文用 `text` 默认色，`SYSTEM` 记录整行灰色；分栏记录的片段着色与过滤判断由 `ui/receive_format.py` 的纯函数（`record_segments()`/`should_show()`）提供，面板只负责把接收设置控件状态传入并转发渲染。
- `SendPanel`：分栏视图使用两行标题（格式/换行/发送、历史/间隔/周期）、文本/HEX 编码和周期发送；编辑器使用等宽字体，标题行下拉框与按钮统一为 `CONTROL_HEIGHT_PX`；发送按钮带白色纸飞机图标（未连接时为灰色 `send-disabled.svg`），周期按钮在 `timer.svg`/`stop.svg` 间切换。编辑器安装事件过滤器：无选区且光标位于首行/末行时，`↑`/`↓` 浏览发送历史（越过最新条目恢复进入浏览前的草稿与光标位置），多行文本中间的方向键保持默认光标移动。编辑器占位提示与发送按钮 tooltip 分别展示 `Ctrl+Enter` 发送与 `↑`/`↓` 历史导航提示。终端视图不再使用独立发送控件，`send_content()` 负责发送内联终端提交的单行文本；构造出的 payload 为空时直接视为成功无操作，不调用 controller。`send_quick_command()` 供右侧快捷面板调用：文本命令按当前会话编码并沿用当前换行，HEX 命令用 `parse_hex()` 精确发送，不写入发送历史、不改变编辑器或周期发送状态。
- `QuickSendPanel`：窗口右侧常驻的全局快捷命令面板，由 `MainWindow` 的中央水平布局与标签内容并列，固定宽度 `320 px`；标签行顶部“快捷发送”按钮（`send-neutral.svg`）控制展开/收起，展开后不因点击其他区域、切换标签或进入终端视图自动收起，状态保存到 `AppConfig.quick_send_visible`。面板列表由 `QuickCommandRegistry` 持有并广播，行内只显示格式徽标和名称，完整名称与发送内容放在 tooltip；新增表单包含名称、内容和格式三部分，名称必填且按 `casefold()` 判重。面板保存编辑索引和原始命令：编辑按钮回填表单，“新增”切换为“保存”并显示“取消”；保存时允许保留自身名称、只与其他条目判重，删除正在编辑的条目会退出编辑；注册表外部变化时按原始命令重新定位，找不到则取消编辑。快捷发送拆分为 `ui/quick_send_registry.py`（全局注册表）、`ui/quick_send_row.py`（行控件、拖动手柄和可接收拖放的列表）与 `ui/quick_send.py`（右侧面板和表单）。拖动时 `QuickCommandRow` 通过 `QDrag` 携带源索引，`QuickCommandList` 按落点与各行中心点计算插入位置并绘制指示线完成重排，长列表拖到边缘自动滚动；重排只改变 tuple 顺序，随后由注册表广播并保存。新增、编辑、删除和重排即时同步到所有标签并进入 `AppConfig.quick_commands`；`MainWindow` 在标签切换和连接状态变化时同步行发送按钮，并把发送请求路由到当前 `SessionTab` 的 `SendPanel.send_quick_command()`。文本和 HEX 的发送规则与 SendPanel 一致；未连接时行发送按钮禁用。
- `TerminalOutput`：按 `TerminalScreen` 快照渲染网格，把连续同样式单元格合并成运行段写入文档，块状光标用 `paintEvent` 叠加绘制，并由 `QTimer` 按 530ms 周期闪烁：`_cursor_blink_active()` 要求终端模式、`has_screen`、控件可见与焦点四者齐备，失焦、隐藏、清屏或退出终端即停表；输入（`keyPressEvent()`/`inputMethodEvent()` 与 `_input` 的 `after_edit` 回调）、渲染和聚焦经 `_touch_cursor()` 把光标复位为实心并重新计时，隐藏帧只跳过光标绘制不影响正文；输入分为行缓冲与逐键两种模式：行缓冲在模型光标处渲染本地草稿，支持回车提交、多行粘贴逐行发送，普通 `↑`/`↓` 经原始字节通道原样透传给设备（`ESC[A`/`ESC[B`），`Shift+↑`/`Shift+↓` 召回本应用发送历史；逐键模式不维护草稿，按 `ui/terminal_keymap.py` 的映射立即发送字符和 xterm 序列，`ShortcutOverride` 在终端聚焦时接管 `Ctrl+A–Z`（包括 `Ctrl+T/W/L/Q`），`Ctrl+Shift+C/V 或 Ctrl+Insert/Shift+Insert` 复制粘贴、`Ctrl+C` 发送 `03`，输入法只发送 commit 文本，未连接时由 `set_raw_input_enabled()` 静默禁用。两种模式都采用仅设备回显，行缓冲提交成功后移除本地草稿，TX 记录不在终端视图渲染；画面只渲染最近 2000 行，更早的滚动历史由模型保留。逐帧更新走增量路径：只删除滑出窗口的顶部行、追加新行并改写 `dirty_range()` 标出的变化行与光标行，仅在屏幕对象更换、行数收缩（重置或擦除到行尾）、窗口整体滑出或 `render_screen(..., full=True)` 强制整屏重建时重新输出全部行；每次渲染后由渲染方调用 `clear_dirty()` 消费脏行标记。`set_show_timestamps()` 开启时，整屏重建、增量改写、追加与光标行四个行写入点都会先插入 `format_timestamp()` 生成的灰色时间前缀；高亮按单元格索引取色、草稿光标位置基于实际文档位置，均不受前缀影响，但选中复制会包含前缀。分栏视图用 `append_segments()` 按 (文本, 颜色, 加粗) 片段追加一行，批量追加走 `append_lines()`（一个编辑块内写入多行、只滚动一次），`append_text()` 保留为单色快捷方式。鼠标左键按下到释放期间置位 `_mouse_selecting`（`mousePressEvent()`/`mouseReleaseEvent()`），冻结渲染路径对文本光标与视图的移动——`_input.place_cursor()`、`_scroll_after_update()` 与渲染引擎的延迟判断都把它视同“已有选区”，避免数据帧把拖选锚点抢到文档末尾；释放时仍有选区则继续延迟渲染并暂停自动滚动，只是单击（无选区）则立即补上延迟渲染并恢复自动滚动；释放事件先交给 Qt 基类处理完再解除拖选保护，`place_cursor()` 遇到已有选区时也不再改写光标；终端视图锁定选中时的滚动位置，内部清空选区时同时恢复选区与滚动条位置；分栏视图选中期间由 `ReceivePanel` 暂停追加并保留待刷新标记，取消选区后从控制器缓冲整屏补渲染。控件由协作模块组成：`ui/terminal_screen_renderer.py` 承担整屏重建与增量改写，`ui/terminal_render_plan.py` 规划渲染窗口几何与重写行，`ui/terminal_inline_input.py` 维护行缓冲草稿或逐键发送，`ui/terminal_keymap.py` 提供按键到文本/xterm 序列的纯函数映射，时间前缀、单元格格式与高亮索引映射由 `ui/terminal_render_format.py` 提供。原始字节发送通道：`ReceivePanel.set_raw_send_handler()` → `TerminalOutput` → `TerminalInlineInput`，由 `SessionTab._send_raw_bytes()` 转发到 `controller.send()` 并复用发送失败提示；逐键文本走 `set_text_send_handler()` → `SessionTab._send_terminal_text()`，按会话编码后复用同一发送通道。
- 终端模式高亮：渲染每行前由 `ui/terminal_render_format.py` 的 `highlight_overrides()` 调用 `terminal_highlight.find_highlights()` 识别 IPv4/MAC（`address`）、URL/邮箱（`link`）与关键字 OK/SUCCESS/PASS（`success`）、ERROR/FAIL（`error`）、WARN（`warning`）；关键字大小写不敏感、整词匹配，命中区间按 URL→邮箱→MAC→IPv4→关键字先到先得、重叠跳过；只有前景色未被 ANSI 显式设置的单元格才用 `theme_manager.highlight_colors()` 的对应颜色覆盖，其它属性不变。接收设置卡片中终端视图专属的“高亮”勾选框（默认勾选）通过 `TerminalOutput.set_highlight_enabled()` 统一开关整层高亮，并随 `SessionPreferences.highlight_enabled` 持久化。
- `LogPanel`：以“日志与导出”分组呈现自动日志设置、打开目录和导出当前缓冲；网格布局为“自动保存 + 格式”一行、“目录”标签 + 整宽路径输入框一行、“选择目录/打开目录”等宽一行、“导出当前缓冲”整宽一行、状态文本一行，且不设行拉伸，因此面板贴合内容、最小宽度可放进侧栏最窄宽度（按钮不设最小宽度会被裁切，因此按最长 `sizeHint()` 统一 `setMinimumWidth()` 并全部 `Expanding`）。长路径状态文本不参与最小宽度计算，并按标签宽度做中间省略，完整路径保留在 tooltip。“导出当前缓冲”的默认文件名为目录框当前路径下的 `QSerialTool_export.<csv|txt>`，目录为空时回落到默认日志目录。
- `theme_manager`：`apply_theme()` 以 `style_sheet.tokens()` 为唯一取色来源，先把应用主题声明给 Qt 配色方案（`QStyleHints::setColorScheme()`：浅色/深色显式覆盖，「跟随系统」重置为 `Unknown` 后读取系统真实配色；Windows 平台插件据此维护原生窗口边框的沉浸式深色属性），再设置调色板（`Base` 取 `editor`、`Window` 取 `window`、`Highlight` 取 `accent_fill`，深色下额外指定禁用态文字）和全局 QSS，并按主题重设占位符文字颜色；`resolved_theme()`、`data_colors()`、`ansi_colors()` 和 `data_font()` 提供主题解析结果、数据区配色（`DataColors` 含正文 `text`、方向 `rx`/`tx`、`system` 与状态色）、ANSI 16 色和等宽字体；`ansi_color()` 把 0-255 索引映射为颜色（0-15 主题语义色，16-231 为 xterm 色立方，232-255 为灰度），`highlight_colors()` 提供终端模式高亮的地址、链接与成功/失败/警告关键字颜色；`CONTROL_HEIGHT_PX = 24` 是标题行与顶栏控件的统一高度。
- `style_sheet`：`ThemeTokens` 保存浅色/深色两套设计令牌，`build_stylesheet()` 用令牌生成卡片、标签栏、侧栏面板（`sessionSidebar`）、下拉框、勾选框、滚动条、菜单、接收区空态（`emptyState`）等控件的 QSS（模板本体在 `ui/style_qss.py` 的 `render_qss()`，`build_stylesheet()` 保留为公共入口）。渲染数据区的 `editor` 必须与 palette `Base` 取同一令牌，否则对比度测试将不再反映真实渲染；QSS 刻意不声明 `font-family`/`font-size`，数据区等宽字体仍由 `data_font()` 在控件上设置。资源放在 `ui/assets/`，`assets_dir()` 兼容 PyInstaller 单文件解包目录，`app_icon()` 读取其中的 PNG 作为窗口图标；下拉箭头、勾选标记、标签关闭按钮与标题行窗口按钮引用同目录的 SVG（`chevron-*.svg`、`check*.svg`、`plus.svg`、`close.svg`、`window-*.svg`，标签关闭按钮由 `QTabBar::close-button` 规则引用、悬停换强调蓝 `close-hover.svg`，关闭窗口按钮由 `QToolButton#windowCloseButton` 规则绘制、悬停换白 `window-close-active.svg`），新增资源需登记到 `pyproject.toml` 的 `package-data` 与 `packaging/qserialtool_common.py` 的 `DATAS`（两者当前以 `ui/assets/*.svg` 通配符与整目录收录，新增 SVG 无需逐项登记）。
- `icons`：`ui/icons.py` 提供 `svg_icon(name)`（按名加载 `ui/assets/<name>.svg`，缺失时返回空图标而不抛错）与 `set_action_icon(button, name)`（设置图标并按 `ACTION_ICON_PX = 14` 统一缩放）；动作图标统一为 16×16 viewBox、描边 1.6 圆头圆角的 SVG，颜色写在资源里：中性灰 `#8A9199` 用于浅色底控件，白色只用于 `accent_fill` 实心按钮；状态相关按钮通过换图标表达状态——暂停↔继续（`pause`/`play`）、开始周期↔停止周期（`timer`/`stop`）、终端↔分栏（`terminal`/`split`）、连接↔断开（`plug`/`unplug`，正在断开用灰色 `unplug-disabled`）、窗口最大化↔还原（`window-maximize`/`window-restore`）。`QToolButton` 默认只显示图标，需要“图标 + 文字”外观时必须显式设置 `ToolButtonTextBesideIcon`（标签行顶部的侧栏折叠、终端/分栏与接收设置卡片里的发送设置三个按钮）。
- `window_chrome`：`WindowButtons` 控件（最小化/最大化（还原）/关闭，button 尺寸 40×`HEADER_BUTTON_SIZE_PX`、图标 16px）、Windows 原生标题栏钩子与 Linux 无边框标题行。`uses_custom_title_bar()` 决定是否装配窗口按钮并启用自绘标题行（Windows 桌面与 Linux `xcb`/`wayland`，离屏平台跳过），`uses_native_chrome()` 决定是否启用 Windows 原生钩子；`enable_custom_title_bar()` 在窗口创建后去掉 `WS_CAPTION` 并 `SetWindowPos(SWP_FRAMECHANGED)` 生效，`handle_native_event()` 处理 `WM_NCCALCSIZE`（最大化时客户区取 `MonitorFromWindow` 的工作区）与 `WM_NCHITTEST`（`ScreenToClient` 把命中点换算为窗口逻辑坐标，`window.childAt()` 取窗口内最深子控件后由 `is_title_drag_point()` 判断是否落在标签行空白处，是则返回 `HTCAPTION`）；`apply_window_theme()` 按最近一次解析的主题兜底直写 DWM 窗口属性：沉浸式深色边框（`DWMWA_USE_IMMERSIVE_DARK_MODE`，属性 id 20，Win10 1903 前回落 id 19）由 Qt 平台插件按 `apply_theme()` 声明的配色方案维护，直写一份作为兜底，消除保留 `WS_THICKFRAME` 后 DWM 按浅色绘制边框在深色主题下露出的白色窗缘，并声明 Win11 圆角偏好（`DWMWA_WINDOW_CORNER_PREFERENCE`），同时把 1 像素的窗口边框描边（`DWMWA_BORDER_COLOR`，属性 id 34，经 `_border_colorref()` 取主题窗口底色的 COLORREF）统一为窗口底色，消除系统默认描边在深色主题下顶部露出的浅色细线，两个主题观感一致，属性调用失败按 HRESULT 静默降级，`MainWindow._sync_window_chrome()` 在启动应用主题与“主题”子菜单切换后调用它；`keep_window_hidden()` 在 `MainWindow` 构造中默认几何确定后与 `bootstrap.main` 调用 `show()` 前，对尚未显示的原生窗口执行一次 `ShowWindow(SW_HIDE)`（窗口已被应用显示、离屏或非 Windows 时直接返回），压住部分启动路径上系统在构造中途把主窗口按默认尺寸与系统标题栏提前显示约一秒再跳变到保存状态的问题，把第一个可见帧留给应用自己的 `show()`；win32/dwmapi 调用全部经 ctypes 自建的 `MSG`/`RECT`/`NCCALCSIZE_PARAMS`/`MONITORINFO` 结构体，`_api()` 用 `lru_cache` 懒加载 user32/dwmapi 并设置 64 位安全签名（`GetWindowLongPtrW` 优先、旧接口回落）；已知取舍见 `docs/adr/0002-custom-title-bar.md`（Win11 悬停最大化按钮不弹贴靠布局浮窗），Linux 实现与取舍见 `docs/adr/0003-linux-custom-title-bar.md`。
- Linux 无边框标题行：`enable_linux_custom_title_bar()` 用 `FramelessWindowHint` 去掉系统装饰；`_LinuxTitleBarFilter` 监听标签栏事件，空白处左键按下走 `QWindow.startSystemMove()`、双击切换最大化/还原、右键经 `show_window_menu()` 弹菜单——xcb 下复用 Qt 已打开的 X11 Display 发送 `_GTK_SHOW_WINDOW_MENU` ClientMessage 请求系统原生菜单，wayland 或原子/窗口 ID 不可用时回退 `build_window_menu()` 自绘菜单；`_LinuxResizeFilter` 是应用级事件过滤器，在窗口四边/四角 `_RESIZE_MARGIN_PX = 6` 像素内按下时调用 `startSystemResize()`，按需为事件经过的控件开启 `WA_Hover`，用 `QApplication` 覆盖光标反馈缩放方向，并在窗口隐藏/关闭/状态变化时恢复；`resize_edges_for()` 为纯函数，负责局部坐标到边缘组合的判定。
- `QtSessionBridge`：把 Worker 线程事件转换为 Qt 信号。
- 数据字号：`theme_manager.DATA_FONT_PRESETS` 与 `data_font(size)` 生成数据区字体（`size=0` 时保持系统默认），`ReceivePanel.set_data_font_size()`、`SendPanel.set_data_font_size()` 与 `SessionTab.set_data_font_size()` 逐层转发；☰ 菜单的“字号”子菜单默认勾选“跟随系统”，档位列表为“跟随系统”加预设 `9..24`，勾选改变时立即应用到所有标签页并持久化为 `AppConfig.data_font_size`。`MainWindow` 的“字号”动作（`Ctrl+=`/`Ctrl++` 放大、`Ctrl+-` 缩小、`Ctrl+0` 恢复默认，并挂在 ☰ 菜单的字号子菜单）经 `_zoom_font()` 按预设档位步进；`SessionTab` 在接收区与发送编辑区的 `viewport()` 上安装 `ui/font_zoom.py` 的 `FontZoomFilter`，把带 `Ctrl` 的滚轮事件转成 `font_zoom_requested(int)` 信号。全局样式表在控件挂载和主题切换时会重新 polish 并覆盖显式设置的字体，因此 `MainWindow` 在 `addTab()` 之后以及 `_theme_changed()` 里都会重新调用 `set_data_font_size()`，字号不会因换主题而回退。
- 自动换行：接收设置卡片的 `wrap_check`（默认开启）经 `ReceivePanel._settings_changed()` 调用 `TerminalOutput.set_wrap_enabled()`；开启时控件使用 `LineWrapMode.WidgetWidth` 与 `QTextOption.WrapMode.WrapAnywhere` 按宽度折行，关闭时恢复 `NoWrap`，分栏与终端视图共用同一控件，状态随 `SessionPreferences.wrap_enabled` 持久化。
- 接收区只读：分栏与终端视图都不允许修改接收内容，有选中内容时右键直接复制并发出 `TerminalOutput.copied(int)` 信号（`SessionTab._show_copy_hint()` 在底部状态条短暂提示复制的字符数，提示期间 `_refresh_status()` 保留提示文本，超时由 `StatusStrip` 的复制提示计时器恢复实时状态），没有选中时才由 `contextMenuEvent()` 调用 `_build_context_menu()` 弹出只含“全选”的菜单；不提供剪切/删除/粘贴/撤销/重做；复制和拖出的 MIME 数据由 `createMimeDataFromSelection()` 只生成清理后的纯文本：把选区的 U+2029 转为换行并移除 NUL，避免 Windows `CF_UNICODETEXT` 在首个 NUL 处截断，`_copy_selection()` 的提示字符数按清理后的文本计算；终端行缓冲模式下 `TerminalInlineInput.handle_command()` 先处理 `Copy`（Ctrl+C 静默复制），避免 `constrain_cursor()` 清空草稿外选区导致复制失效，并把 `Paste` 先约束到输入草稿，防止粘贴写进日志正文；逐键模式改用终端习惯：`Ctrl+C` 发送中断 `03`，`Ctrl+Shift+C/V 或 Ctrl+Insert/Shift+Insert` 复制粘贴，`Ctrl+V` 发送 `16`。

界面组件只通过 controller 的公共方法执行动作；跨线程 UI 更新必须经过 queued signal 或 Qt 定时器，禁止直接从 Worker 修改控件。

## 9. 错误模型

所有领域错误继承 `DomainError`，携带稳定 `ErrorCode`、用户消息、可恢复标志和建议。`SessionSnapshot.last_error` 使用不可变 `UserFacingError`。主要分类包括：

- 输入与 HEX/文本编码错误。
- 非法状态转换、缓冲容量和发送队列满。
- 端口不存在、占用、权限不足和传输 I/O 错误。
- 日志与配置文件 I/O 错误。
- 未预期内部错误。

底层 `pyserial` 异常在 `SerialTransport` 边界映射为领域错误；UI 不显示未处理的 traceback。会话错误弹窗展示 `UserFacingError.message`，存在 `suggestion` 时追加中文处理建议（例如权限不足时提示检查设备权限或 `dialout` 用户组）。Worker 顶层的未预期异常会写入诊断日志，并通过 `on_io_error()` 上报 `InternalError`，随后关闭传输并发布停止事件；若错误上报本身再次失败，只记录诊断日志，不让线程异常外泄。

## 10. 质量门禁与文档同步

标准本地命令：

```powershell
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m pytest
```

启用本地 Hook（`pre-commit` 文档同步与 `commit-msg` 提交信息校验）：

```powershell
git config core.hooksPath .githooks
```

手动检查模式：

```powershell
.\.venv\Scripts\python.exe scripts\check_docs_sync.py --staged
.\.venv\Scripts\python.exe scripts\check_docs_sync.py --base origin/main
.\.venv\Scripts\python.exe scripts\check_docs_sync.py --working-tree
.\.venv\Scripts\python.exe scripts\check_commit_message.py
.\.venv\Scripts\python.exe scripts\check_commit_message.py --base origin/main
.\.venv\Scripts\python.exe scripts\check_commit_message.py .git/COMMIT_EDITMSG
```

规则位于 `docs/doc-sync-rules.json`。每次变更都必须在同一提交中更新或新增至少一个文档，纯测试变更可豁免但须在提交说明中注明理由，`AGENT.md` 变更必须同步 `implementation-plan.md`。具体映射：UI 变更必须至少同步用户手册或开发指南；domain/application 变更必须同步开发指南或 ADR；基础设施变更必须同步开发指南或用户手册；bootstrap 变更必须同步开发指南或用户手册；构建和项目元数据变更必须同步对应技术文档。未配置运行时路径会直接失败。

UI 测试按主题拆分文件：`test_main_window_sessions.py`、`test_main_window_tabs.py` 与 `test_main_window_appearance.py` 分别覆盖会话生命周期、标签与头部交互（含标签行顶部按钮与标签切换同步）、字号与主题外观，`test_terminal_view.py` 覆盖终端视图切换与恢复，`test_terminal_input.py` 覆盖行缓冲内联输入，`test_terminal_raw_input.py` 覆盖逐键发送、复制粘贴、快捷键接管和模式切换，`test_terminal_keymap.py` 覆盖逐键键位映射，`test_terminal_rendering.py` 覆盖网格渲染与行时间戳，`test_terminal_selection.py` 覆盖选区存续，`test_terminal_highlight.py` 覆盖高亮的模式识别与渲染叠加，`test_receive_panel_render.py` 与 `test_receive_panel_interaction.py` 分别覆盖接收面板的记录渲染与右键交互，`test_quick_send.py` 覆盖快捷命令新增/编辑/删除、拖动重排、文本与 HEX 发送、校验、连接状态和跨标签同步，`test_receive_settings.py` 覆盖接收设置卡片内容、按视图显隐与暂停/清屏，`test_connection_panel.py` 覆盖连接面板，`test_window_chrome.py` 覆盖自定义标题行的窗口按钮行为、图标交换、拖动区域判定、平台判定、Linux 边缘缩放纯函数与窗口菜单发送/兜底选择，`test_ui_icons.py` 覆盖图标资源加载、状态切换与“图标+文字”样式守卫；跨文件复用的窗口装配助手与文档片段检查工具集中在 `tests/fixtures/ui_helpers.py`，新增 UI 用例应放进对应主题文件，主题文件接近或超过行数上限时按子主题继续拆分。

`scripts/build.ps1` 与 CI 以 `QT_QPA_PLATFORM=offscreen` 运行 pytest：该平台只有泛型字体、文字度量与真实系统字体不同，界面宽度类断言必须按 `sizeHint()` 或实际可用宽度相对判断，不得依赖固定像素预算或默认 1180px 窗口宽度。

真实串口硬件验收：`tests/integration/test_real_serial_hardware.py` 以 `pytest.mark.hardware` 标记，默认跳过；两个交叉接线（TX↔RX、共地）的 USB 转串口模块就绪后，设置 `QSERIALTOOL_HW_PORTS=应用端口,对端端口` 并以 `-m hardware` 运行，覆盖文本/HEX 字节一致、GB18030 中文、波特率矩阵、高频接收与暂停、周期发送停止、端口占用错误，以及 921600 全双工压力（时长由 `QSERIALTOOL_HW_STRESS_SECONDS` 控制）和 1 MiB 二进制突发完整性。`scripts/serial_peer.py` 提供对端回显、注入与期望字节校验（`--mode verify`），`scripts/monitor_serialtool.py` 定时采样 QSerialTool 进程的私有内存、工作集、句柄数与日志增长（`--pid` 直接指定进程，同名多进程时自动取私有内存最大的一个；`--log-file` 支持单个文件或目录累计），供长时间稳定性验收使用；运行中拔插按需人工执行，两小时稳定性结果记录在 `docs/release-checklist.md` 的“硬件验收记录”。

`scripts/check_commit_message.py` 校验提交信息是否使用 Conventional Commits 类型前缀并包含简体中文标题与正文，合并与回滚自动提交会被跳过。该检查是启发式门禁，只验证中文字符存在，语义质量仍由人工审查保证。

GitHub Actions 在 push 和 pull request 上以 Python 3.10–3.13 矩阵执行同一文档同步与提交信息检查、Ruff 和离屏 pytest；测试前用 apt 安装 Qt 离屏运行所需的系统库（`libegl1`、`libgl1`、`libxkbcommon0`、`libdbus-1-3`、`libfontconfig1`、`libglib2.0-0`），并执行一次 PySide6 导入冒烟，避免 pytest-qt 在插件加载阶段因缺少原生库而内部错误退出；pytest 以 `--junitxml` 生成 JUnit 报告，失败时解析报告把失败用例与断言摘要写成 `::error::` 注解（CI 日志需登录才能查看，注解可公开读取），不用管道捕获输出；测试进程置于 `timeout --signal=ABRT 480` 与 `-X faulthandler` 下，若挂起超时会输出全部线程栈到 `pytest.out`，注解回退展示输出末尾便于定位。CI 用于防止 `--no-verify` 等本地绕过；本地 Hook 用于尽早反馈，但机器检查只能证明相关文档发生了变更，不能代替人工核对语义准确性。

## 11. 扩展清单

新增或修改功能时依次执行：

1. 阅读 `implementation-plan.md`、相关 ADR、源码、测试和用户手册。
2. 明确接口、状态转换、线程边界、错误和资源上限。
3. 先增加失败测试，再实现最小改动。
4. 同步更新 `developer-guide.md`；存在用户可见变化时更新 `user-guide.md`。
5. 涉及公共接口、数据格式、线程模型或发布方式时新增或更新 ADR。
6. 运行 Ruff、相关单测、集成测试和文档同步检查。
7. 打包或真实硬件相关变化按发布清单完成对应验收。
