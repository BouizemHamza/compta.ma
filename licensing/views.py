"""Licensing API endpoints (cloud issuance, public rate-limited renewal, public status check)."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from core.models import Company
from core.security import client_ip_from_request

from . import crypto
from .models import DEFAULT_MODULES, DEFAULT_VALIDITY_DAYS, License

RENEW_RATE_LIMIT_IP = 30
RENEW_RATE_LIMIT_LICENSE = 10
RENEW_RATE_WINDOW_SECONDS = 900  # 15 minutes


def _rate_key(prefix: str, ident: str) -> str:
    return f"lic_rl:{prefix}:{hashlib.sha256(ident.encode('utf-8')).hexdigest()[:32]}"


def _check_and_bump_rate_limit(ip: str, license_id: str) -> int:
    """Return retry_after seconds (>0) if throttled, else increment and return 0."""
    now = int(time.time())
    checks = (
        ("ip", ip, int(getattr(settings, "LICENSING_RENEW_RL_IP", RENEW_RATE_LIMIT_IP))),
        ("lic", license_id, int(getattr(settings, "LICENSING_RENEW_RL_LICENSE", RENEW_RATE_LIMIT_LICENSE))),
    )
    for prefix, ident, limit in checks:
        state = cache.get(_rate_key(prefix, ident))
        if state and state.get("count", 0) >= limit:
            rem = int(state.get("expires_at", now + RENEW_RATE_WINDOW_SECONDS) - now)
            if rem > 0:
                return rem
    for prefix, ident, _ in checks:
        k = _rate_key(prefix, ident)
        state = cache.get(k)
        if not state or state.get("expires_at", 0) <= now:
            state = {"count": 1, "expires_at": now + RENEW_RATE_WINDOW_SECONDS}
        else:
            state = {"count": state["count"] + 1, "expires_at": state["expires_at"]}
        cache.set(k, state, timeout=max(1, int(state["expires_at"] - now)))
    return 0


def _json_body(request) -> dict | None:
    try:
        raw = request.body.decode("utf-8") if request.body else "{}"
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


@require_POST
def issue_license_view(request):
    """Admin-only endpoint to issue a signed license token + matching License row."""
    if not request.user.is_authenticated or not request.user.is_superuser:
        return JsonResponse({"error": "Accès administrateur requis."}, status=403)
    data = _json_body(request)
    if data is None:
        return JsonResponse({"error": "Corps JSON invalide."}, status=400)

    company_id = data.get("company_id")
    company = Company.objects.filter(pk=company_id).first() if company_id else None
    if company is None:
        return JsonResponse({"error": "Société introuvable."}, status=404)

    plan = str(data.get("plan") or "placeholder_pro").strip()[:40]
    modules = data.get("modules") if isinstance(data.get("modules"), list) else list(DEFAULT_MODULES)
    try:
        max_users = max(1, int(data.get("max_users", 5)))
        days = max(1, int(data.get("days", DEFAULT_VALIDITY_DAYS)))
    except (TypeError, ValueError):
        return JsonResponse({"error": "Paramètres max_users ou days invalides."}, status=400)

    now = timezone.now()
    lic = License.objects.create(
        company=company,
        plan=plan,
        modules=modules,
        max_users=max_users,
        issued_at=now,
        valid_until=now + timedelta(days=days),
        status=License.Status.ACTIVE,
    )
    try:
        token = crypto.sign_license_payload(
            lic.to_payload(),
            renewal_secret=lic.renewal_secret,
            renewal_url=data.get("renewal_url") or None,
        )
    except crypto.LicensingError as e:
        lic.delete()
        return JsonResponse({"error": str(e)}, status=500)

    return JsonResponse(
        {"license_id": str(lic.license_id), "status": lic.status, "token": token},
        status=201,
    )


@csrf_exempt
@require_POST
def renew_license_view(request):
    """Public, rate-limited renewal endpoint.

    Body: `{"license_id": "<uuid>", "renewal_secret": "<secret>"}`
    Returns a fresh signed token extending `valid_until` by 35 days if active and within cutoff.
    """
    data = _json_body(request)
    if data is None:
        return JsonResponse({"error": "Corps JSON invalide."}, status=400)

    license_id = str(data.get("license_id") or "").strip()
    renewal_secret = str(data.get("renewal_secret") or "").strip()
    if not license_id or not renewal_secret:
        return JsonResponse({"error": "license_id et renewal_secret requis."}, status=400)

    ip = client_ip_from_request(request)
    retry_after = _check_and_bump_rate_limit(ip, license_id)
    if retry_after > 0:
        resp = JsonResponse(
            {"error": "Trop de tentatives de renouvellement. Réessayez plus tard.", "retry_after": retry_after},
            status=429,
        )
        resp["Retry-After"] = str(retry_after)
        return resp

    try:
        lic = License.objects.select_related("company").filter(license_id=license_id).first()
    except (ValueError, TypeError):
        lic = None
    if lic is None or not hmac.compare_digest(lic.renewal_secret, renewal_secret):
        return JsonResponse({"error": "Identifiants de renouvellement invalides."}, status=403)

    if lic.status in (License.Status.SUSPENDED, License.Status.CANCELLED):
        return JsonResponse(
            {"error": "Abonnement suspendu — contactez-nous", "status": lic.status},
            status=403,
        )

    now = timezone.now()
    hard_cutoff = lic.valid_until + timedelta(days=crypto.RENEWAL_HARD_CUTOFF_DAYS)
    if now > hard_cutoff:
        return JsonResponse(
            {"error": "Licence expirée au-delà du délai de grâce — contactez-nous pour réactivation.", "status": "expired"},
            status=403,
        )

    lic.issued_at = now
    lic.valid_until = now + timedelta(days=DEFAULT_VALIDITY_DAYS)
    lic.save(update_fields=["issued_at", "valid_until", "updated_at"])

    try:
        token = crypto.sign_license_payload(
            lic.to_payload(),
            renewal_secret=lic.renewal_secret,
        )
    except crypto.LicensingError as e:
        return JsonResponse({"error": str(e)}, status=500)

    return JsonResponse(token, status=200)


@require_GET
def license_status_view(_request, license_id):
    """Lightweight public diagnostic endpoint returning current License status only."""
    lic = License.objects.filter(license_id=license_id).first()
    if lic is None:
        return JsonResponse({"error": "Licence introuvable."}, status=404)
    return JsonResponse({"license_id": str(lic.license_id), "status": lic.status})
