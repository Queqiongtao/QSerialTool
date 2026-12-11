# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller portable directory build definition."""

import sys

sys.path.insert(0, SPECPATH)

import qserialtool_common as common

icon = (
    str(common.SOURCE_ROOT / "qserialtool" / "ui" / "assets" / "qserialtool.ico")
    if sys.platform == "win32"
    else None
)

a = Analysis(
    [str(common.SOURCE_ROOT / "qserialtool" / "__main__.py")],
    pathex=[str(common.SOURCE_ROOT)],
    binaries=[],
    datas=common.DATAS,
    hiddenimports=["serial.tools.list_ports"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=common.EXCLUDES,
    noarchive=False,
    optimize=1,
)
common.filter_analysis(a)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="QSerialTool",
    icon=icon,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="QSerialTool-portable",
)
