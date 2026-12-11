"""Seed a company with default journals, starter accounts and TVA codes.

IMPORTANT: ledger/data/cgnc_starter.csv is a tiny STARTER list (accounts not yet confirmed by the expert). The full official CGNC chart
(normal + simplified model) must be supplied and validated by the expert-comptable, then loaded
with --accounts-file (same CSV format)."""
import csv
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import Company
from ledger.models import Account, Journal, LedgerSettings, TaxCode

DEFAULT = Path(__file__).resolve().parents[2] / "data" / "cgnc_starter.csv"
JOURNALS = [("ACH", "Achats", "ACHATS", None), ("VEN", "Ventes", "VENTES", None),
            ("BQ1", "Banque 1", "BANQUE", "5141"), ("CAI", "Caisse", "CAISSE", "5161"),
            ("PAI", "Paie", "PAIE", None), ("OD", "Opérations diverses", "OD", None),
            ("AN", "À-nouveaux", "AN", None)]
TVA = [("TVA20", "TVA 20%", "20", "COLLECTEE", "4455"), ("TVA14", "TVA 14%", "14", "COLLECTEE", "4455"),
       ("TVA10", "TVA 10%", "10", "COLLECTEE", "4455"), ("TVA7", "TVA 7%", "7", "COLLECTEE", "4455"),
       ("DED20", "TVA déductible 20% charges", "20", "DEDUCTIBLE_CHARGES", "34552"),
       ("DED14", "TVA déductible 14% charges", "14", "DEDUCTIBLE_CHARGES", "34552"),
       ("DED10", "TVA déductible 10% charges", "10", "DEDUCTIBLE_CHARGES", "34552"),
       ("DED7", "TVA déductible 7% charges", "7", "DEDUCTIBLE_CHARGES", "34552"),
       ("IMM20", "TVA déductible 20% immobilisations", "20", "DEDUCTIBLE_IMMOS", "34551")]


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument("ice", help="ICE of the company to initialise")
        parser.add_argument("--accounts-file", default=str(DEFAULT))

    @transaction.atomic
    def handle(self, *args, ice, accounts_file, **opts):
        try:
            company = Company.objects.get(ice=ice)
        except Company.DoesNotExist:
            raise CommandError(f"Aucune société avec l'ICE {ice}")
        with open(accounts_file, encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                Account.objects.update_or_create(
                    company=company, code=row["code"],
                    defaults={"label": row["label"], "account_type": row["type"],
                              "is_reconcilable": row["reconcilable"] == "1"})
        for code, name, jtype, counter in JOURNALS:
            acc = Account.objects.filter(company=company, code=counter).first() if counter else None
            Journal.objects.get_or_create(company=company, code=code,
                                          defaults={"name": name, "journal_type": jtype, "counterpart_account": acc})
        for code, label, rate, kind, acc_code in TVA:
            TaxCode.objects.get_or_create(
                company=company, code=code,
                defaults={"label": label, "rate": rate, "kind": kind,
                          "account": Account.objects.filter(company=company, code=acc_code).first()})
        cfg, _ = LedgerSettings.objects.get_or_create(company=company)
        if cfg.result_profit_account is None:
            cfg.result_profit_account = Account.objects.filter(company=company, code="1191").first()
        if cfg.result_loss_account is None:
            cfg.result_loss_account = Account.objects.filter(company=company, code="1199").first()
        cfg.save()
        from tva.models import TvaSettings
        tcfg, _ = TvaSettings.objects.get_or_create(company=company)
        if tcfg.account_due is None:
            tcfg.account_due = Account.objects.filter(company=company, code="4456").first()
        if tcfg.account_credit is None:
            tcfg.account_credit = Account.objects.filter(company=company, code="3456").first()
        tcfg.save()
        self.stdout.write(self.style.SUCCESS(f"Société {company} initialisée."))
