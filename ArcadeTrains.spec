# -*- mode: python ; coding: utf-8 -*-
# Builds dist/ArcadeTrains (the exe and its _internal folder): run build.cmd, or
#   .venv\Scripts\python -m PyInstaller --noconfirm ArcadeTrains.spec


a = Analysis(
    ['trains_launcher.py'],
    pathex=[],
    binaries=[],
    datas=[('icon/ArcadeTrains-icon.png', 'icon')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='ArcadeTrains',
    icon='icon/ArcadeTrains.ico',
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
    name='ArcadeTrains',
)
