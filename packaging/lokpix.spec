# PyInstaller recipe. Run through packaging/build.ps1.
# Makes a single portable exe, and a folder build that the installer uses.
import os
import re

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
NAME = "LokPix IPA Generator"
with open(os.path.join(ROOT, "ipaconverter.py"), encoding="utf-8") as fh:
    VERSION = re.search(r'__version__ = "(.+?)"', fh.read()).group(1)
numbers = tuple(int(n) for n in VERSION.split(".")) + (0,)


def version_info(filename):
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("CompanyName", "LokPix"),
                StringStruct("FileDescription", NAME),
                StringStruct("FileVersion", VERSION),
                StringStruct("InternalName", NAME),
                StringStruct("OriginalFilename", filename),
                StringStruct("ProductName", NAME),
                StringStruct("ProductVersion", VERSION),
            ])]),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )


icon = os.path.join(ROOT, "assets", "lokpix.ico")
a = Analysis(
    [os.path.join(ROOT, "ipaconverter_gui.py")],
    pathex=[ROOT],
    datas=[(icon, "assets"), (os.path.join(ROOT, "assets", "logo.png"), "assets")],
    excludes=["PIL", "numpy", "unittest", "pydoc"],
)
pyz = PYZ(a.pure)
common = dict(console=False, icon=icon, upx=False)

portable = f"LokPix-IPA-Generator-{VERSION}-portable"
EXE(pyz, a.scripts, a.binaries, a.datas, name=portable,
    version=version_info(portable + ".exe"), **common)

app = EXE(pyz, a.scripts, exclude_binaries=True, name=NAME,
          version=version_info(NAME + ".exe"), **common)
COLLECT(app, a.binaries, a.datas, name=NAME, upx=False)
