"""Create a verified .tar.gz backup (database + private MEDIA_ROOT + SHA-256 manifest)."""
from datetime import datetime
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from core.backup import create_backup
from ledger.errors import LedgerError


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument(
            "--output", "-o", default="",
            help="Destination .tar.gz path (default: backups/compta_ma_YYYYMMDD_HHMMSS.tar.gz).",
        )
        parser.add_argument(
            "--docker-pg-container", default="",
            help="Optional Docker container name running PostgreSQL (uses `docker exec ... pg_dump`).",
        )

    def handle(self, *args, **opts):
        out = opts["output"]
        if not out:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            out = str(Path("backups") / f"compta_ma_{stamp}.tar.gz")
        try:
            manifest = create_backup(
                out,
                docker_pg_container=opts["docker_pg_container"] or None,
            )
        except LedgerError as e:
            raise CommandError(str(e))
        self.stdout.write(
            self.style.SUCCESS(
                f"Sauvegarde OK : {out} | engine={manifest['engine']} | "
                f"db_sha256={manifest['db_sha256'][:12]}... | media={len(manifest['media_files'])} | "
                f"counts={manifest['counts']}"
            )
        )
