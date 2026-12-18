# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller single-file spec for the Compta.ma standalone Django sidecar.

Run via `python desktop/sidecar/build_sidecar.py` (which invokes PyInstaller with this spec
and copies the built executable into `desktop/src-tauri/binaries/compta-backend-<triple>`).
"""
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

SPEC_DIR = Path(SPECPATH).resolve()
REPO_ROOT = SPEC_DIR.parents[1]

PROJECT_APPS = [
    "config",
    "core",
    "ledger",
    "assets",
    "tva",
    "statements",
    "payroll",
    "ineo",
    "licensing",
    "api",
]

hiddenimports = []
datas = []

# Bundle all project Python modules, migrations (as .py files so Django MigrationLoader finds them),
# and non-Python data assets (starter CGNC CSV, FEC columns JSON, placeholder templates).
for app in PROJECT_APPS:
    hiddenimports += collect_submodules(app)
    app_dir = REPO_ROOT / app
    mig_dir = app_dir / "migrations"
    if mig_dir.is_dir():
        datas.append((str(mig_dir), f"{app}/migrations"))
    data_dir = app_dir / "data"
    if data_dir.is_dir():
        datas.append((str(data_dir), f"{app}/data"))

# Django + runtime dependencies (SQLite, WhiteNoise, ReportLab, OpenPyXL, tzdata)
for pkg in ("django", "whitenoise", "openpyxl", "reportlab"):
    hiddenimports += collect_submodules(pkg)
    datas += collect_data_files(pkg)

try:
    datas += collect_data_files("tzdata")
except Exception:
    pass

hiddenimports += [
    "sqlite3",
    "_sqlite3",
    "email.mime.text",
    "email.mime.multipart",
    "zoneinfo",
]

a = Analysis(
    [str(SPEC_DIR / "run_backend.py")],
    pathex=[str(REPO_ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "matplotlib",
        "numpy",
        "pytest",
        "playwright",
        "pypdf",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="compta-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,  # sidecar communicates readiness on stdout and logs on stderr; Tauri hides the window
)
