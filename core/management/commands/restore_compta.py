"""Verify or restore a Compta MA .tar.gz backup bundle (database + private MEDIA_ROOT)."""
from django.core.management.base import BaseCommand, CommandError

from core.backup import restore_backup, verify_backup
from ledger.errors import LedgerError


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument("archive", help="Path to the .tar.gz backup archive.")
        parser.add_argument("--verify-only", action="store_true", help="Only check manifest and SHA-256 checksums.")
        parser.add_argument("--yes", action="store_true", help="Required confirmation flag to overwrite current DB & media.")
        parser.add_argument(
            "--docker-pg-container", default="",
            help="Optional Docker container name running PostgreSQL (uses `docker exec ... pg_restore`).",
        )

    def handle(self, *args, **opts):
        archive = opts["archive"]
        try:
            if opts["verify_only"]:
                m = verify_backup(archive)
                self.stdout.write(
                    self.style.SUCCESS(
                        f"Archive VALIDE : engine={m['engine']} | created_at={m['created_at']} | "
                        f"media={len(m['media_files'])} | counts={m['counts']}"
                    )
                )
                return
            m = restore_backup(
                archive,
                force=bool(opts["yes"]),
                docker_pg_container=opts["docker_pg_container"] or None,
            )
        except LedgerError as e:
            raise CommandError(str(e))
        self.stdout.write(
            self.style.SUCCESS(
                f"Restauration OK : {archive} | engine={m['engine']} | "
                f"media={len(m['media_files'])} | counts={m['counts']}"
            )
        )
