"""Cabinet-wide operational dashboard API across all accessible client companies."""
from core.cabinet_dashboard import build_cabinet_dashboard

from .http import ApiError, api, parse_date


@api(("GET",))
def cabinet_dashboard(request):
    raw_as_of = request.GET.get("as_of", "").strip()
    as_of = parse_date(raw_as_of, "Date de référence") if raw_as_of else None
    data = build_cabinet_dashboard(request.user, as_of=as_of)
    if data is None:
        raise ApiError("Droit insuffisant.", status=403)
    return data
