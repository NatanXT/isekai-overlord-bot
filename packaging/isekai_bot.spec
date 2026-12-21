# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification for Isekai Overlord Bot (R0.1.0-H / R0.1.0-X)."""

from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent

a = Analysis(
    [str(ROOT / "src" / "isekai_bot" / "__main__.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=[
        (str(ROOT / "config" / "settings.example.json"), "config"),
    ],
    hiddenimports=[
        "customtkinter",
        "PIL._tkinter_finder",
        "win32gui",
        "win32process",
        "win32con",
        "mss",
        "cv2",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "ruff", "pytest_cov"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="IsekaiOverlordBot",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="IsekaiOverlordBot",
)
