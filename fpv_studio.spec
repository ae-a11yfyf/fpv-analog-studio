# -*- mode: python ; coding: utf-8 -*-
# PyInstaller — mode « dossier » (onedir) : démarrage rapide et FFmpeg rangé dans tools/ à côté de l'exe.

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[("assets", "assets")],
    hiddenimports=[
        "pyttsx3.drivers",
        "pyttsx3.drivers.sapi5",
        "win32com.client",
        "pythoncom",
        "pytesseract",
    ],
    excludes=[
        "tkinter",
        "imageio_ffmpeg",  # FFmpeg complet fourni dans tools/ffmpeg
        "PyQt6.QtWebEngineCore",
        "PyQt6.QtWebEngineWidgets",
        "PyQt6.QtQml",
        "PyQt6.QtQuick",
        "PyQt6.Qt3DCore",
        "PyQt6.QtMultimedia",
        "PyQt6.QtBluetooth",
        "matplotlib",
        "pandas",
        "pytest",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="FPVAnalogStudio",
    console=False,
    upx=False,
    version=None,
)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name="FPVAnalogStudio")
