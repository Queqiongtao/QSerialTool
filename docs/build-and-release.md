# QSerialTool 构建与发布

## 适用环境

- Windows 10/11 x64。
- Ubuntu 22.04 x64 或兼容的 Linux x64 环境。
- Python 3.10.x–3.13.x。
- 已在对应平台创建 `.venv` 并安装构建依赖（Linux 步骤见下文「Linux 构建」，
  Windows 可先按 README 安装 `[dev,build]`）。

Windows 和 Linux 必须在对应操作系统上分别构建，不能交叉生成发布产物。

## Windows 构建

Windows 提供两种产物：

- 单文件 `dist/QSerialTool.exe`：适合分发，启动时解压到系统临时目录。
- 便携目录 `dist/QSerialTool-portable/`：适合本机日常使用，启动时不解压，速度接近源码运行。

两种产物共用 `packaging/qserialtool_common.py` 的 Analysis 配置和裁剪规则，功能内容一致。

### 单文件构建

双击 `scripts\build.bat`，或在终端运行：

```powershell
.\scripts\build.bat
```

`scripts\build.bat` 只是转调同目录的 `build.ps1`，两者等价；也可以直接调用 PowerShell 脚本：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build.ps1
```

脚本依次执行：

1. 文档同步检查。
2. Ruff 格式检查。
3. Ruff 静态检查。
4. pytest 全部测试。
5. PyInstaller 单文件构建（`packaging/qserialtool.spec`）。
6. 生成 SHA-256 校验文件。

产物：

```text
dist/QSerialTool.exe
dist/QSerialTool.exe.sha256
```

### 便携目录构建

双击 `scripts\build-portable.bat`，或在终端运行：

```powershell
.\scripts\build-portable.bat
```

等价于：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build-portable.ps1
```

