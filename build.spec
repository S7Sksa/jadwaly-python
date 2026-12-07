# بناء exe:  pyinstaller build.spec
import os
from PyInstaller.utils.hooks import collect_all, collect_submodules

project_dir = os.path.abspath(os.getcwd())
tz_datas, tz_binaries, tz_hiddenimports = collect_all("tzdata")

a = Analysis(
    [os.path.join(project_dir, "app.py")],
    pathex=[project_dir],
    binaries=tz_binaries,
    datas=[(os.path.join(project_dir, "templates"), "templates"),
           (os.path.join(project_dir, "static"), "static")] + tz_datas,
    hiddenimports=collect_submodules("webview") + collect_submodules("google.genai") + collect_submodules("pymupdf") + tz_hiddenimports,
    hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=[], noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="Jadwaly", icon=os.path.join(project_dir, "static", "icon.ico"),
    debug=False, bootloader_ignore_signals=False,
    strip=False, upx=True, console=False,
)


