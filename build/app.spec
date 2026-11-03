# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onefile 配置。

    .\.venv\Scripts\pyinstaller.exe build\app.spec --noconfirm --clean

产物：dist\\VentMonitor.exe（单文件、无控制台）。config.ini 不打进包，
首次运行/保存设置时生成在 exe 旁边（决策 D5）。
"""

import os

ROOT = os.path.dirname(os.path.abspath(SPECPATH))

a = Analysis(
    [os.path.join(ROOT, "run.py")],
    pathex=[ROOT],
    binaries=[],
    datas=[
        (os.path.join(ROOT, "app", "web"), "app/web"),
        (os.path.join(ROOT, "assets", "demo", "SIM_good_2h.csv"), "demo"),
    ],
    hiddenimports=[
        "serial",
        "serial.tools.list_ports",
        "serial.serialwin32",
        "serial.win32",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "pyqtgraph",
        "numpy",
        "matplotlib",
        "tkinter",
        "PIL",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.Qt3DCore",
        "PySide6.QtCharts",
        "PySide6.QtDataVisualization",
        "PySide6.QtMultimedia",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="VentMonitor",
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
    icon=os.path.join(ROOT, "assets", "vent.ico"),
    version=os.path.join(ROOT, "assets", "version_info.txt"),
)
