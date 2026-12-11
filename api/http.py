"""Tiny JSON helpers (no extra dependency). CSRF is enforced by Django's middleware for every
unsafe method; the SPA sends the token in the X-CSRFToken header."""
import json
from datetime import date
from decimal import Decimal, InvalidOperation
from functools import wraps

from django.core.exceptions import ValidationError
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404

from core.models import companies_for, permissions_for
from ledger.errors import LedgerError


class ApiError(Exception):
    def __init__(self, message, status=400, field=None):
        self.message, self.status, self.field = message, status, field


def body(request):
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        raise ApiError("JSON invalide.")
    if not isinstance(data, dict):
        raise ApiError("Objet JSON attendu.")
    return data


def dec(value, what="montant"):
    if value in (None, ""):
        return Decimal("0")
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        raise ApiError(f"{what} invalide : {value!r}.")
    if not d.is_finite():
        raise ApiError(f"{what} invalide.")
    return d


def parse_date(value, what="date"):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ApiError(f"{what} invalide (format AAAA-MM-JJ).")


def api(methods=("GET",), login=True):
    """Decorator: method check, auth, error mapping. LedgerError -> 400, ApiError -> its status."""
    def deco(fn):
        @wraps(fn)
        def wrapper(request, *a, **kw):
            if request.method not in methods:
                return JsonResponse({"error": "Méthode non autorisée."}, status=405)
            if login and (not request.user.is_authenticated or not request.user.is_active):
                return JsonResponse({"error": "Non authentifié ou compte désactivé."}, status=401)
            try:
                result = fn(request, *a, **kw)
                if isinstance(result, HttpResponse):
                    return result
                return JsonResponse(result, safe=False, json_dumps_params={"ensure_ascii": False})
            except ApiError as e:
                return JsonResponse({"error": e.message, "field": e.field}, status=e.status)
            except ValidationError as e:
                return JsonResponse({"error": " ".join(e.messages)}, status=400)
            except LedgerError as e:
                return JsonResponse({"error": str(e)}, status=400)
        return wrapper
    return deco


def company_for(request, company_id, perm="read"):
    """404 when the company is not visible to the user (no existence leak), 403 when visible but the role lacks `perm`."""
    company = get_object_or_404(companies_for(request.user), pk=company_id)
    if perm not in permissions_for(request.user, company):
        raise ApiError("Droit insuffisant.", status=403)
    return company


MAX_UPLOAD = 5 * 1024 * 1024


def upload(request):
    """(filename, bytes) of the single uploaded file field 'file'."""
    f = request.FILES.get("file")
    if f is None:
        raise ApiError("Aucun fichier reçu.", field="file")
    if f.size > MAX_UPLOAD:
        raise ApiError("Fichier trop volumineux (5 Mo maximum).", field="file")
    return f.name, f.read()
