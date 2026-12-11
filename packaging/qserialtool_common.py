"""单文件与便携目录构建共用的 PyInstaller 配置和裁剪规则。"""

from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SOURCE_ROOT = PROJECT_ROOT / "src"

DATAS = [
    (str(PROJECT_ROOT / "LICENSE"), "."),
    (str(PROJECT_ROOT / "THIRD_PARTY_NOTICES.md"), "."),
    (
        str(SOURCE_ROOT / "qserialtool" / "ui" / "assets"),
        "qserialtool/ui/assets",
    ),
]

EXCLUDES = [
    "pytest",
    "pytest_qt",
    "ruff",
    "pip",
    "setuptools",
    "wheel",
    "pip_tools",
    "pygments",
    "coverage",
    "build",
    "tkinter",
    "unittest",
    "PySide6.QtNetwork",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtVirtualKeyboard",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtSerialPort",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DExtras",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtSql",
    "PySide6.QtXml",
    "PySide6.QtTest",
    "PySide6.QtDBus",
    "PySide6.QtHelp",
    "PySide6.QtUiTools",
    "PySide6.QtPrintSupport",
]

_EXCLUDED_BINARIES = frozenset(
    {
        "opengl32sw.dll",
        "qt6quick.dll",
        "qt6quickwidgets.dll",
        "qt6qml.dll",
        "qt6qmlmodels.dll",
        "qt6pdf.dll",
        "qt6pdfwidgets.dll",
        "qt6virtualkeyboard.dll",
        "qt6network.dll",
        "qtnetwork.pyd",
        "libcrypto-3.dll",
        "libssl-3.dll",
        "qt6opengl.dll",
        "qt6websockets.dll",
        "qt6webchannel.dll",
        "qt6bluetooth.dll",
        "qt6nfc.dll",
        "qt6positioning.dll",
        "qt6location.dll",
        "qt6serialport.dll",
        "qt6multimedia.dll",
        "qt6multimediawidgets.dll",
        "qt6charts.dll",
        "qt6datavisualization.dll",
        "qt63dcore.dll",
        "qt63drender.dll",
        "qt63dinput.dll",
        "qt63dlogic.dll",
        "qt63danimation.dll",
        "qt63dextras.dll",
        "qt6sql.dll",
        "qt6xml.dll",
        "qt6help.dll",
        "qt6uitools.dll",
        "qt6test.dll",
        "qt6printsupport.dll",
        "qt6virtualkeyboardplugin.dll",
    }
)

_KEEP_TRANSLATIONS = frozenset({"qt_zh_cn.qm", "qtbase_zh_cn.qm"})


def filter_binaries(binaries: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    """删除未使用的 Qt DLL 和平台/图片插件。"""
    return [entry for entry in binaries if not _drop_binary(entry[0])]


def filter_datas(datas: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    """删除未使用的 Qt 翻译和 QML 资源。"""
    return [entry for entry in datas if not _drop_data(entry[0])]


def filter_analysis(analysis: Any) -> None:
    """就地过滤 Analysis 结果，单文件和目录构建共用。"""
    analysis.binaries = filter_binaries(analysis.binaries)
    analysis.datas = filter_datas(analysis.datas)


def _drop_binary(destination: str) -> bool:
    path = destination.replace("\\", "/").lower()
    name = path.rsplit("/", 1)[-1]
    if name in _EXCLUDED_BINARIES:
        return True
    if path.startswith("pyside6/plugins/platforms/"):
        return name != "qwindows.dll"
    if path.startswith("pyside6/plugins/platforminputcontexts/"):
        return True
    if path.startswith("pyside6/plugins/generic/"):
        return True
    if path.startswith("pyside6/plugins/imageformats/"):
        return name != "qico.dll"
    return False


def _drop_data(destination: str) -> bool:
    path = destination.replace("\\", "/").lower()
    name = path.rsplit("/", 1)[-1]
    if path.startswith("pyside6/translations/"):
        return name not in _KEEP_TRANSLATIONS
    return path.startswith("pyside6/qml/")
