# PyInstaller build spec:  pyinstaller partscout.spec --noconfirm --clean
# Produces dist/PartScout/ (PartScout.exe on Windows, PartScout on macOS).
# tools/assemble.py then adds the llama.cpp engine, config and docs.
import sys

from PyInstaller.utils.hooks import collect_submodules

hidden = collect_submodules("uvicorn") + collect_submodules("app")

a = Analysis(
    ["launcher.py"],
    pathex=["."],
    datas=[("static", "static"), ("config.json", ".")],
    hiddenimports=hidden,
    excludes=["tkinter", "matplotlib", "numpy", "PIL", "pytest", "playwright"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PartScout",
    console=True,
    upx=False,
    icon="assets/icon.ico" if sys.platform == "win32" else "assets/icon.icns",
)
coll = COLLECT(exe, a.binaries, a.datas, name="PartScout", upx=False)
