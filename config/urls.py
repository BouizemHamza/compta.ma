from django.contrib import admin
from django.http import JsonResponse
from django.conf import settings
from django.http import HttpResponse, HttpResponseNotFound
from django.urls import include, path, re_path
from django.views.decorators.cache import never_cache


def health(_request):
    return JsonResponse({"status": "ok"})


@never_cache
def spa(_request, *_a, **_kw):
    index = settings.FRONTEND_DIST / "index.html"
    if not index.is_file():
        return HttpResponseNotFound("Interface non construite : exécutez `npm install && npm run build` dans le dossier frontend.")
    return HttpResponse(index.read_text(encoding="utf-8"), content_type="text/html; charset=utf-8")


urlpatterns = [
    path("admin/", admin.site.urls),
    path("health/", health),
    path("api/", include("api.urls")),
    re_path(r"^(?!api/|admin/|static/|health/|assets/).*$", spa),
]
