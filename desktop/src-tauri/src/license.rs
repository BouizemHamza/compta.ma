use base64::engine::general_purpose::STANDARD as B64;
use base64::Engine;
use chrono::{DateTime, Utc};
use ed25519_dalek::{Signature, Verifier, VerifyingKey};
use reqwest::Client;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::Duration;

pub const LICENSE_FILENAME: &str = "license.json";

// TODO: replace with real production public key before first paid release
// (generate via: python manage.py generate_licensing_keypair)
// Currently set to RFC 8032 test vector #1 public key (mirrors licensing/crypto.py).
pub const EMBEDDED_PUBLIC_KEY_B64: &str = "11qYAYKxCrfVS/7TyWQHOg7hcvPapiMlrwIaaPcHURo=";

// TODO: replace with real production renewal endpoint before first paid release
pub const DEFAULT_RENEWAL_URL: &str = "https://cloud.compta.ma/api/licensing/renew/";

pub const RENEWAL_THRESHOLD_DAYS: i64 = 7;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(tag = "status", rename_all = "snake_case")]
pub enum LicenseStatus {
    #[serde(rename_all = "camelCase")]
    Valid {
        until: String,
        days_remaining: i64,
        plan: String,
        modules: Vec<String>,
        company_name: String,
        license_id: String,
        max_users: u32,
    },
    Missing,
    #[serde(rename_all = "camelCase")]
    Expired {
        until: String,
        plan: String,
        company_name: String,
    },
    #[serde(rename_all = "camelCase")]
    InvalidSignature { reason: String },
}

#[derive(Debug, Clone, Deserialize)]
struct TokenEnvelope {
    payload: Value,
    signature: String,
    #[serde(default)]
    renewal_secret: Option<String>,
    #[serde(default)]
    renewal_url: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
struct LicensePayload {
    license_id: String,
    company_name: String,
    plan: String,
    #[serde(default)]
    modules: Vec<String>,
    // Informational only in v1 — TODO: hard max_users enforcement & hardware fingerprinting out of scope for v1
    #[serde(default = "default_max_users")]
    max_users: u32,
    #[allow(dead_code)]
    issued_at: String,
    valid_until: String,
}

fn default_max_users() -> u32 {
    5
}

pub fn license_file_path(config_dir: &Path) -> PathBuf {
    config_dir.join(LICENSE_FILENAME)
}

pub fn active_public_key_b64() -> String {
    std::env::var("COMPTA_LICENSING_PUBKEY_B64")
        .ok()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| EMBEDDED_PUBLIC_KEY_B64.to_string())
}

fn parse_verifying_key(pubkey_b64: &str) -> Result<VerifyingKey, String> {
    let raw = B64
        .decode(pubkey_b64.trim())
        .map_err(|e| format!("Clé publique Base64 invalide : {e}"))?;
    let bytes: [u8; 32] = raw
        .try_into()
        .map_err(|_| "Clé publique Ed25519 invalide (32 octets attendus).".to_string())?;
    VerifyingKey::from_bytes(&bytes).map_err(|e| format!("Clé publique Ed25519 invalide : {e}"))
}

/// Verify a signed license JSON string against `pubkey_b64` at reference time `now`.
/// `serde_json::to_vec(&envelope.payload)` produces compact UTF-8 JSON with sorted keys
/// (BTreeMap), matching Python's `json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`.
pub fn verify_token_str(token_text: &str, pubkey_b64: &str, now: DateTime<Utc>) -> LicenseStatus {
    let envelope: TokenEnvelope = match serde_json::from_str(token_text) {
        Ok(e) => e,
        Err(e) => {
            return LicenseStatus::InvalidSignature {
                reason: format!("Format JSON invalide : {e}"),
            }
        }
    };

    if !envelope.payload.is_object() {
        return LicenseStatus::InvalidSignature {
            reason: "Le champ payload doit être un objet JSON.".into(),
        };
    }

    let vk = match parse_verifying_key(pubkey_b64) {
        Ok(k) => k,
        Err(reason) => return LicenseStatus::InvalidSignature { reason },
    };

    let sig_raw = match B64.decode(envelope.signature.trim()) {
        Ok(b) => b,
        Err(e) => {
            return LicenseStatus::InvalidSignature {
                reason: format!("Signature Base64 invalide : {e}"),
            }
        }
    };
    let sig_bytes: [u8; 64] = match sig_raw.try_into() {
        Ok(b) => b,
        Err(_) => {
            return LicenseStatus::InvalidSignature {
                reason: "Signature Ed25519 invalide (64 octets attendus).".into(),
            }
        }
    };
    let signature = Signature::from_bytes(&sig_bytes);

    let canonical_bytes = match serde_json::to_vec(&envelope.payload) {
        Ok(b) => b,
        Err(e) => {
            return LicenseStatus::InvalidSignature {
                reason: format!("Sérialisation payload impossible : {e}"),
            }
        }
    };

    if vk.verify(&canonical_bytes, &signature).is_err() {
        return LicenseStatus::InvalidSignature {
            reason: "Signature Ed25519 invalide ou jeton altéré.".into(),
        };
    }

    let payload: LicensePayload = match serde_json::from_value(envelope.payload) {
        Ok(p) => p,
        Err(e) => {
            return LicenseStatus::InvalidSignature {
                reason: format!("Champs de licence incomplets : {e}"),
            }
        }
    };

    let valid_until = match DateTime::parse_from_rfc3339(payload.valid_until.trim()) {
        Ok(dt) => dt.with_timezone(&Utc),
        Err(e) => {
            return LicenseStatus::InvalidSignature {
                reason: format!("Date valid_until invalide : {e}"),
            }
        }
    };

    if valid_until < now {
        return LicenseStatus::Expired {
            until: payload.valid_until,
            plan: payload.plan,
            company_name: payload.company_name,
        };
    }

    let days_remaining = (valid_until - now).num_seconds() / 86_400;
    LicenseStatus::Valid {
        until: payload.valid_until,
        days_remaining,
        plan: payload.plan,
        modules: payload.modules,
        company_name: payload.company_name,
        license_id: payload.license_id,
        max_users: payload.max_users,
    }
}

