# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec, кроссплатформенный (Windows + Linux).

import sys

is_win = sys.platform == 'win32'

hidden = ['pystray._win32'] if is_win else ['pystray._Xcb', 'pystray._appindicator']

a = Analysis(
    ['server.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe_kwargs = dict(
    name='DHCP_Server',
    debug=False,
    bootloader_ignore_signals=False,
    strip=not is_win,
    upx=is_win,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
if is_win:
    exe_kwargs['manifest'] = 'admin.manifest'

exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], **exe_kwargs)