脚本默认执行与单文件构建相同的文档同步、Ruff 和 pytest 门禁，然后使用
`packaging/qserialtool_onedir.spec` 生成目录版，并压缩为 ZIP。频繁重建时可以加
`-SkipChecks` 跳过检查：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build-portable.ps1 -SkipChecks
```

产物：

```text
dist/QSerialTool-portable/
dist/QSerialTool-portable/QSerialTool.exe
dist/QSerialTool-portable/QSerialTool.exe.sha256
dist/QSerialTool-portable.zip
dist/QSerialTool-portable.zip.sha256
```

便携目录版必须整体复制或解压；`QSerialTool.exe` 依赖同目录 `_internal` 中的
Python、Qt 和资源文件，单独复制 exe 无法启动。目录版启动不创建 `_MEI*`
临时解包目录，也不会在退出后残留临时文件。

重新构建前请先退出正在运行的本程序：运行中的进程会锁定 `dist/QSerialTool.exe`
或 `dist/QSerialTool-portable/QSerialTool.exe`，PyInstaller 覆盖旧产物时会报
`PermissionError: [WinError 5] 拒绝访问`。

### 共享裁剪规则

`packaging/qserialtool_common.py` 维护两个 spec 共用的 `datas`、`excludes` 和
二进制过滤。当前规则：

- 排除未使用的 Qt 模块：Network、Qml、Quick、QuickWidgets、Pdf、VirtualKeyboard、
  WebEngine、WebChannel、WebSockets、Bluetooth、Nfc、Positioning、Location、
  SerialPort（应用使用 pyserial）、Multimedia、Charts、DataVisualization、3D、
  OpenGL、Sql、Xml、Test、DBus、Help、UiTools、PrintSupport。
- 排除未使用的工具和标准库：`tkinter`、`unittest`、`pip`、`setuptools`、`wheel`、
  `pytest`、`ruff`、`coverage` 等。
- 删除 `opengl32sw.dll`、QML/Quick/Pdf/Network/VirtualKeyboard DLL 和
  `libssl`/`libcrypto`。
- 平台插件只保留 `qwindows.dll`；图片格式只保留 `qico.dll`；保留 SVG 图标插件、
  Windows 样式插件、Qt6Core/Gui/Widgets/Svg、MSVC 运行库和 shiboken。
- Qt 翻译只保留 `qt_zh_CN.qm` 与 `qtbase_zh_CN.qm`，并删除 QML 资源。
- 单文件开启 Python `optimize=1`，源码不依赖 assert 或 docstring 的运行语义。

未来新增 Qt 模块、图片格式、输入法插件或语言时，需要同步修改公共规则和
`tests/unit/test_packaging.py`，否则可能在打包产物中缺失功能。

## Linux 构建

以下步骤在 Ubuntu 22.04 x64（或兼容的 Linux x64）执行；发布构建使用
`requirements.lock` 固定依赖版本，保证与验收环境一致。

### 1. 安装系统依赖

构建机和目标机都需要 Qt 图形运行库。Ubuntu 22.04 默认没有 Qt 6.5 及以上
`xcb` 平台插件所需的 `libxcb-cursor0`，缺少时单文件启动会报
“Could not load the Qt platform plugin xcb”：

```bash
sudo apt-get install -y libxcb-cursor0
```

其余基础图形库及发行版差异见下文「运行依赖」。

### 2. 创建虚拟环境并安装锁定依赖

```bash
cd QSerialTool
python3.10 -m venv .venv
./.venv/bin/python -m pip install --upgrade pip setuptools wheel
./.venv/bin/python -m pip install -r requirements.lock
./.venv/bin/python -m pip install --no-deps -e .
```

`requirements.lock` 由 `pip-compile --all-extras` 生成，覆盖运行时与 `[dev,build]`
依赖的精确版本；最后一步用 `--no-deps` 安装当前源码，避免替换已锁定版本。
也可以只运行 `./.venv/bin/python -m pip install -e ".[dev,build]"`，但它会按
`pyproject.toml` 的版本范围解析最新版本（例如 PySide6 6.12 会额外拉取
WebEngine/PDF 组件），发布构建不推荐。

### 3. 构建

```bash
chmod +x scripts/build.sh
./scripts/build.sh
```

脚本依次执行：

1. 文档同步检查（当前工作区）。
2. Ruff 格式检查。
3. Ruff 静态检查。
4. `QT_QPA_PLATFORM=offscreen pytest` 全部测试。
5. PyInstaller 单文件构建（`packaging/qserialtool.spec`）。
6. 生成 SHA-256 校验文件。

产物：

```text
dist/QSerialTool
dist/QSerialTool.sha256
```

校验：

```bash
cd dist
sha256sum -c QSerialTool.sha256
```

重新构建前请先退出正在运行的单文件进程，否则 PyInstaller 覆盖 `dist/QSerialTool`
时会因文件被占用失败。Linux 单文件只能在 Linux 构建，不能由 Windows 交叉生成。

## 文档同步与 CI

首次贡献前启用本地提交 Hook：

```powershell
git config core.hooksPath .githooks
```

提交时 Hook 检查暂存变更与受影响文档是否属于同一提交。构建脚本会检查当前工作区；GitHub Actions 会在 push 和 pull request 上重新检查提交范围，并运行 Ruff 与 pytest。CI 不构建或发布单文件产物，Windows/Linux 构建仍必须在对应系统执行。

## 运行依赖

Windows 单文件和便携目录版目标机器都无需安装 Python。单文件依赖可写的系统
临时目录和足够磁盘空间；便携目录版依赖完整文件夹和可执行权限。Linux 单文件
仍依赖常见图形和系统运行库；若启动时报 Qt 平台插件错误，请根据发行版安装
XCB 相关系统库。

Ubuntu 22.04 默认没有 Qt 6.5 及以上 `xcb` 平台插件所需的 `libxcb-cursor0`，
未安装时会报“Could not load the Qt platform plugin xcb”。执行以下命令补齐：

```bash
sudo apt-get install -y libxcb-cursor0
```

其他发行版还需确保 `libxcb-xinerama0`、`libxkbcommon-x11-0`、`libegl1`、`libgl1`、
`libdbus-1-3`、`libfontconfig1`、`libglib2.0-0` 等基础图形库存在（CI 工作流
`.github/workflows/quality.yml` 列出了参考列表）。

## 发布形态与启动性能

两种 Windows 产物的取舍：

| 项目 | 单文件 | 便携目录 |
|---|---|---|
| 分发形式 | 一个 exe | 文件夹或 ZIP |
| 启动解压 | 每次解压到 `%TEMP%\_MEI*` | 不解压 |
| 解压/占用体积 | 解压约 50.6 MB | 文件夹约 52.8 MB |
| 本机启动到窗口 | 约 4.4–5.7 秒 | 约 1.0–1.3 秒 |
| 适合场景 | 发给其他用户 | 本机日常使用 |

以上为本机 Windows 11、Defender 实时保护开启、相同配置多轮连续启动的实测范围。
裁剪前单文件约 45.0 MB，每次解压约 109 MB，启动约 5.3–7.1 秒；裁剪后单文件约
23.2 MB（ZIP 便携包约 22.1 MB），解压约 50.6 MB。裁剪减少了磁盘占用和解压
数据量，但单文件仍受解压与安全扫描影响，启动时间没有数量级改善；新构建的 exe
首次运行可能因 Defender 扫描明显更慢，后续启动会恢复到正常水平。

便携目录版从 ZIP 新解压后的第一次启动同样会被 Defender 扫描，实测约 6–9 秒；
第二次起恢复到约 1.0–1.3 秒。

单文件的已知约束：

- 每次启动都会解压，启动速度始终慢于便携目录版。
- 临时目录不可执行、磁盘空间不足或安全软件拦截时可能无法启动。
- 强制结束进程可能留下 `_MEI*` 残留目录，需要手动清理。

两种产物都不包含自动更新、代码签名和遥测功能。发布时必须同时提供对应的
SHA-256 校验值。

## 图标与样式资源

应用图标与控件样式资源位于 `src/qserialtool/ui/assets/`：

- `qserialtool.png` / `qserialtool.ico`：窗口图标；Windows 单文件构建会同时把 ICO 写入可执行文件图标，Linux 的 `.desktop` 入口安装也复用该 PNG（见下文「Linux 桌面图标」）。
- `chevron-*.svg`、`check*.svg`：下拉箭头与勾选标记（含禁用态），由全局 QSS 引用。

这些文件通过 `packaging/qserialtool_common.py` 的 `DATAS` 打进单文件和便携目录产物（路径为 `qserialtool/ui/assets`），并在 `pyproject.toml` 的 `package-data` 中声明，保证源码安装同样可用。修改图标图形后运行 `.\.venv\Scripts\python.exe scripts\generate_icon.py` 重新生成 PNG/ICO，并与脚本一起提交。

## Linux 桌面图标

ELF 可执行文件没有内嵌应用图标的标准，PyInstaller 在 Linux 也会忽略 `icon`
参数，因此裸 `dist/QSerialTool` 在文件管理器中显示通用可执行文件图标，这与
使用的图标资源无关。GNOME/KDE 等桌面环境通过 `.desktop` 入口显示应用菜单、
坞站和启动器图标。

为当前用户安装桌面入口与图标：

```bash
./scripts/install-desktop.sh            # 默认使用 dist/QSerialTool
./scripts/install-desktop.sh /path/to/QSerialTool
./scripts/install-desktop.sh --uninstall
```

脚本把 `qserialtool.png` 安装到
`${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/256x256/apps/qserialtool.png`，
把 `packaging/qserialtool.desktop.in` 替换 `Exec` 后写入
`${XDG_DATA_HOME:-$HOME/.local/share}/applications/qserialtool.desktop`，并在
可用时刷新桌面数据库。运行中的窗口由 `configure_desktop_entry()` 声明
`qserialtool` 桌面文件名，配合入口里的 `StartupWMClass=QSerialTool` 让坞站
关联到该图标；重新登录或刷新桌面缓存后生效。卸载后裸文件仍显示通用图标。

## 当前 Windows 构建记录

2026-12-11 完成单文件裁剪与便携目录双构建，全量 pytest 为 605 passed、17 skipped，
覆盖率 87.78%。

单文件：

- 文件：`dist/QSerialTool.exe`
- 大小：23188345 字节（约 22.1 MiB）
- SHA-256：`4c08f463935238a2f64e01ef1b4bfd2b0f1b0b67cff051d9b155ebdcbfc1e1c4`
- 启动解压约 50.6 MB；相同配置多次启动到窗口约 4.4–5.7 秒。
- 已验证窗口、深色主题、帮助窗口、10 条快捷命令面板、`COM5` 端口枚举和配置
  恢复，诊断日志无 ERROR/WARNING。

便携目录：

- 文件夹：`dist/QSerialTool-portable/`，合计 55406398 字节（约 52.8 MiB）
- ZIP：`dist/QSerialTool-portable.zip`，23139880 字节（约 22.1 MiB）
- 可执行文件 SHA-256：
  `967b7b785926b428c0d598e965aeba5f418fb94ff58a064bcccb3b074123d765`
- ZIP SHA-256：
  `b67b12992f26b9ae80e7264b3e91853dc3e32e1aefcf90c5f9f2dea7b82e30c3`
- 相同配置多次启动到窗口约 1.0–1.3 秒；从 ZIP 新解压后的首次启动约 6–9 秒
  （Defender 扫描新文件），启动前后 `_MEI*` 数量不变。
- 已验证窗口、深色主题、帮助窗口、快捷发送面板、`COM5` 端口枚举和配置恢复，
  诊断日志无 ERROR/WARNING。

历史 Windows 单文件记录（2026-10-17）：文件大小 44971847 字节，SHA-256
`1e7e8a09d7148c9fb220a9760fc81639dbd6aca876da7fbc3684a0133247ee9b`；已在
未安装 Python 的干净 Windows 环境完成单文件冷启动验收。

## 当前 Linux 构建记录

2026-10-18 在 Ubuntu 22.04.5 LTS（内核 6.8.0-138，glibc 2.35，Python 3.10.12，
PySide6 6.11.2 按 `requirements.lock`）执行 `./scripts/build.sh`，文档同步、Ruff、
pytest（507 passed, 16 skipped）、PyInstaller 单文件与 SHA-256 全部通过：

- 文件：`dist/QSerialTool`
- 大小：66493936 字节
- SHA-256：`dc97ae490b3f7be09e04270bbea44d289620b7d913c553e80b2058a8619eec94`
- 已用 `env -i` 空环境（无 `PATH`）与 `QT_QPA_PLATFORM=xcb` 完成冷启动、`xcb`
  插件加载、配置/诊断日志创建、明暗主题截图核对，并确认无边框单行标题行
  （窗口未被 WM 加框、无 `_NET_FRAME_EXTENTS`，窗口按钮位于标签行右端）；
- `scripts/install-desktop.sh` 安装的 `.desktop` 入口通过 `desktop-file-validate`，
  `gtk-launch qserialtool` 可正常启动且窗口 `WM_CLASS=QSerialTool` 与
  `StartupWMClass` 匹配；同机同时承担构建与验收，未在未安装 Python 的独立
  干净系统复验。
