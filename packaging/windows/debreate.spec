# -*- mode: python ; coding: utf-8 -*-

import os
import runpy
import sys


ROOT = os.path.dirname(os.path.dirname(SPECPATH))
STAGE_DIR = os.path.join(ROOT, "build", "windows", "stage")
HELPERS = runpy.run_path(
    os.path.join(ROOT, "packaging", "windows", "build_installer.py"),
    run_name="debreate_windows_packaging")

sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lib"))

datas = [
    (os.path.join(STAGE_DIR, name), name)
    for name in os.listdir(STAGE_DIR)
    ]

a = Analysis(
    [os.path.join(ROOT, "init.py")],
    pathex=[ROOT, os.path.join(ROOT, "lib")],
    binaries=[],
    datas=datas,
    hiddenimports=HELPERS["projectModules"](),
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
    name="Debreate",
    icon=os.path.join(ROOT, "build", "windows", "Debreate.ico"),
    console=False,
    disable_windowed_traceback=False,
    contents_directory=".",
    upx=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Debreate",
)
