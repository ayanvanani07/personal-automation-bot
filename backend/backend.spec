# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build specification for Personal Automation Bot backend."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

BACKEND_DIR = Path(SPECPATH).resolve()

hiddenimports = [
    "logging.config",
    "sqlite3",
    "ctypes",
    "ctypes.wintypes",
    "passlib",
]
hiddenimports += collect_submodules("app")
hiddenimports += collect_submodules("uvicorn")
hiddenimports += collect_submodules("fastapi")
hiddenimports += collect_submodules("starlette")
hiddenimports += collect_submodules("pydantic")
hiddenimports += collect_submodules("pydantic_settings")
hiddenimports += collect_submodules("sqlalchemy")
hiddenimports += collect_submodules("alembic")
hiddenimports += collect_submodules("apscheduler")
hiddenimports += collect_submodules("httpx2")
hiddenimports += collect_submodules("psutil")
hiddenimports += collect_submodules("playwright")

datas = [
    (str(BACKEND_DIR / "alembic.ini"), "."),
    (str(BACKEND_DIR / "app" / "database" / "migrations"), "app/database/migrations"),
]
binaries = []

for pkg_name in (
    "uvicorn",
    "fastapi",
    "pydantic",
    "alembic",
    "tzdata",
    "certifi",
    "httpx2",
    "playwright",
):
    try:
        pkg_datas, pkg_bins, pkg_hidden = collect_all(pkg_name)
        datas += pkg_datas
        binaries += pkg_bins
        hiddenimports += pkg_hidden
    except Exception:
        pass

# Strip compiled cache/test artifacts and guard against ever bundling secrets.
datas = [
    entry
    for entry in datas
    if "__pycache__" not in entry[0]
    and not entry[0].endswith((".pyc", ".pyo", ".env", ".db", ".vault"))
]

# Deduplicate while preserving deterministic ordering.
hiddenimports = list(dict.fromkeys(hiddenimports))

a = Analysis(
    [str(BACKEND_DIR / "run_server.py")],
    pathex=[str(BACKEND_DIR)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "pytest",
        "_pytest",
        "ruff",
        "tkinter",
        "matplotlib",
        "IPython",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="pab-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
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
    name="pab-backend",
)
