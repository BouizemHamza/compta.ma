"""Smoke test for the Compta.ma standalone desktop backend sidecar.

Boots either the Python sidecar launcher (`desktop/sidecar/run_backend.py`) or a compiled
PyInstaller executable (`--binary path/to/compta-backend-*.exe`) against a fresh temporary
SQLite database, and asserts:
  1. It binds dynamically to 127.0.0.1 on an available local port (port=0).
  2. Automatic Django migrations run and create the expected schema in SQLite (`core_user`, `ledger_entry`).
  3. `GET /health/` returns HTTP 200 `{"status": "ok"}`.
  4. `GET /api/auth/session/` returns HTTP 200 with a CSRF token and `authenticated=False`.
  5. Closing stdin / terminating shuts the process down cleanly without hanging.

Usage:
    python e2e/run_desktop_sidecar_smoke.py
    python e2e/run_desktop_sidecar_smoke.py --binary desktop/src-tauri/binaries/compta-backend-x86_64-pc-windows-msvc.exe
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
READY_RE = re.compile(r"COMPTA_SIDECAR_READY\s+port=(\d+)\s+url=(http://[^\s]+)")


_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def http_json(url: str, timeout: float = 5.0) -> tuple[int, dict]:
    with _NO_PROXY_OPENER.open(url, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke test for Compta.ma standalone desktop sidecar")
    parser.add_argument("--binary", default="", help="Optional path to compiled PyInstaller sidecar executable")
    parser.add_argument("--timeout", type=float, default=60.0, help="Startup timeout in seconds")
    args = parser.parse_args()

    tmp_dir = Path(tempfile.mkdtemp(prefix="compta_sidecar_smoke_"))
    proc: subprocess.Popen | None = None
    try:
        if args.binary:
            bin_path = Path(args.binary).resolve()
            if not bin_path.is_file():
                raise FileNotFoundError(f"Sidecar binary not found: {bin_path}")
            cmd = [str(bin_path), "--host", "127.0.0.1", "--port", "0", "--data-dir", str(tmp_dir), "--watch-stdin"]
            mode_label = f"PyInstaller binary ({bin_path.name})"
        else:
            launcher = REPO_ROOT / "desktop" / "sidecar" / "run_backend.py"
            cmd = [sys.executable, str(launcher), "--host", "127.0.0.1", "--port", "0", "--data-dir", str(tmp_dir), "--watch-stdin"]
            mode_label = "Python launcher (run_backend.py)"

        print(f"[smoke] Starting {mode_label} with fresh data dir: {tmp_dir}")
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )

        base_url = ""
        port = 0
        deadline = time.monotonic() + args.timeout
        assert proc.stdout is not None
        while time.monotonic() < deadline:
            line = proc.stdout.readline()
            if line:
                m = READY_RE.search(line)
                if m:
                    port = int(m.group(1))
                    base_url = m.group(2)
                    break
            elif proc.poll() is not None:
                stderr_out = proc.stderr.read() if proc.stderr else ""
                raise RuntimeError(f"Sidecar exited prematurely (rc={proc.returncode}):\n{stderr_out}")
            else:
                time.sleep(0.1)

        if not base_url:
            stderr_out = proc.stderr.read() if proc.stderr else ""
            raise TimeoutError(f"Timed out waiting for COMPTA_SIDECAR_READY:\n{stderr_out}")

        print(f"[smoke] Ready on {base_url} (dynamic port {port})")
        assert port >= 1024, f"Expected ephemeral port >= 1024, got {port}"

        # 1. Verify /health/
        status, body = http_json(f"{base_url}/health/")
        assert status == 200 and body == {"status": "ok"}, f"Unexpected /health/: {status} {body}"
        print(f"[smoke] GET /health/ -> {status} {body}")

        # 2. Verify /api/auth/session/ (proves DB + session middleware + URL routing work)
        status, sess = http_json(f"{base_url}/api/auth/session/")
        assert status == 200 and sess.get("authenticated") is False and sess.get("csrf"), f"Unexpected session: {status} {sess}"
        print(f"[smoke] GET /api/auth/session/ -> {status} (authenticated={sess['authenticated']}, csrf present)")

        # 3. Verify fresh SQLite DB exists in data-dir and real Django migrations ran
        db_file = tmp_dir / "compta.sqlite3"
        assert db_file.is_file(), f"SQLite DB not created at {db_file}"
        with sqlite3.connect(db_file) as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for expected in ("django_migrations", "core_user", "core_company", "ledger_entry", "payroll_payslip", "ineo_document"):
            assert expected in tables, f"Expected migrated table `{expected}` missing from SQLite DB"
        print(f"[smoke] SQLite DB verified ({len(tables)} tables migrated in {db_file.name})")

        # 4. Verify secret.key was generated in data-dir
        key_file = tmp_dir / "secret.key"
        assert key_file.is_file() and len(key_file.read_text(encoding="utf-8").strip()) >= 32
        print("[smoke] Persistent secret.key generated in app-data dir")

        # 5. Clean shutdown via stdin close (--watch-stdin)
        assert proc.stdin is not None
        proc.stdin.close()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=10)
        print(f"[smoke] Clean shutdown OK (exit code {proc.returncode})")
        print(f"DESKTOP SIDECAR SMOKE TEST OK ({mode_label})")
        return 0
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
