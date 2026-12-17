"""Build the PyInstaller standalone backend sidecar and copy it into Tauri's binaries directory.

Usage:
    python desktop/sidecar/build_sidecar.py
    python desktop/sidecar/build_sidecar.py --target x86_64-pc-windows-msvc
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

SIDECAR_DIR = Path(__file__).resolve().parent
REPO_ROOT = SIDECAR_DIR.parents[1]
BINARIES_DIR = REPO_ROOT / "desktop" / "src-tauri" / "binaries"


def detect_target_triple() -> str:
    out = subprocess.check_output(["rustc", "-vV"], text=True)
    for line in out.splitlines():
        if line.startswith("host:"):
            return line.split(":", 1)[1].strip()
    raise RuntimeError("Could not detect Rust target triple from `rustc -vV`.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the Compta.ma PyInstaller sidecar for Tauri.")
    parser.add_argument("--target", default="", help="Rust target triple (auto-detected via rustc -vV if omitted)")
    parser.add_argument("--work-dir", default=str(SIDECAR_DIR / "build"), help="PyInstaller workpath")
    parser.add_argument("--dist-dir", default=str(SIDECAR_DIR / "dist"), help="PyInstaller distpath")
    args = parser.parse_args()

    triple = args.target.strip() or detect_target_triple()
    ext = ".exe" if "windows" in triple else ""
    spec = SIDECAR_DIR / "compta_backend.spec"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--workpath",
        args.work_dir,
        "--distpath",
        args.dist_dir,
        str(spec),
    ]
    print(f"[build_sidecar] Target triple: {triple}")
    print(f"[build_sidecar] Running: {' '.join(cmd)}")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO_ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, check=True)

    built = Path(args.dist_dir) / f"compta-backend{ext}"
    if not built.is_file():
        raise FileNotFoundError(f"Expected PyInstaller binary not found: {built}")

    BINARIES_DIR.mkdir(parents=True, exist_ok=True)
    dest = BINARIES_DIR / f"compta-backend-{triple}{ext}"
    shutil.copy2(built, dest)
    size_mb = dest.stat().st_size / (1024 * 1024)
    print(f"[build_sidecar] Copied sidecar to {dest} ({size_mb:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
