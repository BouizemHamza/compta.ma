"""Part C: Lightweight cloud-mode license enforcement middleware.

Active ONLY when `settings.DEPLOY_MODE == "cloud"`. On our managed cloud infrastructure we
control the database directly, so no signed token verification is needed: we simply check
the company's latest `License` row (`status == "active"` and `valid_until >= now`) on
`/api/companies/<company_id>/...` requests and return HTTP 402 JSON if invalid.
"""
import re

from django.conf import settings
from django.http import JsonResponse
from django.utils import timezone

from .models import License

_COMPANY_API_RE = re.compile(
    r"^/api/companies/([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})/"
)


class CloudLicenseMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if getattr(settings, "DEPLOY_MODE", "onprem") != "cloud":
            return self.get_response(request)

        m = _COMPANY_API_RE.match(request.path_info or "")
        if not m:
            return self.get_response(request)

        company_id = m.group(1)
        now = timezone.now()
        lic = (
            License.objects.filter(company_id=company_id)
            .order_by("-valid_until")
            .first()
        )
        if lic is None:
            return JsonResponse(
                {
                    "error": "Aucune licence active pour cette société — contactez-nous.",
                    "code": "license_missing",
                },
                status=402,
            )
        if lic.status != License.Status.ACTIVE:
            return JsonResponse(
                {
                    "error": "Abonnement suspendu — contactez-nous",
                    "code": "license_inactive",
                    "status": lic.status,
                },
                status=402,
            )
        if lic.valid_until < now:
            return JsonResponse(
                {
                    "error": "Licence expirée — veuillez renouveler votre abonnement.",
                    "code": "license_expired",
                    "valid_until": lic.valid_until.isoformat(),
                },
                status=402,
            )
        return self.get_response(request)
