"""End-to-end licensing verification script (modeled on e2e/run_desktop_sidecar_smoke.py).

Verifies the full lifecycle against a fresh temporary SQLite DB, fresh Ed25519 keypair,
and fresh temporary desktop config directory:
  1. Generates a real Ed25519 keypair via `manage.py generate_licensing_keypair`.
  2. Creates a test company and issues a signed 35-day license via `manage.py issue_license`,
     writing it to `<temp_config_dir>/license.json`.
  3. Verifies `verify_license_file` (same canonical Ed25519 logic as Rust `get_license_status`)
     reports `valid` with expected plan/modules/days_remaining.
  4. Corrupts 1 byte of the payload in `license.json` and confirms verification rejects it
     (`invalid_signature`).
  5. Issues an already-expired license and confirms `expired` is detected.
  6. Exercises `POST /api/licensing/renew/` (happy path + suspended rejection).

Usage:
    python e2e/run_licensing_e2e.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _run_manage(args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(REPO_ROOT / "manage.py"), *args],
        cwd=str(REPO_ROOT),
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="compta_licensing_e2e_"))
    try:
        db_path = (tmp / "e2e_licensing.sqlite3").resolve()
        priv_path = (tmp / "licensing_private.pem").resolve()
        cfg_dir = (tmp / "desktop_config").resolve()
        cfg_dir.mkdir(parents=True, exist_ok=True)
        lic_file = cfg_dir / "license.json"

        env = os.environ.copy()
        env["DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"
        env["LICENSING_PRIVATE_KEY_PATH"] = str(priv_path)
        env["ALLOWED_HOSTS"] = "127.0.0.1,localhost,testserver"
        env["DEBUG"] = "0"
        env["SECURE_COOKIES"] = "0"
        env["SECURE_SSL_REDIRECT"] = "0"

        print(f"[e2e-lic] Migrating fresh SQLite DB: {db_path}")
        _run_manage(["migrate", "--noinput"], env)

        # 1. Generate Ed25519 keypair via management command
        print("[e2e-lic] Running generate_licensing_keypair...")
        gen = _run_manage(["generate_licensing_keypair"], env)
        pub_b64 = ""
        for line in gen.stdout.splitlines():
            if line.startswith("LICENSING_PUBLIC_KEY_B64="):
                pub_b64 = line.split("=", 1)[1].strip()
        assert pub_b64 and priv_path.is_file(), f"Keypair generation failed:\n{gen.stdout}\n{gen.stderr}"
        print(f"[e2e-lic] Keypair generated (pubkey={pub_b64[:12]}...)")

        # 2. Seed a test company in the fresh SQLite DB and issue a license via `issue_license`
        sys.path.insert(0, str(REPO_ROOT))
        os.environ.update(env)
        os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
        import django

        django.setup()
        from core.models import Company
        from licensing import crypto
        from licensing.models import License

        company = Company.objects.create(
            name="E2E Licencing SARL",
            ice="000999888777666",
            identifiant_fiscal="99988877",
            registre_commerce="RC-E2E",
            address="1 Rue E2E",
            city="Casablanca",
        )

        print("[e2e-lic] Running issue_license -> license.json...")
        _run_manage(
            [
                "issue_license",
                "--company", company.ice,
                "--plan", "placeholder_pro",
                "--modules", "core,tva,statements,payroll,ineo",
                "--max-users", "8",
                "--days", "35",
                "--output", str(lic_file),
            ],
            env,
        )
        assert lic_file.is_file(), "license.json was not written"

        # 3. Verify valid license in config dir (mirrors desktop get_license_status)
        st = crypto.verify_license_file(cfg_dir, public_key_b64=pub_b64)
        assert st["status"] == "valid", f"Expected valid, got: {st}"
        assert st["payload"]["company_name"] == "E2E Licencing SARL"
        assert st["payload"]["plan"] == "placeholder_pro"
        assert st["days_remaining"] >= 34
        print(f"[e2e-lic] Valid license verified (plan={st['payload']['plan']}, days_remaining={st['days_remaining']})")

        # 4. Corrupt 1 byte of the payload and confirm rejection
        raw = lic_file.read_text(encoding="utf-8")
        assert "placeholder_pro" in raw
        corrupted = raw.replace("placeholder_pro", "placeholder_pr0", 1)
        lic_file.write_text(corrupted, encoding="utf-8")
        bad = crypto.verify_license_file(cfg_dir, public_key_b64=pub_b64)
        assert bad["status"] == "invalid_signature", f"Expected invalid_signature after 1-byte mutation, got: {bad}"
        print("[e2e-lic] 1-byte payload tampering rejected cleanly (invalid_signature)")

        # 5. Verify expired detection
        _run_manage(
            [
                "issue_license",
                "--company", company.ice,
                "--plan", "placeholder_starter",
                "--days", "-2",
                "--output", str(lic_file),
            ],
            env,
        )
        exp = crypto.verify_license_file(cfg_dir, public_key_b64=pub_b64)
        assert exp["status"] == "expired", f"Expected expired, got: {exp}"
        print("[e2e-lic] Expired license detected cleanly (expired)")

        # 6. Verify renewal endpoint (active -> fresh valid token; suspended -> 403)
        from django.test import Client

        client = Client()
        lic_obj = License.objects.filter(company=company).order_by("created_at").first()
        assert lic_obj is not None
        r_ok = client.post(
            "/api/licensing/renew/",
            data=json.dumps({"license_id": str(lic_obj.license_id), "renewal_secret": lic_obj.renewal_secret}),
            content_type="application/json",
        )
        assert r_ok.status_code == 200, f"Renewal failed: {r_ok.status_code} {r_ok.content}"
        renewed = crypto.verify_license_token(r_ok.json(), public_key_b64=pub_b64)
        assert renewed["status"] == "valid" and renewed["days_remaining"] >= 34
        print("[e2e-lic] POST /api/licensing/renew/ active -> 200 fresh valid token")

        lic_obj.status = License.Status.SUSPENDED
        lic_obj.save(update_fields=["status"])
        r_susp = client.post(
            "/api/licensing/renew/",
            data=json.dumps({"license_id": str(lic_obj.license_id), "renewal_secret": lic_obj.renewal_secret}),
            content_type="application/json",
        )
        assert r_susp.status_code == 403 and "suspendu" in r_susp.json()["error"].lower()
        print(f"[e2e-lic] POST /api/licensing/renew/ suspended -> 403 ({r_susp.json()['error']})")

        print("LICENSING E2E TEST OK")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
