# ADR-0011：单文件与便携目录双构建

- 状态：Accepted
- 日期：2026-12-11
- 决策范围：PyInstaller spec、Windows 构建脚本、构建文档、发布清单

## 背景

Windows 发布版使用 PyInstaller 单文件模式，便于把单个 `QSerialTool.exe` 直接交给用户。单文件启动时要把 Python、Qt 和资源解压到系统临时目录，本机实测解压约 109 MB，冷启动到窗口出现约 5.3–7.1 秒；Defender 实时保护还会扫描新解压的文件，进一步放大延迟。

应用自身的启动开销远小于解压：源码方式导入 PySide6 和应用模块约 0.5 秒，`MainWindow` 构造约 0.33 秒，窗口显示约 0.05 秒。因此需要在不影响单文件分发的前提下，为日常本机使用提供不解压的目录版，并裁剪单文件里未使用的 Qt 组件。

## 候选方案

1. 只优化单文件：排除未使用的 Qt 模块、插件和翻译，减小解压体积。改动小，但每次启动仍需解压和扫描。
2. 只提供目录版：启动最快，但分发变成文件夹或 ZIP，失去“单个 exe”的便利。
3. 双构建：单文件继续用于分发，另提供便携目录版用于本机日常使用；两者共用 Analysis 和裁剪规则。

## 决策

采用方案 3。

- 新增 `packaging/qserialtool_common.py`，集中定义公共 `datas`、`excludes`、二进制过滤和翻译过滤规则；`qserialtool.spec` 与 `qserialtool_onedir.spec` 共用同一套规则，避免两个产物内容漂移。
- 单文件继续输出 `dist/QSerialTool.exe`；便携目录版输出 `dist/QSerialTool-portable/QSerialTool.exe`，并额外生成 `dist/QSerialTool-portable.zip` 和两者的 SHA-256。
- 新增 `scripts/build-portable.ps1` / `build-portable.bat`，默认执行与单文件构建相同的文档同步、Ruff 和 pytest 门禁；可用 `-SkipChecks` 跳过检查快速重建。
- 两个构建都排除未使用的 Qt 模块：Network、Qml、Quick、QuickWidgets、Pdf、VirtualKeyboard、WebEngine、WebChannel、WebSockets、Bluetooth、Nfc、Positioning、Location、SerialPort（应用使用 pyserial）、Multimedia、Charts、DataVisualization、3D、OpenGL、Sql、Xml、Test、DBus、Help、UiTools、PrintSupport。
- 排除未使用的标准库和工具：`tkinter`、`unittest`、`pip`、`setuptools`、`wheel`、`pytest`、`ruff`、`coverage` 等。
- 二进制过滤删除 `opengl32sw.dll`、QML/Quick/Pdf/Network/VirtualKeyboard DLL、`libssl`/`libcrypto` 等；平台插件只保留 `qwindows.dll`，图片格式只保留 `qico.dll`，保留 SVG 图标插件和 Windows 样式插件。
- 翻译只保留 `qt_zh_CN.qm` 与 `qtbase_zh_CN.qm`，并删除 QML 资源。
- 单文件开启 Python `optimize=1`，去掉 docstring 和 assert；源码中没有依赖 assert 的运行逻辑。
- 便携目录版必须整体分发，不能只复制其中的 `QSerialTool.exe`；`_internal` 目录包含 Python 和 Qt 运行库。
- Linux 发布构建暂时保持单文件流程不变；目录版 spec 可在 Linux 上手动复用，但本轮只验收 Windows 产物。

## 后果

优点：

- 单文件体积从 44,971,847 字节降到 23,188,345 字节，解压体积从约 109 MB 降到 50.6 MB。
- 本机相同配置连续启动，单文件多次测量约 4.4–5.7 秒（受 Defender 扫描和系统负载影响），便携目录版约 1.0–1.3 秒；从 ZIP 新解压后的首次启动约 6–9 秒，之后恢复正常。
- 单文件仍适合分发，目录版适合本机高频启动，两者共用裁剪规则，功能内容一致。
- 构建脚本继续把文档同步、Ruff 和测试放在打包之前，未绕过质量门禁。

约束与风险：

- 单文件即使裁剪后仍受解压和 Defender 扫描影响；新产物首次运行可能明显慢于后续启动。
- 裁剪依赖当前只使用 Qt Widgets、SVG 图标、PNG/ICO 和中文界面；未来新增 Qt 模块、图片格式或翻译时必须同步更新公共规则和测试。
- 便携目录版是文件夹或 ZIP，不是单文件；用户移动或删除 `_internal` 后无法启动。
- 目录版没有安装器、开始菜单入口和自动更新；仍需要手动解压和核对 SHA-256。
- 删除 `opengl32sw.dll` 后，Qt Widgets 的软件渲染路径仍正常，但极端显卡/远程桌面环境需要在真实机器上复验。

## 验证

- `tests/unit/test_packaging.py` 覆盖 Qt 模块排除、二进制过滤、翻译过滤和两个 spec 共用规则。
- 全量 pytest、Ruff 和文档同步检查通过。
- Windows 单文件优化版完成启动、窗口、配置恢复、帮助窗口、端口枚举和快捷发送面板验证。
- Windows 便携目录版完成启动、帮助窗口、主题切换、端口枚举和重启恢复验证，并确认启动不创建 `_MEI*` 目录。
- 记录优化前后的产物大小、解压体积和启动耗时；首次运行与后续运行的差异在构建文档中说明。
