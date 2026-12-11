"""DEMO DATA ONLY. Creates a demo cabinet, company, users and ~30 entries so the interface can be tried.
Safe to run twice (idempotent). Never run on a real database: the company is clearly named DEMO."""
from datetime import date, timedelta
from decimal import Decimal as D

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import Cabinet, CabinetMembership, Company, CompanyMembership, Role, User
from ledger.models import Entry, FiscalYear, Journal, TaxCode
from ledger import bank
from ledger.services import letter_lines
from tva.models import TvaOnlyInvoice
from ledger.master import create_account, create_third_party
from ledger.models import Account, LedgerSettings, ThirdParty
from ledger.services import create_entry

PASSWORD = "demo-password-123"
DEMO_ICE = "000000000000019"


class Command(BaseCommand):
    help = __doc__

    @transaction.atomic
    def handle(self, *args, **opts):
        year = date.today().year
        cab, _ = Cabinet.objects.get_or_create(name="Cabinet DEMO", defaults={"contact_email": "demo@example.ma"})
        co, created = Company.objects.get_or_create(ice=DEMO_ICE, defaults=dict(
            name="DEMO SARL (données fictives)", legal_form="SARL", identifiant_fiscal="00000000",
            registre_commerce="RC DEMO", address="1 rue de la Démo", city="Casablanca", cabinet=cab))
        if created:
            call_command("init_company_ledger", co.ice, verbosity=0)
        fy, _ = FiscalYear.objects.get_or_create(company=co, start_date=date(year, 1, 1), end_date=date(year, 12, 31))
        users = {}
        for email, role, via_cabinet in (("admin@demo.ma", Role.SUPER_ADMIN, True),
                                         ("expert@demo.ma", Role.EXPERT_COMPTABLE, True),
                                         ("collab@demo.ma", Role.COLLABORATEUR, True),
                                         ("client@demo.ma", Role.AUDITEUR, False),
                                         ("portail@demo.ma", Role.CLIENT_USER, False)):
            u, new = User.objects.get_or_create(email=email)
            if new:
                u.set_password(PASSWORD)
                u.save()
            users[email] = u
            if via_cabinet:
                CabinetMembership.objects.get_or_create(user=u, cabinet=cab, defaults={"role": role})
            else:
                CompanyMembership.objects.get_or_create(user=u, company=co, defaults={"role": role})
        expert = users["expert@demo.ma"]

        for kind, name, ice in (("CLIENT", "Atlas Distribution SARL", "001111111000011"), ("CLIENT", "Maroc Négoce SA", "001111111000022"),
                                ("FOURNISSEUR", "Casa Fournitures SARL", "002222222000033"), ("FOURNISSEUR", "Rabat Services SA", "002222222000044")):
            if not ThirdParty.objects.filter(company=co, kind=kind, name=name).exists():
                create_third_party(co, kind, name, ice=ice)
        j = {x.code: x for x in Journal.objects.filter(company=co)}
        tc = {x.code: x for x in TaxCode.objects.filter(company=co)}
        n = 0

        def post(code, d, text, lines, ref):
            nonlocal n
            n += 1
            return create_entry(co, j[code], d, text, lines, source_module="IMPORT", source_ref=f"DEMO-{year}-{n}",
                                document_ref=ref, validate=True, user=expert)

        # capital then bank
        post("BQ1", date(year, 1, 2), "Libération du capital",
             [{"account": "5141", "debit": D("100000.00")}, {"account": "1111", "credit": D("100000.00")}], "CAP-1")
        for m in range(1, 7):
            d = date(year, m, 10)
            ht = D(8000 + 500 * m)
            tva = (ht * D("0.20")).quantize(D("0.01"))
            post("ACH", d, f"Achat marchandises {m:02d}/{year}", [
                {"account": "6111", "debit": ht, "tax_code": tc["DED20"]}, {"account": "34552", "debit": tva},
                {"account": "4411", "credit": ht + tva, "due_date": d + timedelta(days=60)}], f"FA-{m:03d}")
            ht = D(15000 + 1200 * m)
            tva = (ht * D("0.20")).quantize(D("0.01"))
            post("VEN", date(year, m, 20), f"Vente marchandises {m:02d}/{year}", [
                {"account": "3421", "debit": ht + tva, "due_date": date(year, m, 20) + timedelta(days=60)},
                {"account": "7111", "credit": ht, "tax_code": tc["TVA20"]}, {"account": "4455", "credit": tva}], f"FV-{m:03d}")
            post("BQ1", date(year, m, 25), f"Encaissement client {m:02d}/{year}", [
                {"account": "5141", "debit": D("10000.00")}, {"account": "3421", "credit": D("10000.00")}], f"RB-{m:03d}")
            post("OD", date(year, m, 28), f"Salaires {m:02d}/{year}", [
                {"account": "6171", "debit": D("6000.00")}, {"account": "4432", "credit": D("6000.00")}], f"SAL-{m:02d}")
        # --- step 4: lettrage and bank reconciliation examples
        for code, label in (("7588", "PLACEHOLDER - gain de lettrage (à confirmer par l'expert)"),
                            ("6588", "PLACEHOLDER - perte de lettrage (à confirmer par l'expert)")):
            if not Account.objects.filter(company=co, code=code).exists():
                create_account(co, code, label)
        st, _ = LedgerSettings.objects.get_or_create(company=co)
        if st.lettering_tolerance == 0:
            st.lettering_tolerance = D("2.00")
            st.lettering_gain_account = Account.objects.get(company=co, code="7588")
            st.lettering_loss_account = Account.objects.get(company=co, code="6588")
            st.save()
        for k, (inv_day, pay_day, pay) in enumerate(((1, 5, "1000.00"), (2, 6, "998.50")), start=1):
            ref = f"FV-D{k}"
            post("VEN", date(year, 3, inv_day), f"Vente démo lettrage {k}", [
                {"account": "3421", "debit": D("1000.00")}, {"account": "7111", "credit": D("1000.00")}], ref)
            post("BQ1", date(year, 3, pay_day), f"Règlement démo lettrage {k}", [
                {"account": "5141", "debit": D(pay)}, {"account": "3421", "credit": D(pay)}], ref if k == 1 else f"RB-D{k}")
        if not bank.BankAccountConfig.objects.filter(company=co).exists():
            bank.save_config(co, account_code="5141", journal_code="BQ1", bank_name="Banque DÉMO", mapping={
                "date": "Date", "label": "Libellé", "reference": "Référence", "debit": "Débit", "credit": "Crédit",
                "date_format": "%d/%m/%Y"})
        # --- step 5: fixed assets (PLACEHOLDER accounts and durations: to be confirmed by the expert)
        from assets import services as asset_svc
        from assets.models import Asset
        for code, label in (("2332", "PLACEHOLDER - matériel (à confirmer par l'expert)"), ("2833", "PLACEHOLDER - amortissements du matériel"),
                            ("6193", "PLACEHOLDER - dotations d'exploitation"), ("6513", "PLACEHOLDER - VNA des immobilisations cédées"),
                            ("7513", "PLACEHOLDER - produits des cessions"), ("3481", "PLACEHOLDER - créances sur cessions")):
            if not Account.objects.filter(company=co, code=code).exists():
                create_account(co, code, label)
        if not Asset.objects.filter(company=co).exists():
            fam = asset_svc.save_family(co, code="MAT", label="Matériel (démo)", default_duration_years=5, asset_account="2332",
                                        depreciation_account="2833", expense_account="6193", valid_from=date(year - 5, 1, 1),
                                        fields={"asset_account", "depreciation_account", "expense_account", "default_duration_years"})
            asset_svc.update_settings(co, proceeds="7513", nbv="6513", receivable="3481",
                                      fields={"disposal_proceeds_account", "disposal_nbv_account", "disposal_receivable_account"})
            e = create_entry(co, j["ACH"], date(year, 2, 10), "Achat matériel informatique (démo)",
                             [{"account": "2332", "debit": D("60000.00")}, {"account": "4411", "credit": D("60000.00")}],
                             source_module="IMPORT", source_ref=f"DEMO-{year}-asset-1", document_ref="FA-IMMO-1", validate=True, user=expert)
            asset_svc.create_asset(co, code="IMMO-001", label="Serveur et postes (démo)", family=fam, acquisition_date=date(year, 2, 10),
                                   in_service_date=date(year, 2, 10), acquisition_value=D("60000.00"), purchase_line=e.lines.get(account__code="2332"),
                                   user=expert)
        # --- step 6: TVA (régime encaissement par défaut). Facture de janvier réglée en deux fois (janvier + février)
        # pour illustrer le prorata temporis, et une facture TVA-seule sur une société annexe.
        from tva import services as tva_svc
        jan_inv_ref = f"TVA-DEMO-{year}"
        if not Entry.objects.filter(company=co, document_ref=jan_inv_ref).exists():
            inv = post("VEN", date(year, 1, 5), "Vente démo TVA (réglée en 2 fois)", [
                {"account": "3421", "debit": D("12000.00")},
                {"account": "7111", "credit": D("10000.00"), "tax_code": tc["TVA20"]},
                {"account": "4455", "credit": D("2000.00")}], jan_inv_ref)
            p1 = post("BQ1", date(year, 1, 25), "Règlement partiel (1/2)",
                      [{"account": "5141", "debit": D("7000.00")}, {"account": "3421", "credit": D("7000.00")}], "TVA-DEMO-P1")
            p2 = post("BQ1", date(year, 2, 5), "Règlement partiel (2/2)",
                      [{"account": "5141", "debit": D("5000.00")}, {"account": "3421", "credit": D("5000.00")}], "TVA-DEMO-P2")
            letter_lines([inv.lines.get(account__code="3421"), p1.lines.get(account__code="3421"),
                         p2.lines.get(account__code="3421")], user=expert)
        if not TvaOnlyInvoice.objects.filter(company=co, number="TVA-SEULE-1").exists():
            tva_svc.save_invoice(co, kind="VENTE", third_party_name="Client sans comptabilité (démo)",
                                 third_party_ice="001555555000011", number="TVA-SEULE-1", invoice_date=date(year, 1, 15),
                                 ht=D("4000.00"), tax_code=tc["TVA20"], payment_date=date(year, 1, 20), user=expert)
        # --- step 7: financial statements (PLACEHOLDER templates for demo only + N-1 comparative year + fiscal result)
        from statements import fiscal as fiscal_svc
        from statements.models import FiscalResultItem
        from statements.placeholders import load_placeholder_templates
        load_placeholder_templates(co)
        FiscalYear.objects.get_or_create(company=co, start_date=date(year - 1, 1, 1), end_date=date(year - 1, 12, 31))
        create_entry(co, j["BQ1"], date(year - 1, 1, 10), "Capital N-1 (démo)",
                     [{"account": "5141", "debit": D("50000.00")}, {"account": "1111", "credit": D("50000.00")}],
                     source_module="IMPORT", source_ref=f"DEMO-{year - 1}-cap", document_ref="CAP-N1", validate=True, user=expert)
        create_entry(co, j["VEN"], date(year - 1, 6, 15), "Vente N-1 (démo)",
                     [{"account": "3421", "debit": D("25000.00")}, {"account": "7111", "credit": D("25000.00")}],
                     source_module="IMPORT", source_ref=f"DEMO-{year - 1}-ven", document_ref="FV-N1", validate=True, user=expert)
        if not FiscalResultItem.objects.filter(company=co, fiscal_year=fy).exists():
            fiscal_svc.add_item(co, fy, "REINTEGRATION", "Amendes et pénalités (démo)", D("1500.00"), "Exemple non déductible")
        # --- step 8: analytic accounting and multi-currency (PLACEHOLDER conversion accounts: Q26)
        from ledger import analytic as an_svc, currency as fx_svc
        from ledger.models import AnalyticAxis, Currency
        for code, label in (("3701", "PLACEHOLDER - Écart de conversion Actif (à confirmer, Q26)"),
                            ("4701", "PLACEHOLDER - Écart de conversion Passif (à confirmer, Q26)")):
            if not Account.objects.filter(company=co, code=code).exists():
                create_account(co, code, label)
        st = LedgerSettings.objects.get(company=co)
        if not st.fx_conversion_asset_account_id:
            st.fx_conversion_asset_account = Account.objects.get(company=co, code="3701")
            st.fx_conversion_liability_account = Account.objects.get(company=co, code="4701")
            st.save()
        if not AnalyticAxis.objects.filter(company=co, code="PROJ").exists():
            ax = an_svc.save_axis(co, code="PROJ", label="Projets / Agences")
            s1 = an_svc.save_section(co, axis=ax, code="CASA", label="Agence Casablanca")
            s2 = an_svc.save_section(co, axis=ax, code="RABAT", label="Agence Rabat")
            an_svc.save_ventilation_key(co, axis=ax, code="K6040", label="Répartition 60/40",
                                        lines=[{"section": s1, "percentage": "60"}, {"section": s2, "percentage": "40"}])
            create_entry(co, j["ACH"], date(year, 4, 12), "Achat ventilé analytique (démo)", [
                {"account": "6111", "debit": D("5000.00"), "analytic_splits": [
                    {"section": s1, "percentage": "60"}, {"section": s2, "percentage": "40"}]},
                {"account": "4411", "credit": D("5000.00")}],
                source_module="IMPORT", source_ref=f"DEMO-{year}-an-1", document_ref="FA-AN-1", validate=True, user=expert)
        if not Currency.objects.filter(company=co, code="EUR").exists():
            eur = fx_svc.save_currency(co, code="EUR", label="Euro")
            usd = fx_svc.save_currency(co, code="USD", label="Dollar US")
            fx_svc.save_rate(co, currency=eur, rate_date=date(year, 1, 1), rate="10.800000", source="Démo")
            fx_svc.save_rate(co, currency=eur, rate_date=date(year, 12, 31), rate="11.000000", source="Clôture démo")
            fx_svc.save_rate(co, currency=usd, rate_date=date(year, 1, 1), rate="9.800000", source="Démo")
            fx_svc.save_rate(co, currency=usd, rate_date=date(year, 12, 31), rate="10.100000", source="Clôture démo")
            cli = ThirdParty.objects.filter(company=co, kind="CLIENT").first()
            create_entry(co, j["VEN"], date(year, 5, 10), "Export client EUR (démo)", [
                {"account": cli.account if cli else "3421", "third_party": cli, "debit": D("10800.00"),
                 "currency_code": "EUR", "exchange_rate": D("10.800000"), "foreign_amount": D("1000.00")},
                {"account": "7111", "credit": D("10800.00"),
                 "currency_code": "EUR", "exchange_rate": D("10.800000"), "foreign_amount": D("1000.00")}],
                source_module="IMPORT", source_ref=f"DEMO-{year}-fx-1", document_ref="FV-EUR-1", validate=True, user=expert)
        # --- step 9: PAIE (fictional employees + CHECK 2026 parameter set & mapping from REFERENCE_DATA_STATUS)
        from payroll import seed as paie_seed, services as paie_svc
        from payroll.models import Employee
        paie_seed.seed_parameter_set(co, valid_from=date(year, 1, 1))
        paie_seed.seed_account_mappings(co)
        if not Employee.objects.filter(company=co).exists():
            e1 = paie_svc.save_employee(co, {
                "matricule": "SAL001", "first_name": "Nadia", "last_name": "Tazi", "cin": "BK100001",
                "cnss_number": "111222333", "hire_date": date(year - 5, 1, 15), "contract_type": "CDI",
                "family_status": "MARIE", "dependents_count": 2, "base_salary": "12000.00",
                "cimr_rate_employee": "3.00", "cimr_rate_employer": "3.00",
                "bank_name": "Banque DÉMO", "rib": "000111222333444555666001",
            })
            e2 = paie_svc.save_employee(co, {
                "matricule": "SAL002", "first_name": "Karim", "last_name": "Idrissi", "cin": "BK100002",
                "cnss_number": "111222444", "hire_date": date(year, 1, 1), "contract_type": "CDI",
                "family_status": "CELIBATAIRE", "dependents_count": 0, "base_salary": "5000.00",
                "bank_name": "Banque DÉMO", "rib": "000111222333444555666002",
            })
            paie_svc.create_advance(co, e2, {
                "label": "Avance démo", "grant_date": date(year, 1, 5),
                "total_amount": "1000.00", "monthly_installment": "500.00",
            })
            jan = paie_svc.get_or_create_period(co, year, 1)
            paie_svc.calculate_period(co, jan, user=expert)
        # --- step 10: INEO (sample PDF deposited by portail@demo.ma CLIENT_USER)
        from ineo import services as ineo_svc
        from ineo.models import Document
        portal_user = users["portail@demo.ma"]
        if not Document.objects.filter(company=co).exists():
            sample_pdf = (
                b"%PDF-1.4\n1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n"
                b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n"
                b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] >>endobj\n"
                b"trailer<< /Root 1 0 R >>\n%%EOF\n"
            )
            ineo_svc.upload_document(co, filename="facture_demo_ineo.pdf", data=sample_pdf,
                                     kind=Document.Kind.PURCHASE_INVOICE, user=portal_user)
        # two drafts left unvalidated to try validation in the UI
        for k in (1, 2):
            create_entry(co, j["OD"], date(year, 7, k), f"Brouillon démo {k}",
                         [{"account": "6111", "debit": D("100.00")}, {"account": "4411", "credit": D("100.00")}],
                         source_module="IMPORT", source_ref=f"DEMO-{year}-draft-{k}", user=expert)
        self.stdout.write(self.style.SUCCESS(
            f"Démo prête : société « {co.name} ». Comptes : admin@demo.ma, expert@demo.ma, collab@demo.ma, client@demo.ma, portail@demo.ma — mot de passe : {PASSWORD}"))
