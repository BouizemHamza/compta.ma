"""User security self-service API: password change, session security summary, optional TOTP 2FA."""
from django.conf import settings
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.password_validation import password_validators_help_texts

from core import security as sec

from .http import ApiError, api, body

PENDING_SECRET_SESSION_KEY = "_pending_totp_secret"


@api(("GET",))
def security_status(request):
    u = request.user
    return {
        "email": u.email,
        "totp_enabled": bool(u.totp_enabled),
        "totp_confirmed_at": u.totp_confirmed_at.isoformat() if u.totp_confirmed_at else None,
        "idle_timeout_seconds": int(getattr(settings, "SESSION_IDLE_TIMEOUT_SECONDS", 1800)),
        "session_cookie_age": int(getattr(settings, "SESSION_COOKIE_AGE", 28800)),
        "password_policy": password_validators_help_texts(),
    }


@api(("POST",))
def change_password(request):
    b = body(request)
    sec.change_user_password(request.user, b.get("current_password", ""), b.get("new_password", ""))
    update_session_auth_hash(request, request.user)
    return {"changed": True}


@api(("POST",))
def totp_setup(request):
    if request.user.totp_enabled:
        raise ApiError("La double authentification est déjà activée.")
    secret = sec.generate_totp_secret()
    request.session[PENDING_SECRET_SESSION_KEY] = secret
    return {
        "secret": secret,
        "otpauth_uri": sec.provisioning_uri(secret, request.user.email),
    }


@api(("POST",))
def totp_confirm(request):
    b = body(request)
    pending = request.session.get(PENDING_SECRET_SESSION_KEY, "")
    sec.enable_totp(request.user, pending, b.get("code", ""))
    request.session.pop(PENDING_SECRET_SESSION_KEY, None)
    return {"totp_enabled": True}


@api(("POST",))
def totp_disable(request):
    b = body(request)
    sec.disable_totp(request.user, b.get("password", ""), b.get("code", ""))
    return {"totp_enabled": False}
