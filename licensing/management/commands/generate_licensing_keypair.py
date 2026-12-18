"""Generate an Ed25519 keypair for Compta.ma license signing.

Writes the PRIVATE key PEM to the path specified by `LICENSING_PRIVATE_KEY_PATH` (or `--output`)
with 0600 permissions, NEVER inside the repository. Prints the Base64 PUBLIC key to embed in
`licensing/crypto.py` and `desktop/src-tauri/src/license.rs`.
"""
import os
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from licensing.crypto import LicensingError, generate_keypair_files


class Command(BaseCommand):
    help = "Génère une paire de clés Ed25519 pour signer les licences Compta.ma."

    def add_arguments(self, parser):
        parser.add_argument(
            "--output",
            default="",
            help="Chemin de sortie de la clé privée PEM (par défaut : variable d'environnement LICENSING_PRIVATE_KEY_PATH).",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Écrase la clé privée existante si présente.",
        )

    def handle(self, *args, **options):
        target = (options["output"] or os.environ.get("LICENSING_PRIVATE_KEY_PATH", "")).strip()
        if not target:
            raise CommandError(
                "Définissez la variable d'environnement LICENSING_PRIVATE_KEY_PATH "
                "(ou passez --output /chemin/hors/repo/licensing_private.pem). "
                "Ne stockez JAMAIS la clé privée dans le dépôt Git."
            )
        try:
            priv_path, pub_b64 = generate_keypair_files(Path(target), force=bool(options["force"]))
        except LicensingError as e:
            raise CommandError(str(e))

        self.stdout.write(self.style.SUCCESS(f"Clé privée Ed25519 écrite dans : {priv_path}"))
        self.stdout.write(f"LICENSING_PUBLIC_KEY_B64={pub_b64}")
        self.stdout.write("")
        self.stdout.write("Mettez à jour la clé publique embarquée dans :")
        self.stdout.write(f'  1. licensing/crypto.py            -> EMBEDDED_PUBLIC_KEY_B64 = "{pub_b64}"')
        self.stdout.write(f'  2. desktop/src-tauri/src/license.rs -> pub const EMBEDDED_PUBLIC_KEY_B64: &str = "{pub_b64}";')
