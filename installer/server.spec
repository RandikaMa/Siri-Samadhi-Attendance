# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Siri Samadhi office/central server (Windows)."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parent
BACKEND = ROOT / "backend"

# server_app imports the FastAPI application lazily after configuring the
# environment, so list every backend module explicitly.
BACKEND_MODULES = [
    "main",
    "database",
    "models",
    "schemas",
    "security",
    "students",
    "student_service",
    "student_import",
    "provisioning",
    "backup_service",
    "sync_config",
    "sync_client",
    "sync_service",
    "sync_engine",
    "sync_central",
    "sync_api",
    "system_api",
]

hiddenimports = (
    BACKEND_MODULES
    + [
        "sqlalchemy.dialects.sqlite",
        "sqlalchemy.dialects.sqlite.pysqlite",
        "sqlalchemy.dialects.mysql",
        "pymysql",
        "multipart",
        "python_multipart",
        "openpyxl",
        "argon2",
        "dotenv",
        "jwt",
    ]
    + collect_submodules("uvicorn")
    + collect_submodules("pwdlib")
)

a = Analysis(
    [str(ROOT / "desktop" / "server_app.py")],
    pathex=[str(ROOT), str(BACKEND)],
    binaries=[],
    datas=[
        (str(ROOT / "frontend" / "dist"), "frontend_dist"),
        (str(ROOT / "desktop" / "assets" / "icon.ico"), "desktop/assets"),
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "numpy"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SiriSamadhiServer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "desktop" / "assets" / "icon.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="SiriSamadhiServer",
)