pub fn load_and_verify_from_dir(
    config_dir: &Path,
    pubkey_b64: &str,
    now: DateTime<Utc>,
) -> LicenseStatus {
    let path = license_file_path(config_dir);
    if !path.exists() {
        return LicenseStatus::Missing;
    }
    match fs::read_to_string(&path) {
        Ok(raw) => verify_token_str(&raw, pubkey_b64, now),
        Err(e) => LicenseStatus::InvalidSignature {
            reason: format!("Lecture impossible de {} : {e}", path.display()),
        },
    }
}

fn write_atomic(config_dir: &Path, content: &str) -> Result<PathBuf, String> {
    fs::create_dir_all(config_dir)
        .map_err(|e| format!("Impossible de créer {} : {e}", config_dir.display()))?;
    let path = license_file_path(config_dir);
    let tmp = config_dir.join(format!("{LICENSE_FILENAME}.tmp"));
    fs::write(&tmp, content)
        .map_err(|e| format!("Écriture impossible dans {} : {e}", tmp.display()))?;
    fs::rename(&tmp, &path)
        .map_err(|e| format!("Impossible d'enregistrer {} : {e}", path.display()))?;
    Ok(path)
}

/// Parse, verify, and atomically persist a pasted license token into `<config_dir>/license.json`.
pub fn activate_in_dir(
    config_dir: &Path,
    token_text: &str,
    pubkey_b64: &str,
    now: DateTime<Utc>,
) -> Result<LicenseStatus, String> {
    let trimmed = token_text.trim();
    if trimmed.is_empty() {
        return Err("Veuillez coller un jeton de licence JSON.".into());
    }
    let status = verify_token_str(trimmed, pubkey_b64, now);
    match &status {
        LicenseStatus::Valid { .. } => {
            write_atomic(config_dir, trimmed)?;
            Ok(status)
        }
        LicenseStatus::Expired { until, .. } => {
            Err(format!("Ce jeton de licence a expiré le {until}."))
        }
        LicenseStatus::InvalidSignature { reason } => Err(reason.clone()),
        LicenseStatus::Missing => Err("Jeton de licence vide.".into()),
    }
}

