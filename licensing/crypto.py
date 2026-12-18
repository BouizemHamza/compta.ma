"""Ed25519 signing and verification for Compta.ma self-contained license tokens.

SECURITY INVARIANT:
- The PRIVATE signing key lives ONLY on our managed cloud deployment at the path given by
  `LICENSING_PRIVATE_KEY_PATH` (never committed to Git, never bundled into `desktop/sidecar/`).
- Only the PUBLIC key is embedded here (and mirrored in `desktop/src-tauri/src/license.rs`).
"""
from __future__ import annotations

import base64
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

# TODO: replace with real production public key before first paid release
# (generate via: python manage.py generate_licensing_keypair)
# Currently set to RFC 8032 test vector #1 public key as a clearly marked placeholder.
EMBEDDED_PUBLIC_KEY_B64 = "11qYAYKxCrfVS/7TyWQHOg7hcvPapiMlrwIaaPcHURo="

# Renewal hard cutoff: active licenses expired longer than this require manual reactivation.
RENEWAL_HARD_CUTOFF_DAYS = 90


class LicensingError(Exception):
    """Raised when key loading, signing, or token parsing fails."""


def canonical_payload_bytes(payload: dict) -> bytes:
    """Deterministic UTF-8 JSON bytes matching Rust's `serde_json::to_vec(&Value)` (sorted keys, compact)."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def generate_keypair_files(private_key_path: Path, *, force: bool = False) -> tuple[Path, str]:
    """Generate a new Ed25519 keypair, write PEM private key to `private_key_path`, return (path, pubkey_b64)."""
    path = Path(private_key_path).expanduser().resolve()
    if path.exists() and not force:
        raise LicensingError(
            f"Le fichier clé privée existe déjà ({path}). Utilisez --force pour l'écraser."
        )
    path.parent.mkdir(parents=True, exist_ok=True)

    priv = Ed25519PrivateKey.generate()
    pem = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    path.write_bytes(pem)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass

    pub_raw = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return path, base64.b64encode(pub_raw).decode("ascii")


def load_private_key(private_key_path: str | Path | None = None) -> Ed25519PrivateKey:
    """Load the Ed25519 private signing key from `LICENSING_PRIVATE_KEY_PATH` (or explicit path)."""
    raw_path = private_key_path or os.environ.get("LICENSING_PRIVATE_KEY_PATH", "").strip()
    if not raw_path:
        raise LicensingError(
            "LICENSING_PRIVATE_KEY_PATH non défini. Générez une paire de clés avec "
            "`python manage.py generate_licensing_keypair` et définissez LICENSING_PRIVATE_KEY_PATH."
        )
    path = Path(raw_path).expanduser()
    if not path.is_file():
        raise LicensingError(f"Clé privée introuvable : {path}")
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise LicensingError("La clé fournie n'est pas une clé privée Ed25519.")
    return key


def public_key_b64_from_private(priv: Ed25519PrivateKey) -> str:
    raw = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return base64.b64encode(raw).decode("ascii")


def get_public_key_b64(override: str | None = None) -> str:
    if override:
        return override.strip()
    env_key = os.environ.get("LICENSING_PUBLIC_KEY_B64", "").strip()
    return env_key or EMBEDDED_PUBLIC_KEY_B64


def sign_license_payload(
    payload: dict,
    *,
    private_key: Ed25519PrivateKey | None = None,
    private_key_path: str | Path | None = None,
    renewal_secret: str | None = None,
    renewal_url: str | None = None,
) -> dict:
    """Sign `payload` with Ed25519 and return the detached-signature JSON token envelope."""
    priv = private_key or load_private_key(private_key_path)
    sig = priv.sign(canonical_payload_bytes(payload))
    envelope: dict = {
        "payload": payload,
        "signature": base64.b64encode(sig).decode("ascii"),
    }
    if renewal_secret:
        envelope["renewal_secret"] = renewal_secret
    if renewal_url:
        envelope["renewal_url"] = renewal_url
    return envelope


def _parse_iso8601(val: str) -> datetime:
    s = str(val or "").strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def verify_license_token(
    token: dict | str,
    *,
    public_key_b64: str | None = None,
    now: datetime | None = None,
) -> dict:
    """Verify a signed license token (dict or JSON string) using only the Ed25519 public key.

    Returns a dict with `status` in {"valid", "expired", "invalid_signature"}.
    """
    if isinstance(token, str):
        try:
            obj = json.loads(token)
        except json.JSONDecodeError as e:
            return {"status": "invalid_signature", "reason": f"JSON invalide : {e}"}
    elif isinstance(token, dict):
        obj = token
    else:
        return {"status": "invalid_signature", "reason": "Format de jeton invalide."}

    payload = obj.get("payload")
    sig_b64 = obj.get("signature")
    if not isinstance(payload, dict) or not isinstance(sig_b64, str) or not sig_b64.strip():
        return {"status": "invalid_signature", "reason": "Champs payload ou signature manquants."}

    try:
        pub_bytes = base64.b64decode(get_public_key_b64(public_key_b64), validate=True)
        pub = Ed25519PublicKey.from_public_bytes(pub_bytes)
        sig_bytes = base64.b64decode(sig_b64.strip(), validate=True)
        pub.verify(sig_bytes, canonical_payload_bytes(payload))
    except (ValueError, InvalidSignature) as e:
        return {"status": "invalid_signature", "reason": f"Signature Ed25519 invalide : {e}"}

    try:
        valid_until = _parse_iso8601(payload["valid_until"])
    except (KeyError, ValueError) as e:
        return {"status": "invalid_signature", "reason": f"Champ valid_until invalide : {e}"}

    ref_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    delta = valid_until - ref_now
    days_remaining = int(delta.total_seconds() // 86400)

    if valid_until < ref_now:
        return {
            "status": "expired",
            "payload": payload,
            "valid_until": payload["valid_until"],
            "days_remaining": days_remaining,
        }

    return {
        "status": "valid",
        "payload": payload,
        "valid_until": payload["valid_until"],
        "days_remaining": days_remaining,
    }


def verify_license_file(
    config_dir: Path,
    *,
    public_key_b64: str | None = None,
    now: datetime | None = None,
) -> dict:
    """Verify `<config_dir>/license.json`, mirroring Rust's `license::load_and_verify_from_dir`."""
    path = Path(config_dir) / "license.json"
    if not path.is_file():
        return {"status": "missing"}
    return verify_license_token(
        path.read_text(encoding="utf-8"),
        public_key_b64=public_key_b64,
        now=now,
    )
