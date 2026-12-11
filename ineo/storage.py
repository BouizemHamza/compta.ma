"""Private file storage, content sniffing (extension + magic bytes), safe filenames, and virus-scan hook.

SECURITY GUARANTEES:
  * Files are stored under MEDIA_ROOT/<company_id>/<uuid>_<safe_name> and NEVER exposed via a static URL.
  * Downloads go exclusively through a Django view that checks company access (other company -> 404).
  * Every upload checks: size <= INEO_MAX_UPLOAD_MB, allowed extension (pdf/jpg/jpeg/png/xlsx/csv), AND magic bytes.
  * A pluggable VirusScanner hook runs before writing to disk (NoOpVirusScanner by default; override via
    settings.INEO_VIRUS_SCANNER = 'dotted.path.to.ScannerClass' or pass a scanner instance in tests)."""
import hashlib
import re
from pathlib import Path

from django.conf import settings
from django.utils.module_loading import import_string

from ledger.errors import LedgerError

ALLOWED_TYPES = {
    "pdf": "application/pdf",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv; charset=utf-8",
}

BINARY_BAD_PREFIXES = (b"MZ", b"\x7fELF", b"%PDF-", b"\x89PNG", b"\xff\xd8\xff", b"PK\x03\x04", b"GIF8")
SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class VirusScanner:
    """Interface for antivirus scanning (e.g. ClamAV). Raise LedgerError when malware is detected."""

    def scan(self, filename: str, data: bytes) -> None:  # pragma: no cover - interface
        raise NotImplementedError


class NoOpVirusScanner(VirusScanner):
    """Default no-op scanner (development / deployments without ClamAV)."""

    def scan(self, filename: str, data: bytes) -> None:
        return None


def get_virus_scanner() -> VirusScanner:
    path = getattr(settings, "INEO_VIRUS_SCANNER", "")
    if path:
        return import_string(path)()
    return NoOpVirusScanner()


def max_upload_bytes() -> int:
    mb = getattr(settings, "INEO_MAX_UPLOAD_MB", 10)
    return int(mb) * 1024 * 1024


def safe_filename(name: str) -> str:
    base = Path(str(name or "document")).name
    cleaned = SAFE_NAME_RE.sub("_", base).strip("._")
    if not cleaned:
        cleaned = "document"
    return cleaned[:120]


def sniff_and_validate(filename: str, data: bytes) -> tuple[str, str]:
    """Validate size, extension, AND magic bytes. Returns (ext, content_type) or raises LedgerError."""
    if not data:
        raise LedgerError("Le fichier est vide.")
    limit = max_upload_bytes()
    if len(data) > limit:
        raise LedgerError(f"Fichier trop volumineux ({limit // (1024 * 1024)} Mo maximum).")
    ext = Path(str(filename or "")).suffix.lower().lstrip(".")
    if ext not in ALLOWED_TYPES:
        raise LedgerError(f"Type de fichier non autorisé « .{ext or '?'} » (autorisés : pdf, jpg, png, xlsx, csv).")

    head = data[:16]
    if ext == "pdf":
        if not head.startswith(b"%PDF-"):
            raise LedgerError("Le contenu du fichier ne correspond pas à un PDF valide (signature magique invalide).")
    elif ext in ("jpg", "jpeg"):
        if not head.startswith(b"\xff\xd8\xff"):
            raise LedgerError("Le contenu du fichier ne correspond pas à une image JPEG valide.")
    elif ext == "png":
        if not head.startswith(b"\x89PNG\r\n\x1a\n"):
            raise LedgerError("Le contenu du fichier ne correspond pas à une image PNG valide.")
    elif ext == "xlsx":
        if not head.startswith(b"PK\x03\x04"):
            raise LedgerError("Le contenu du fichier ne correspond pas à un classeur Excel (.xlsx) valide.")
    elif ext == "csv":
        if b"\x00" in data[:4096] or any(head.startswith(sig) for sig in BINARY_BAD_PREFIXES):
            raise LedgerError("Le fichier CSV contient des données binaires non autorisées.")
        decoded = False
        for enc in ("utf-8-sig", "cp1252"):
            try:
                data[:8192].decode(enc)
                decoded = True
                break
            except UnicodeDecodeError:
                continue
        if not decoded:
            raise LedgerError("Encodage CSV illisible (utilisez UTF-8).")
    return ext, ALLOWED_TYPES[ext]


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def store_private_file(company_id, doc_id, filename: str, data: bytes) -> str:
    """Save file under MEDIA_ROOT/<company_id>/<doc_id>_<safe_name>. Returns relative stored_path."""
    root = Path(settings.MEDIA_ROOT).resolve()
    rel = Path(str(company_id)) / f"{doc_id}_{safe_filename(filename)}"
    target = (root / rel).resolve()
    if not target.is_relative_to(root):
        raise LedgerError("Chemin de stockage invalide.")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return rel.as_posix()


def read_private_file(stored_path: str) -> bytes:
    root = Path(settings.MEDIA_ROOT).resolve()
    target = (root / stored_path).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        raise LedgerError("Fichier introuvable sur le serveur.")
    return target.read_bytes()


def delete_private_file(stored_path: str) -> None:
    root = Path(settings.MEDIA_ROOT).resolve()
    target = (root / stored_path).resolve()
    if target.is_relative_to(root) and target.is_file():
        target.unlink(missing_ok=True)