/// Opportunistic background renewal: if the current valid license has fewer than 7 days left
/// and includes a `renewal_secret`, attempt to fetch a fresh signed token and replace `license.json`.
/// Any failure is logged silently and never surfaced to the user.
pub async fn try_opportunistic_renewal(config_dir: &Path, client: &Client, pubkey_b64: &str) {
    let path = license_file_path(config_dir);
    let raw = match fs::read_to_string(&path) {
        Ok(r) => r,
        Err(_) => return,
    };

    let now = Utc::now();
    let (license_id, days_remaining) = match verify_token_str(&raw, pubkey_b64, now) {
        LicenseStatus::Valid {
            license_id,
            days_remaining,
            ..
        } => (license_id, days_remaining),
        _ => return,
    };

    if days_remaining >= RENEWAL_THRESHOLD_DAYS {
        return;
    }

    let envelope: TokenEnvelope = match serde_json::from_str(&raw) {
        Ok(e) => e,
        Err(_) => return,
    };
    let renewal_secret = match envelope.renewal_secret.as_deref() {
        Some(s) if !s.trim().is_empty() => s.trim().to_string(),
        _ => return,
    };
    let renewal_url = envelope
        .renewal_url
        .as_deref()
        .map(|s| s.trim())
        .filter(|s| !s.is_empty())
        .unwrap_or(DEFAULT_RENEWAL_URL)
        .to_string();

    let body = serde_json::json!({
        "license_id": license_id,
        "renewal_secret": renewal_secret,
    });

    let resp = match client
        .post(&renewal_url)
        .json(&body)
        .timeout(Duration::from_secs(15))
        .send()
        .await
    {
        Ok(r) => r,
        Err(e) => {
            eprintln!("[licensing] Opportunistic renewal skipped (offline/network): {e}");
            return;
        }
    };

    if !resp.status().is_success() {
        eprintln!(
            "[licensing] Opportunistic renewal returned HTTP {}",
            resp.status()
        );
        return;
    }

    let fresh_text = match resp.text().await {
        Ok(t) => t,
        Err(e) => {
            eprintln!("[licensing] Failed reading renewal response: {e}");
            return;
        }
    };

    match activate_in_dir(config_dir, &fresh_text, pubkey_b64, Utc::now()) {
        Ok(_) => eprintln!("[licensing] License renewed automatically in background."),
        Err(e) => eprintln!("[licensing] Ignored invalid renewal response: {e}"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use chrono::Duration as ChronoDuration;
    use ed25519_dalek::{Signer, SigningKey};
    use std::time::{SystemTime, UNIX_EPOCH};

    fn temp_dir(tag: &str) -> PathBuf {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let dir = std::env::temp_dir().join(format!("compta_ma_lic_test_{tag}_{nanos}"));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn make_keypair() -> (SigningKey, String) {
        let seed: [u8; 32] = [42u8; 32];
        let sk = SigningKey::from_bytes(&seed);
        let pub_b64 = B64.encode(sk.verifying_key().to_bytes());
        (sk, pub_b64)
    }

    fn sign_token(sk: &SigningKey, valid_until: DateTime<Utc>) -> String {
        let now = Utc::now();
        let payload = serde_json::json!({
            "license_id": "550e8400-e29b-41d4-a716-446655440000",
            "company_name": "Cabinet Démo SARL",
            "plan": "placeholder_pro",
            "modules": ["core", "tva", "statements", "payroll", "ineo"],
            "max_users": 10,
            "issued_at": now.to_rfc3339(),
            "valid_until": valid_until.to_rfc3339(),
        });
        let canonical = serde_json::to_vec(&payload).unwrap();
        let sig = sk.sign(&canonical);
        serde_json::json!({
            "payload": payload,
            "signature": B64.encode(sig.to_bytes()),
        })
        .to_string()
    }

    #[test]
    fn missing_file_returns_missing() {
        let dir = temp_dir("missing");
        let (_, pub_b64) = make_keypair();
        let st = load_and_verify_from_dir(&dir, &pub_b64, Utc::now());
        assert_eq!(st, LicenseStatus::Missing);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn valid_token_round_trip() {
        let dir = temp_dir("valid");
        let (sk, pub_b64) = make_keypair();
        let now = Utc::now();
        let token = sign_token(&sk, now + ChronoDuration::days(35));

        let activated = activate_in_dir(&dir, &token, &pub_b64, now).unwrap();
        assert!(matches!(activated, LicenseStatus::Valid { days_remaining: 34..=35, .. }));

        let reloaded = load_and_verify_from_dir(&dir, &pub_b64, now);
        assert_eq!(reloaded, activated);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn tampered_payload_rejected() {
        let dir = temp_dir("tampered");
        let (sk, pub_b64) = make_keypair();
        let now = Utc::now();
        let token = sign_token(&sk, now + ChronoDuration::days(35));
        let tampered = token.replace("placeholder_pro", "placeholder_pr0");

        let err = activate_in_dir(&dir, &tampered, &pub_b64, now).unwrap_err();
        assert!(err.contains("invalide") || err.contains("altéré"));

        // Even if written directly to disk, load_and_verify reports InvalidSignature
        fs::write(license_file_path(&dir), &tampered).unwrap();
        let loaded = load_and_verify_from_dir(&dir, &pub_b64, now);
        assert!(matches!(loaded, LicenseStatus::InvalidSignature { .. }));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn expired_token_detected() {
        let dir = temp_dir("expired");
        let (sk, pub_b64) = make_keypair();
        let now = Utc::now();
        let token = sign_token(&sk, now - ChronoDuration::days(2));

        assert!(activate_in_dir(&dir, &token, &pub_b64, now).is_err());

        fs::write(license_file_path(&dir), &token).unwrap();
        let loaded = load_and_verify_from_dir(&dir, &pub_b64, now);
        assert!(matches!(loaded, LicenseStatus::Expired { .. }));
        let _ = fs::remove_dir_all(&dir);
    }
}
