"""Full database + private MEDIA_ROOT backup, verification, and restore engine.

Supports:
- SQLite: consistent online backup via sqlite3.Connection.backup()
- PostgreSQL: native pg_dump -Fc / pg_restore --clean --if-exists (local binary or Docker container)
- Private INEO files under MEDIA_ROOT with per-file SHA-256 checksums and tar path-traversal protection.

Every archive is a self-contained .tar.gz with manifest.json + db dump + media/.
Restore ALWAYS verifies all SHA-256 checksums before touching the database or media directory."""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
from urllib.parse import urlparse

from django.conf import settings
from django.db import connection, connections
from django.utils import timezone

from core.models import AuditLog, Company
from ineo.models import Document
from ledger.errors import LedgerError
from ledger.models import Entry, EntryLine
from payroll.models import Payslip

FORMAT_VERSION = 1


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _db_engine_kind(db_cfg: dict | None = None) -> str:
    cfg = db_cfg or settings.DATABASES["default"]
    eng = cfg.get("ENGINE", "")
    if "sqlite3" in eng:
        return "sqlite"
    if "postgresql" in eng or "postgis" in eng:
        return "postgresql"
    raise LedgerError(f"Moteur de base de données non supporté pour la sauvegarde : {eng}")


def _db_counts() -> dict:
    return {
        "companies": Company.objects.count(),
        "entries": Entry.objects.count(),
        "entry_lines": EntryLine.objects.count(),
        "documents": Document.objects.count(),
        "payslips": Payslip.objects.count(),
        "audit_logs": AuditLog.objects.count(),
    }


def backup_status_summary() -> dict:
    media_root = Path(settings.MEDIA_ROOT)
    media_count = 0
    media_bytes = 0
    if media_root.is_dir():
        for p in media_root.rglob("*"):
            if p.is_file():
                media_count += 1
                media_bytes += p.stat().st_size
    last_backups = [
        {"at": a.at.isoformat(), "user": a.user.email if a.user_id else "", "after": a.after}
        for a in AuditLog.objects.filter(action="BACKUP_DOWNLOAD").select_related("user").order_by("-at")[:10]
    ]
    return {
        "engine": _db_engine_kind(),
        "counts": _db_counts(),
        "media_files": media_count,
        "media_bytes": media_bytes,
        "last_backups": last_backups,
    }


def _dump_sqlite(source_path: Path, dest_path: Path):
    if not source_path.is_file():
        raise LedgerError(f"Fichier SQLite introuvable : {source_path}")
    src = sqlite3.connect(str(source_path))
    dst = sqlite3.connect(str(dest_path))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def _pg_env(cfg: dict) -> dict:
    env = os.environ.copy()
    if cfg.get("PASSWORD"):
        env["PGPASSWORD"] = str(cfg["PASSWORD"])
    return env


def _dump_postgres(cfg: dict, dest_path: Path, docker_container: str | None = None):
    db_name = str(cfg.get("NAME") or "")
    user = str(cfg.get("USER") or "postgres")
    host = str(cfg.get("HOST") or "127.0.0.1")
    port = str(cfg.get("PORT") or "5432")
    if not db_name:
        raise LedgerError("Nom de base PostgreSQL manquant.")

    if docker_container:
        cmd = ["docker", "exec", "-i", docker_container, "pg_dump", "-U", user, "-Fc", db_name]
        env = os.environ.copy()
    else:
        pg_dump = os.environ.get("PG_DUMP_BIN") or shutil.which("pg_dump")
        if not pg_dump:
            raise LedgerError("pg_dump introuvable dans PATH (définissez PG_DUMP_BIN ou utilisez --docker-pg-container).")
        cmd = [pg_dump, "-h", host, "-p", port, "-U", user, "-Fc", db_name]
        env = _pg_env(cfg)

    with open(dest_path, "wb") as out:
        proc = subprocess.run(cmd, stdout=out, stderr=subprocess.PIPE, env=env)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise LedgerError(f"Échec pg_dump ({proc.returncode}) : {err}")


