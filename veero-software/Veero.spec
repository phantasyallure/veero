# -*- mode: python ; coding: utf-8 -*-
# Build:  build.bat   (or: pyinstaller --noconfirm --clean Veero.spec)
from PyInstaller.utils.hooks import collect_all

datas = [('yolo11n.pt', '.'), ('assets/veero.ico', 'assets'), ('assets/veero-mark.png', 'assets'), ('models', 'models')]
binaries = []
hiddenimports = []
for pkg in ('ultralytics', 'customtkinter'):   # customtkinter ships theme/font files that must be bundled
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hiddenimports += h


a = Analysis(
    ['gui_app.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['pytest'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Veero',
    icon='assets/veero.ico',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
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
    name='Veero',
)
