# Compta.ma — Licensing & Activation Architecture

Compta.ma uses **self-contained Ed25519-signed license tokens** for Standalone and LAN-server desktop installations, paired with a lightweight database middleware for managed Cloud deployments.

Key design goals:
- Works permanently online, intermittently online, or completely air-gapped (offline).
- **Never deletes customer data or locks users out**: when a license is missing or expired on Standalone/LAN, the app enters **read-only mode** (existing accounting data and reports remain fully viewable; only create/update/delete actions are blocked) with a persistent renewal banner.
- **Zero private key exposure**: the Ed25519 private signing key lives **only** on our managed cloud deployment (`LICENSING_PRIVATE_KEY_PATH`). It is never committed to Git and never bundled into `desktop/sidecar/` or any customer installer. Only the 32-byte public key is embedded in customer binaries.

---

## 1. Signed License Token Format

```json
{
  "payload": {
    "license_id": "550e8400-e29b-41d4-a716-446655440000",
    "company_name": "DEMO SARL",
    "plan": "placeholder_pro",
    "modules": ["core", "tva", "statements", "payroll", "ineo"],
    "max_users": 5,
    "issued_at": "2026-12-18T08:00:00Z",
    "valid_until": "2027-01-22T08:00:00Z"
  },
  "signature": "<base64 of 64-byte Ed25519 signature>",
  "renewal_secret": "<optional opaque token authenticating POST /api/licensing/renew/>",
  "renewal_url": "<optional HTTPS renewal endpoint override>"
}
```

- **Canonical signing bytes**: Ed25519 signs the exact compact UTF-8 JSON of `payload` with sorted keys (`json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)` in Python, matching `serde_json::to_vec(&serde_json::Value)` in Rust byte-for-byte).
- **Short validity window**: Tokens are issued for **35 days** by default (subscription-style auto-renewal rather than multi-year static keys).
- **Placeholder plans**: Current plan names (`placeholder_starter`, `placeholder_pro`, `placeholder_enterprise`) are clearly marked placeholders; no final commercial pricing or tiers are invented here.

---

## 2. Key Management (`generate_licensing_keypair`)

Generate the Ed25519 keypair **outside the Git repository** on our managed cloud/release host:

```powershell
$env:LICENSING_PRIVATE_KEY_PATH = "$HOME\.compta-ma-secrets\licensing_private.pem"
python manage.py generate_licensing_keypair
```

This writes the PKCS#8 PEM private key (mode `0600`) to `LICENSING_PRIVATE_KEY_PATH` and prints `LICENSING_PUBLIC_KEY_B64=<base64>`.

**Embedding / rotating the public key**:
Copy the printed Base64 public key into **both** locations before building a release:
1. `licensing/crypto.py` → `EMBEDDED_PUBLIC_KEY_B64 = "<base64>"`
2. `desktop/src-tauri/src/license.rs` → `pub const EMBEDDED_PUBLIC_KEY_B64: &str = "<base64>";`

*(For local testing without editing source constants, both Python and Rust also honor environment overrides: `LICENSING_PUBLIC_KEY_B64` in Python and `COMPTA_LICENSING_PUBKEY_B64` in Rust.)*

**Never commit `licensing_private.pem` to Git and never copy it into `desktop/sidecar/`.**

---

## 3. Issuing a License (`issue_license`)

Run on our managed cloud deployment when a customer signs up or upgrades:

```powershell
$env:LICENSING_PRIVATE_KEY_PATH = "$HOME\.compta-ma-secrets\licensing_private.pem"
python manage.py issue_license `
  --company 000000000000019 `
  --plan placeholder_pro `
  --modules core,tva,statements,payroll,ineo `
  --max-users 10 `
  --days 35 `
  --output customer_license.json
```

- Accepts `--company` as the company's ICE, UUID, or exact name.
- Creates the `licensing.License` database row (including a random `renewal_secret`) and outputs the signed JSON token.
- An equivalent superuser-only endpoint `POST /api/licensing/issue/` is also available for internal admin automation.

Send `customer_license.json` to the customer. In the desktop app (Standalone or LAN mode), they open **Paramètres → Licence** (`/parametres/licence`), paste the JSON token, and click **Activer la licence**. The desktop app verifies the Ed25519 signature locally and atomically writes `%APPDATA%\ma.comptapro.desktop\license.json` (next to `connection.json`).

---

## 4. Renewal & Status Endpoints

### Opportunistic Desktop Auto-Renewal
- On app startup and every **6 hours** while running (Standalone and LAN modes only), `desktop/src-tauri/src/license.rs` checks `license.json`.
- If the license is valid, has **fewer than 7 days remaining**, and contains a `renewal_secret`, it silently sends:
  ```http
  POST /api/licensing/renew/
  Content-Type: application/json

  {"license_id": "<uuid>", "renewal_secret": "<secret>"}
  ```
- If the cloud server confirms `status == "active"` and the license is within the 90-day hard cutoff, it extends `valid_until` by 35 days and returns a freshly signed token. The desktop app verifies the signature and atomically replaces `license.json`.
- If offline or unreachable, the error is logged silently and never interrupts the user.
- If the subscription is `suspended` or `cancelled`, `/api/licensing/renew/` returns HTTP `403` with `{"error": "Abonnement suspendu — contactez-nous"}`.
- `/api/licensing/renew/` is public (no user session required) and **rate-limited** per IP and per `license_id`.

### Diagnostic Status Check
- `GET /api/licensing/status/<license_id>/` (public, no auth) returns `{"license_id": "...", "status": "active|suspended|cancelled"}` for support diagnostics.

---

## 5. Cloud-Mode Enforcement (Part C)

On our managed cloud deployment (`DEPLOY_MODE=cloud`), `licensing.middleware.CloudLicenseMiddleware` checks the company's latest `License` row directly in the database on `/api/companies/<company_id>/...` requests:
- Missing, suspended/cancelled, or expired → returns HTTP **`402 Payment Required`** JSON.
- `/health/`, `/api/auth/*`, `/api/licensing/*`, and `/admin/` remain accessible.
- In `DEPLOY_MODE=onprem` (default for local/LAN/Standalone), this middleware is a no-op, and in Cloud mode the desktop app skips all local license UI/banners.

---

## 6. Explicitly Not Implemented Yet (Out of Scope for v1)

- **Hardware fingerprinting / machine binding**: Not implemented in v1 (customers can move `license.json` between machines if they reinstall/migrate).
- **Hard `max_users` enforcement**: `max_users` is stored in the payload and displayed as informational only in v1; user creation is not blocked when exceeded.
- **Commercial pricing tiers & payment/billing integration**: Plan names (`placeholder_starter`, `placeholder_pro`, `placeholder_enterprise`) are placeholders; Stripe/CMI billing and automated invoicing are out of scope.
- **Production keypair & renewal domain**: `EMBEDDED_PUBLIC_KEY_B64` (RFC 8032 test vector #1) and `DEFAULT_RENEWAL_URL` (`https://cloud.compta.ma/api/licensing/renew/`) are placeholders to be replaced before the first paid release.
