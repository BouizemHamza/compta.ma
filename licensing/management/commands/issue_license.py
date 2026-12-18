"""Issue a signed Ed25519 license token and create the matching License DB row.

Run on our managed cloud deployment when a customer signs up or upgrades (requires
`LICENSING_PRIVATE_KEY_PATH` pointing to the Ed25519 private signing key).
"""
import json
from datetime import timedelta
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core.models import Company
from licensing import crypto
from licensing.models import DEFAULT_MODULES, DEFAULT_VALIDITY_DAYS, License


class Command(BaseCommand):
    help = "Émet une licence signée (Ed25519) et crée l'enregistrement License en base."

    def add_arguments(self, parser):
        parser.add_argument(
            "--company",
            required=True,
            help="ICE, UUID, ou raison sociale exacte de la société.",
        )
        parser.add_argument(
            "--plan",
            default="placeholder_pro",
            help="Identifiant du plan (PLACEHOLDER : placeholder_starter, placeholder_pro, placeholder_enterprise).",
        )
        parser.add_argument(
            "--modules",
            default=",".join(DEFAULT_MODULES),
            help="Liste des modules séparés par virgule (ex. core,tva,statements,payroll,ineo).",
        )
        parser.add_argument(
            "--max-users",
            type=int,
            default=5,
            help="Nombre maximal indicatif d'utilisateurs (informatif en v1).",
        )
        parser.add_argument(
            "--days",
            type=int,
            default=DEFAULT_VALIDITY_DAYS,
            help=f"Durée de validité initiale en jours (défaut : {DEFAULT_VALIDITY_DAYS}).",
        )
        parser.add_argument(
            "--renewal-url",
            default="",
            help="URL HTTPS optionnelle de renouvellement embarquée dans l'enveloppe.",
        )
        parser.add_argument(
            "--private-key",
            default="",
            help="Chemin optionnel vers la clé privée (par défaut : LICENSING_PRIVATE_KEY_PATH).",
        )
        parser.add_argument(
            "--output",
            default="",
            help="Chemin de fichier optionnel où écrire le jeton JSON signé (sinon imprimé sur stdout).",
        )

    def _find_company(self, ref: str) -> Company:
        ref = ref.strip()
        qs = Company.objects.filter(ice=ref)
        if not qs.exists():
            try:
                qs = Company.objects.filter(pk=ref)
            except (ValueError, TypeError, ValidationError):
                qs = Company.objects.none()
        if not qs.exists():
            qs = Company.objects.filter(name=ref)
        company = qs.first()
        if company is None:
            raise CommandError(f"Société introuvable : « {ref} » (fournissez son ICE, UUID ou nom exact).")
        return company

    def handle(self, *args, **options):
        company = self._find_company(options["company"])
        modules = [m.strip() for m in str(options["modules"]).split(",") if m.strip()]
        max_users = max(1, int(options["max_users"]))
        days = int(options["days"])
        now = timezone.now()

        lic = License.objects.create(
            company=company,
            plan=str(options["plan"]).strip()[:40],
            modules=modules,
            max_users=max_users,
            issued_at=now,
            valid_until=now + timedelta(days=days),
            status=License.Status.ACTIVE,
        )
        try:
            token = crypto.sign_license_payload(
                lic.to_payload(),
                private_key_path=options["private_key"] or None,
                renewal_secret=lic.renewal_secret,
                renewal_url=options["renewal_url"].strip() or None,
            )
        except crypto.LicensingError as e:
            lic.delete()
            raise CommandError(str(e))

        rendered = json.dumps(token, indent=2, ensure_ascii=False)
        if options["output"]:
            out_path = Path(options["output"]).expanduser().resolve()
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(rendered + "\n", encoding="utf-8")
            self.stderr.write(self.style.SUCCESS(f"Licence {lic.license_id} écrite dans : {out_path}"))
        else:
            self.stdout.write(rendered)
