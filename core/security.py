"""Authentication hardening utilities:
- Cache-backed login & 2FA rate limiting (per IP+email and per IP)
- Pure-stdlib RFC 6238 TOTP (SHA-1, 30s step, 6 digits, constant-time verify, replay guard)
- Authenticated password change & TOTP 2FA enrollment/disable services with audit logging
"""
import base64
import hashlib
import hmac
import math
import secrets
import struct
import time
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.utils import timezone

from core import audit
from ledger.errors import LedgerError


# ------------------------------------------------------------------ rate limiting
def _key(prefix: str, raw: str) -> str:
    return f"rl:{prefix}:{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:32]}"


def client_ip_from_request(request) -> str:
    fwd = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return (fwd.split(",")[0].strip() if fwd else request.META.get("REMOTE_ADDR")) or "unknown"


def check_login_rate_limit(ip: str, email: str) -> int:
    """Return retry_after seconds (>0) if login is currently throttled, else 0."""
    max_pair = int(getattr(settings, "LOGIN_RATE_LIMIT_MAX_ATTEMPTS", 5))
    max_ip = int(getattr(settings, "LOGIN_RATE_LIMIT_IP_MAX_ATTEMPTS", 20))
    window = int(getattr(settings, "LOGIN_RATE_LIMIT_WINDOW_SECONDS", 900))
    now = int(time.time())
    norm_email = str(email or "").strip().lower()

    for prefix, ident, limit in (("pair", f"{ip}|{norm_email}", max_pair), ("ip", ip, max_ip)):
        state = cache.get(_key(prefix, ident))
        if state and state.get("count", 0) >= limit:
            remaining = int(state.get("expires_at", now + window) - now)
            if remaining > 0:
                return remaining
    return 0


def record_login_failure(ip: str, email: str) -> int:
    """Increment failure counters; returns new pair failure count."""
    window = int(getattr(settings, "LOGIN_RATE_LIMIT_WINDOW_SECONDS", 900))
    now = int(time.time())
    norm_email = str(email or "").strip().lower()
    pair_count = 0
    for prefix, ident in (("pair", f"{ip}|{norm_email}"), ("ip", ip)):
        k = _key(prefix, ident)
        state = cache.get(k)
        if not state or state.get("expires_at", 0) <= now:
            state = {"count": 1, "expires_at": now + window}
        else:
            state = {"count": state["count"] + 1, "expires_at": state["expires_at"]}
        ttl = max(1, int(state["expires_at"] - now))
        cache.set(k, state, timeout=ttl)
        if prefix == "pair":
            pair_count = state["count"]
    return pair_count


def clear_login_failures(ip: str, email: str):
    norm_email = str(email or "").strip().lower()
    cache.delete(_key("pair", f"{ip}|{norm_email}"))


def retry_after_message(seconds: int) -> str:
    mins = max(1, math.ceil(seconds / 60))
    return f"Trop de tentatives de connexion. Réessayez dans {mins} minute(s)."


# ------------------------------------------------------------------ RFC 6238 TOTP
def generate_totp_secret() -> str:
    """160-bit random Base32 secret (no padding, compatible with all authenticator apps)."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _b32_decode(secret: str) -> bytes:
    cleaned = str(secret or "").strip().replace(" ", "").upper()
    pad = (-len(cleaned)) % 8
    return base64.b32decode(cleaned + ("=" * pad), casefold=True)


def totp_code(secret: str, for_time: int | None = None, step: int = 30, digits: int = 6) -> str:
    """Compute RFC 6238 TOTP code (HMAC-SHA1)."""
    t = int(time.time() if for_time is None else for_time)
    counter = t // step
    key = _b32_decode(secret)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code_int).zfill(digits)


def verify_totp(secret: str, code: str, *, for_time: int | None = None, step: int = 30, window: int = 1,
                replay_key: str | None = None) -> bool:
    """Verify a 6-digit TOTP code with ±window step clock-skew tolerance and optional replay protection."""
    clean = str(code or "").strip().replace(" ", "")
    if not clean.isdigit() or len(clean) != 6 or not secret:
        return False
    t = int(time.time() if for_time is None else for_time)
    base_step = t // step
    for delta in range(-window, window + 1):
        candidate_step = base_step + delta
        expected = totp_code(secret, for_time=candidate_step * step, step=step)
        if hmac.compare_digest(clean, expected):
            if replay_key:
                rk = f"totp_used:{replay_key}"
                last_step = cache.get(rk)
                if last_step is not None and candidate_step <= last_step:
                    return False
                cache.set(rk, candidate_step, timeout=step * (window * 2 + 2))
            return True
    return False


def provisioning_uri(secret: str, email: str, issuer: str = "Compta MA") -> str:
    label = quote(f"{issuer}:{email}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30"


# ------------------------------------------------------------------ user self-service security
def change_user_password(user, current_password: str, new_password: str):
    if not current_password or not user.check_password(current_password):
        raise LedgerError("Mot de passe actuel incorrect.")
    if not new_password:
        raise LedgerError("Le nouveau mot de passe est obligatoire.")
    try:
        validate_password(new_password, user=user)
    except ValidationError as e:
        raise LedgerError(" ".join(e.messages))
    user.set_password(new_password)
    user.save(update_fields=["password"])
    audit.log("CHANGE_PASSWORD", user, after={"email": user.email})


def enable_totp(user, pending_secret: str, code: str):
    if not pending_secret:
        raise LedgerError("Aucune configuration 2FA en cours. Lancez d'abord l'initialisation.")
    if not verify_totp(pending_secret, code, replay_key=f"setup:{user.id}"):
        raise LedgerError("Code TOTP invalide. Vérifiez l'heure de votre téléphone et réessayez.")
    user.totp_secret = pending_secret
    user.totp_enabled = True
    user.totp_confirmed_at = timezone.now()
    user.save(update_fields=["totp_secret", "totp_enabled", "totp_confirmed_at"])
    audit.log("ENABLE_2FA", user, after={"email": user.email, "totp_enabled": True})


def disable_totp(user, password: str, code: str):
    if not user.totp_enabled:
        raise LedgerError("La double authentification n'est pas activée sur ce compte.")
    if not password or not user.check_password(password):
        raise LedgerError("Mot de passe incorrect.")
    if not verify_totp(user.totp_secret, code, replay_key=f"user:{user.id}"):
        raise LedgerError("Code TOTP invalide.")
    user.totp_secret = ""
    user.totp_enabled = False
    user.totp_confirmed_at = None
    user.save(update_fields=["totp_secret", "totp_enabled", "totp_confirmed_at"])
    audit.log("DISABLE_2FA", user, after={"email": user.email, "totp_enabled": False})
