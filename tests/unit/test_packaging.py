"""测试 PyInstaller 公共裁剪规则与双构建 spec 契约。"""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMMON_PATH = ROOT / "packaging" / "qserialtool_common.py"


def _load_common() -> object:
    spec = importlib.util.spec_from_file_location("qserialtool_packaging_common", COMMON_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_packaging_excludes_unused_qt_modules() -> None:
    common = _load_common()
    for module_name in (
        "PySide6.QtNetwork",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtPdf",
        "PySide6.QtVirtualKeyboard",
        "PySide6.QtWebEngineWidgets",
    ):
        assert module_name in common.EXCLUDES


def test_packaging_binary_filter_keeps_runtime_files() -> None:
    common = _load_common()
    entries = [
        ("PySide6/opengl32sw.dll", "src", "BINARY"),
        ("PySide6/Qt6Quick.dll", "src", "BINARY"),
        ("PySide6/Qt6Svg.dll", "src", "BINARY"),
        ("PySide6/plugins/platforms/qwindows.dll", "src", "BINARY"),
        ("PySide6/plugins/platforms/qdirect2d.dll", "src", "BINARY"),
        ("PySide6/plugins/imageformats/qico.dll", "src", "BINARY"),
        ("PySide6/plugins/imageformats/qjpeg.dll", "src", "BINARY"),
    ]

    kept = [entry[0] for entry in common.filter_binaries(entries)]

    assert kept == [
        "PySide6/Qt6Svg.dll",
        "PySide6/plugins/platforms/qwindows.dll",
        "PySide6/plugins/imageformats/qico.dll",
    ]


def test_packaging_data_filter_keeps_chinese_translations_only() -> None:
    common = _load_common()
    entries = [
        ("PySide6/translations/qt_zh_CN.qm", "src", "DATA"),
        ("PySide6/translations/qtbase_zh_CN.qm", "src", "DATA"),
        ("PySide6/translations/qt_ar.qm", "src", "DATA"),
        ("PySide6/qml/QtQuick/Controls/qmldir", "src", "DATA"),
    ]

    kept = [entry[0] for entry in common.filter_datas(entries)]

    assert kept == [
        "PySide6/translations/qt_zh_CN.qm",
        "PySide6/translations/qtbase_zh_CN.qm",
    ]


def test_both_specs_use_shared_packaging_rules() -> None:
    for spec_name in ("qserialtool.spec", "qserialtool_onedir.spec"):
        text = (ROOT / "packaging" / spec_name).read_text(encoding="utf-8")
        assert "qserialtool_common" in text
        assert "EXCLUDES" in text