def _restore_postgres(cfg: dict, dump_path: Path, docker_container: str | None = None):
    db_name = str(cfg.get("NAME") or "")
    user = str(cfg.get("USER") or "postgres")
    host = str(cfg.get("HOST") or "127.0.0.1")
    port = str(cfg.get("PORT") or "5432")
    if not db_name:
        raise LedgerError("Nom de base PostgreSQL manquant.")

    connections.close_all()
    if docker_container:
        cmd = [
            "docker", "exec", "-i", docker_container,
            "pg_restore", "-U", user, "-d", db_name,
            "--clean", "--if-exists", "--no-owner", "--no-privileges",
        ]
        env = os.environ.copy()
    else:
        pg_restore = os.environ.get("PG_RESTORE_BIN") or shutil.which("pg_restore")
        if not pg_restore:
            raise LedgerError("pg_restore introuvable dans PATH (définissez PG_RESTORE_BIN ou utilisez --docker-pg-container).")
        cmd = [
            pg_restore, "-h", host, "-p", port, "-U", user, "-d", db_name,
            "--clean", "--if-exists", "--no-owner", "--no-privileges",
        ]
        env = _pg_env(cfg)

    with open(dump_path, "rb") as inp:
        proc = subprocess.run(cmd, stdin=inp, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise LedgerError(f"Échec pg_restore ({proc.returncode}) : {err}")


def create_backup(
    output_path: str | Path,
    *,
    db_cfg: dict | None = None,
    media_root: str | Path | None = None,
    docker_pg_container: str | None = None,
    counts: dict | None = None,
) -> dict:
    """Create a verified .tar.gz backup containing manifest.json, database dump, and private media files."""
    cfg = db_cfg or settings.DATABASES["default"]
    engine = _db_engine_kind(cfg)
    mroot = Path(media_root if media_root is not None else settings.MEDIA_ROOT)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        if engine == "sqlite":
            src_name = str(cfg.get("NAME") or "")
            if src_name == ":memory:" or src_name.startswith("file:memorydb"):
                raise LedgerError("Impossible de sauvegarder une base SQLite en mémoire.")
            db_rel = "db/database.sqlite3"
            db_tmp = tmp_dir / "database.sqlite3"
            _dump_sqlite(Path(src_name), db_tmp)
            db_format = "sqlite3"
        else:
            db_rel = "db/database.dump"
            db_tmp = tmp_dir / "database.dump"
            _dump_postgres(cfg, db_tmp, docker_container=docker_pg_container)
            db_format = "pg_custom"

        db_sha = _sha256_file(db_tmp)
        db_size = db_tmp.stat().st_size

        media_entries = []
        media_files_abs = []
        if mroot.is_dir():
            for p in sorted(mroot.rglob("*")):
                if p.is_file():
                    rel = p.relative_to(mroot).as_posix()
                    media_entries.append({"path": rel, "size": p.stat().st_size, "sha256": _sha256_file(p)})
                    media_files_abs.append((rel, p))

        manifest = {
            "format_version": FORMAT_VERSION,
            "app": "compta-ma",
            "created_at": timezone.now().isoformat(),
            "engine": engine,
            "db_format": db_format,
            "db_file": db_rel,
            "db_size": db_size,
            "db_sha256": db_sha,
            "media_files": media_entries,
            "counts": counts if counts is not None else _db_counts(),
        }
        manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")

        tmp_archive = out.with_suffix(out.suffix + ".part")
        try:
            with tarfile.open(tmp_archive, "w:gz") as tf:
                info = tarfile.TarInfo("manifest.json")
                info.size = len(manifest_bytes)
                tf.addfile(info, io.BytesIO(manifest_bytes))
                tf.add(db_tmp, arcname=db_rel)
                for rel, abs_p in media_files_abs:
                    tf.add(abs_p, arcname=f"media/{rel}")
            os.replace(tmp_archive, out)
        finally:
            if tmp_archive.exists():
                tmp_archive.unlink(missing_ok=True)

    return manifest


def _safe_member_name(name: str) -> str:
    norm = name.replace("\\", "/")
    if norm.startswith("/") or ".." in norm.split("/"):
        raise LedgerError(f"Chemin interdit dans l'archive : {name!r}.")
    return norm


def verify_backup(archive_path: str | Path) -> dict:
    """Validate archive structure, tar member safety, and ALL SHA-256 checksums (DB + every media file)."""
    path = Path(archive_path)
    if not path.is_file():
        raise LedgerError(f"Archive introuvable : {path}")
    try:
        tf = tarfile.open(path, "r:gz")
    except (tarfile.TarError, OSError) as e:
        raise LedgerError(f"Archive .tar.gz invalide : {e}")

    with tf:
        members = {}
        for m in tf.getmembers():
            safe = _safe_member_name(m.name)
            if m.issym() or m.islnk():
                raise LedgerError(f"Lien symbolique interdit dans l'archive : {safe!r}.")
            if m.isfile():
                members[safe] = m

        if "manifest.json" not in members:
            raise LedgerError("manifest.json manquant dans l'archive.")
        try:
            manifest = json.loads(tf.extractfile(members["manifest.json"]).read().decode("utf-8"))
        except Exception as e:
            raise LedgerError(f"manifest.json illisible : {e}")

        if manifest.get("app") != "compta-ma" or manifest.get("format_version") != FORMAT_VERSION:
            raise LedgerError("Format de sauvegarde non reconnu.")

        db_file = manifest.get("db_file")
        if db_file not in members:
            raise LedgerError(f"Fichier base de données manquant dans l'archive : {db_file!r}.")
        db_bytes = tf.extractfile(members[db_file]).read()
        actual_db_sha = _sha256_bytes(db_bytes)
        if actual_db_sha != manifest.get("db_sha256"):
            raise LedgerError("Échec de vérification SHA-256 de la base de données (archive corrompue ou altérée).")

        for mf in manifest.get("media_files", []):
            arc = f"media/{_safe_member_name(mf['path'])}"
            if arc not in members:
                raise LedgerError(f"Fichier média manquant dans l'archive : {mf['path']!r}.")
            raw = tf.extractfile(members[arc]).read()
            if _sha256_bytes(raw) != mf.get("sha256"):
                raise LedgerError(f"Échec de vérification SHA-256 du fichier média : {mf['path']!r}.")

    return manifest


def restore_backup(
    archive_path: str | Path,
    *,
    force: bool = False,
    db_cfg: dict | None = None,
    media_root: str | Path | None = None,
    docker_pg_container: str | None = None,
) -> dict:
    """Verify and restore database + private MEDIA_ROOT from a .tar.gz backup bundle."""
    if not force:
        raise LedgerError("Restauration refusée sans confirmation explicite (force=True / --yes).")

    manifest = verify_backup(archive_path)
    cfg = db_cfg or settings.DATABASES["default"]
    target_engine = _db_engine_kind(cfg)
    if manifest["engine"] != target_engine:
        raise LedgerError(
            f"Moteur incompatible : la sauvegarde est '{manifest['engine']}' mais la cible est '{target_engine}'."
        )

    mroot = Path(media_root if media_root is not None else settings.MEDIA_ROOT)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        with tarfile.open(archive_path, "r:gz") as tf:
            db_member = tf.getmember(manifest["db_file"])
            db_extracted = tmp_dir / Path(manifest["db_file"]).name
            with open(db_extracted, "wb") as fh:
                shutil.copyfileobj(tf.extractfile(db_member), fh)

            # 1. Restore database
            if target_engine == "sqlite":
                dest_db = Path(str(cfg["NAME"]))
                dest_db.parent.mkdir(parents=True, exist_ok=True)
                connections.close_all()
                part_db = dest_db.with_suffix(dest_db.suffix + ".restore")
                shutil.copy2(db_extracted, part_db)
                os.replace(part_db, dest_db)
                # Remove stale WAL/SHM files if present
                for suf in ("-wal", "-shm"):
                    p = Path(str(dest_db) + suf)
                    if p.exists():
                        p.unlink(missing_ok=True)
            else:
                _restore_postgres(cfg, db_extracted, docker_container=docker_pg_container)

            # 2. Restore private MEDIA_ROOT cleanly
            mroot.mkdir(parents=True, exist_ok=True)
            for child in list(mroot.iterdir()):
                if child.is_dir():
                    shutil.rmtree(child)
                else:
                    child.unlink()
            for mf in manifest.get("media_files", []):
                rel = _safe_member_name(mf["path"])
                dest = (mroot / rel).resolve()
                if not str(dest).startswith(str(mroot.resolve())):
                    raise LedgerError(f"Chemin média hors MEDIA_ROOT : {rel!r}.")
                dest.parent.mkdir(parents=True, exist_ok=True)
                m_obj = tf.getmember(f"media/{rel}")
                with open(dest, "wb") as fh:
                    shutil.copyfileobj(tf.extractfile(m_obj), fh)

    return manifest
