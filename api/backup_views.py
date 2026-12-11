"""Admin backup download & archive verification API (cabinet SUPER_ADMIN / superuser with 'manage_users')."""
from datetime import datetime
from pathlib import Path
import tempfile

from django.http import HttpResponse

from core import audit, backup as bk, user_admin
from .http import ApiError, api, company_for


def _require_backup_admin(request, company_id):
    c = company_for(request, company_id, "manage_users")
    if not user_admin.can_manage_cabinet(request.user, c):
        raise ApiError("Seul un administrateur du cabinet peut gérer les sauvegardes.", status=403)
    return c


@api(("GET",))
def backup_status(request, company_id):
    _require_backup_admin(request, company_id)
    return bk.backup_status_summary()


@api(("POST",))
def backup_download(request, company_id):
    c = _require_backup_admin(request, company_id)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"compta_ma_backup_{stamp}.tar.gz"
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / filename
        manifest = bk.create_backup(out)
        raw = out.read_bytes()
    audit.log(
        "BACKUP_DOWNLOAD",
        c,
        after={"filename": filename, "engine": manifest["engine"], "db_sha256": manifest["db_sha256"],
               "media_files": len(manifest["media_files"]), "counts": manifest["counts"]},
        company=c,
    )
    resp = HttpResponse(raw, content_type="application/gzip")
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    resp["X-Backup-SHA256"] = manifest["db_sha256"]
    return resp


@api(("POST",))
def backup_verify(request, company_id):
    _require_backup_admin(request, company_id)
    f = request.FILES.get("file")
    if f is None:
        raise ApiError("Aucun fichier d'archive reçu.", field="file")
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "upload.tar.gz"
        with open(p, "wb") as fh:
            for chunk in f.chunks():
                fh.write(chunk)
        manifest = bk.verify_backup(p)
    return {"valid": True, "manifest": manifest}
