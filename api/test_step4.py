"""Step 4: lettrage (proposals, tolerance, délettrage) and bank reconciliation. Hand-computed examples.

Lettrage scenario (client Alpha, account 3421xxxx):
  invoices 1200 (ref F001), 600 (ref F002), 1000 (ref F003)   payments 1200 (ref F001), 600 (ref VIR9), 998.50 (ref VIR10)
Bank scenario (account 5141, journal BQ1), statement of March 2026 (opening 0, closing 10 674.50):
  stmt:   +10 000.00 CAP | +1 200.00 VIR1 | -500.00 CHQ123 | -25.50 frais
  books:  +10 000.00 (01-02, CAP) | +1 200.00 (03-05, VIR1) | -500.00 (03-08, CHQ123) | -300.00 (03-20, not on statement)
  book balance 10 400.00; unreconciled book items -300.00; unreconciled statement items -25.50
  expected statement balance = 10 400.00 - (-300.00) + (-25.50) = 10 674.50 -> gap 0."""
import io
import json
from datetime import date
from decimal import Decimal as D

from django.core.files.uploadedfile import SimpleUploadedFile

from core.models import AuditLog
from ledger import bank, closing, lettering
from ledger.errors import LedgerError
from ledger.master import create_account, create_third_party
from ledger.models import (BankStatementLine, Entry, EntryLine, FiscalYear, Journal, LedgerSettings, LetteringGroup)
from ledger.services import create_entry, letter_lines, validate_entry

from .tests import ApiBase

MAPPING = {"date": "Date", "label": "Libellé", "reference": "Référence", "debit": "Débit", "credit": "Crédit",
           "date_format": "%d/%m/%Y"}
STATEMENT = ("Date;Libellé;Référence;Débit;Crédit\n"
             "02/01/2026;VIR CAPITAL;CAP;;10 000,00\n"
             "05/03/2026;VIR CLIENT ALPHA;VIR1;;1 200,00\n"
             "10/03/2026;CHEQUE 123;CHQ123;500,00;\n"
             "12/03/2026;FRAIS TENUE COMPTE;;25,50;\n")


class Base(ApiBase):
    def setUp(self):
        super().setUp()
        self.j = {c: Journal.objects.get(company=self.company, code=c) for c in ("ACH", "VEN", "BQ1", "OD")}
        self.alpha = create_third_party(self.company, "CLIENT", "Client Alpha")
        self.a = self.alpha.account.code
        self.gain = create_account(self.company, "7588", "PLACEHOLDER gain de lettrage")
        self.loss = create_account(self.company, "6588", "PLACEHOLDER perte de lettrage")

    def ent(self, j, d, lines, ref="", validate=True, **kw):
        return create_entry(self.company, self.j[j], d, "op", lines, document_ref=ref, validate=validate,
                            user=self.expert, **kw)

    def invoice(self, amount, d, ref):
        return self.ent("VEN", d, [{"account": self.a, "third_party": self.alpha, "debit": amount},
                                    {"account": "7111", "credit": amount}], ref)

    def payment(self, amount, d, ref):
        return self.ent("BQ1", d, [{"account": "5141", "debit": amount},
                                    {"account": self.a, "third_party": self.alpha, "credit": amount}], ref)

    def line(self, entry, code=None):
        return entry.lines.get(account__code=code or self.a)

    def settings(self, **kw):
        s = LedgerSettings.objects.get(company=self.company)
        for k, v in kw.items():
            setattr(s, k, v)
        s.save()
        return s


class ProposalTests(Base):
    def test_three_kinds_and_nothing_is_applied(self):
        self.settings(lettering_tolerance=D("2.00"))
        self.invoice("1200", date(2026, 1, 10), "F001")
        self.payment("1200", date(2026, 2, 1), "F001")   # same reference -> REFERENCE
        self.invoice("600", date(2026, 1, 20), "F002")
        self.payment("600", date(2026, 2, 5), "VIR9")    # same amount -> AMOUNT
        self.invoice("1000", date(2026, 1, 25), "F003")
        self.payment("998.50", date(2026, 2, 9), "VIR10")  # |1.50| <= 2 -> TOLERANCE
        self.invoice("77", date(2026, 3, 1), "F004")     # nothing matches
        props = lettering.propose_lettering(self.company)
        self.assertEqual(sorted(p["kind"] for p in props), ["AMOUNT", "REFERENCE", "TOLERANCE"])
        tol = [p for p in props if p["kind"] == "TOLERANCE"][0]
        self.assertEqual((tol["debit"], tol["credit"], tol["diff"]), (D("1000.00"), D("998.50"), D("1.50")))
        self.assertEqual(EntryLine.objects.filter(lettering__isnull=False).count(), 0)  # never silent

    def test_no_tolerance_proposal_when_tolerance_is_zero(self):
        self.invoice("1000", date(2026, 1, 25), "F003")
        self.payment("998.50", date(2026, 2, 9), "VIR10")
        self.assertEqual(lettering.propose_lettering(self.company), [])

    def test_reference_group_must_balance_and_drafts_are_ignored(self):
        self.invoice("1200", date(2026, 1, 10), "F001")
        self.payment("1000", date(2026, 2, 1), "F001")  # same ref but does not balance, amounts differ
        self.assertEqual(lettering.propose_lettering(self.company), [])
        self.payment("200", date(2026, 2, 2), "F001")   # now 1000+200 = 1200 -> REFERENCE with 3 lines
        d = self.ent("BQ1", date(2026, 2, 3), [{"account": "5141", "debit": "5"},
                                                {"account": self.a, "third_party": self.alpha, "credit": "5"}],
                      "F001", validate=False)
        props = lettering.propose_lettering(self.company)
        self.assertEqual([(p["kind"], len(p["lines"])) for p in props], [("REFERENCE", 3)])
        self.assertNotIn(self.line(d).pk, [l.pk for l in props[0]["lines"]])


class ToleranceTests(Base):
    def lines(self, inv, pay):
        i, p = self.invoice(inv, date(2026, 1, 10), "F1"), self.payment(pay, date(2026, 2, 1), "V1")
        return [EntryLine.objects.get(pk=self.line(i).pk), EntryLine.objects.get(pk=self.line(p).pk)]

    def test_loss_when_debit_exceeds_credit(self):
        self.settings(lettering_tolerance=D("2.00"), lettering_gain_account=self.gain, lettering_loss_account=self.loss)
        group = lettering.letter_with_tolerance(self.lines("1000", "998.50"), user=self.expert)
        self.assertEqual(group.lines.count(), 3)
        e = Entry.objects.get(company=self.company, source_module="LETTRAGE")
        self.assertEqual(e.status, "VALIDATED")
        self.assertEqual(e.entry_date, date(2026, 2, 1))  # latest line date
        got = {(l.account.code, l.debit, l.credit) for l in e.lines.all()}
        # 1000.00 - 998.50 = 1.50 left debit -> credit the client account, debit the loss account
        self.assertEqual(got, {(self.a, D("0.00"), D("1.50")), ("6588", D("1.50"), D("0.00"))})
        net = sum(l.debit - l.credit for l in EntryLine.objects.filter(account__code=self.a))
        self.assertEqual(net, D("0.00"))

    def test_gain_when_credit_exceeds_debit(self):
        self.settings(lettering_tolerance=D("2.00"), lettering_gain_account=self.gain, lettering_loss_account=self.loss)
        lettering.letter_with_tolerance(self.lines("1000", "1001"), user=self.expert)
        e = Entry.objects.get(company=self.company, source_module="LETTRAGE")
        self.assertEqual({(l.account.code, l.debit, l.credit) for l in e.lines.all()},
                         {(self.a, D("1.00"), D("0.00")), ("7588", D("0.00"), D("1.00"))})

    def test_refusals(self):
        ls = self.lines("1000", "998.50")
        with self.assertRaisesMessage(LedgerError, "Aucune tolérance"):
            lettering.letter_with_tolerance(ls, user=self.expert)
        self.settings(lettering_tolerance=D("1.00"), lettering_gain_account=self.gain, lettering_loss_account=self.loss)
        with self.assertRaisesMessage(LedgerError, "supérieur à la tolérance"):
            lettering.letter_with_tolerance(ls, user=self.expert)
        self.settings(lettering_tolerance=D("2.00"), lettering_loss_account=None)
        with self.assertRaisesMessage(LedgerError, "comptes d'écart"):
            lettering.letter_with_tolerance(ls, user=self.expert)
        with self.assertRaisesMessage(LedgerError, "Aucune tolérance"):
            lettering.letter_with_tolerance(ls, user=self.expert, use_tolerance=False)
        self.assertFalse(Entry.objects.filter(source_module="LETTRAGE").exists())  # nothing left behind
        self.assertEqual(EntryLine.objects.filter(lettering__isnull=False).count(), 0)

    def test_idempotent_after_unletter(self):
        self.settings(lettering_tolerance=D("2.00"), lettering_gain_account=self.gain, lettering_loss_account=self.loss)
        ls = self.lines("1000", "998.50")
        g = lettering.letter_with_tolerance(ls, user=self.expert)
        out = lettering.unletter_group(g, user=self.expert)
        self.assertEqual(out["lines"], 3)
        self.assertEqual(len(out["tolerance_entries"]), 1)  # kept in the books, the caller is told
        ls = [EntryLine.objects.get(pk=l.pk) for l in ls]
        lettering.letter_with_tolerance(ls, user=self.expert)
        self.assertEqual(Entry.objects.filter(source_module="LETTRAGE").count(), 1)  # same source_ref -> no duplicate


class CrossYearAndUnletterTests(Base):
    def test_cross_year_needs_explicit_consent(self):
        closing.create_next_fiscal_year(self.fy)
        i = self.invoice("500", date(2026, 11, 1), "F1")
        p = self.ent("BQ1", date(2027, 1, 15), [{"account": "5141", "debit": "500"},
                                                 {"account": self.a, "third_party": self.alpha, "credit": "500"}])
        ls = [EntryLine.objects.select_related("entry__fiscal_year").get(pk=self.line(e).pk) for e in (i, p)]
        with self.assertRaisesMessage(LedgerError, "plusieurs exercices"):
            letter_lines(ls, user=self.expert)
        g = letter_lines(ls, user=self.expert, allow_cross_year=True)
        self.assertEqual(g.lines.count(), 2)

    def test_locked_year_is_untouchable(self):
        i, p = self.invoice("500", date(2026, 3, 1), "F1"), self.payment("500", date(2026, 3, 5), "V1")
        g = letter_lines([self.line(i), self.line(p)], user=self.expert)
        FiscalYear.objects.filter(pk=self.fy.pk).update(status="LOCKED")
        with self.assertRaisesMessage(LedgerError, "verrouillé"):
            lettering.unletter_group(g, user=self.expert)
        FiscalYear.objects.filter(pk=self.fy.pk).update(status="OPEN")
        lettering.unletter_group(g, user=self.expert)
        FiscalYear.objects.filter(pk=self.fy.pk).update(status="LOCKED")
        with self.assertRaisesMessage(LedgerError, "verrouillé"):
            letter_lines([EntryLine.objects.select_related("entry__fiscal_year").get(pk=self.line(i).pk),
                          EntryLine.objects.select_related("entry__fiscal_year").get(pk=self.line(p).pk)])

    def test_unletter_is_audited_needs_validate_and_codes_never_collide(self):
        codes = []
        groups = []
        for n in range(3):
            i, p = self.invoice("10", date(2026, 3, 1 + n), f"F{n}"), self.payment("10", date(2026, 3, 10 + n), f"V{n}")
            g = letter_lines([self.line(i), self.line(p)], user=self.expert)
            groups.append(g)
            codes.append(g.code)
        self.assertEqual(codes, ["AA", "AB", "AC"])
        with self.assertRaisesMessage(LedgerError, "Droit insuffisant"):
            lettering.unletter_group(groups[0], user=self.collab)   # collaborateur: read/write only
        lettering.unletter_group(groups[0], user=self.expert)
        self.assertTrue(AuditLog.objects.filter(action="UNLETTER", object_id=str(groups[0].pk)).exists())
        i, p = self.invoice("10", date(2026, 4, 1), "F9"), self.payment("10", date(2026, 4, 2), "V9")
        g = letter_lines([self.line(i), self.line(p)], user=self.expert)
        self.assertEqual(g.code, "AD")  # count-based coding would have produced a duplicate "AC"


# ------------------------------------------------------------------------------------------------ bank
class BankBase(Base):
    def setUp(self):
        super().setUp()
        self.cfg = bank.save_config(self.company, account_code="5141", journal_code="BQ1", bank_name="Banque Test",
                                    mapping=MAPPING)
        self.sup = create_third_party(self.company, "FOURNISSEUR", "Fournisseur Zeta")

    def books(self):
        b0 = self.ent("BQ1", date(2026, 1, 2), [{"account": "5141", "debit": "10000"}, {"account": "1111", "credit": "10000"}], "CAP")
        b1 = self.ent("BQ1", date(2026, 3, 5), [{"account": "5141", "debit": "1200"},
                                                 {"account": self.a, "third_party": self.alpha, "credit": "1200"}], "VIR1")
        b2 = self.ent("BQ1", date(2026, 3, 8), [{"account": "4411", "debit": "500"}, {"account": "5141", "credit": "500"}], "CHQ123")
        b3 = self.ent("BQ1", date(2026, 3, 20), [{"account": "4411", "debit": "300"}, {"account": "5141", "credit": "300"}], "CHQ456")
        return b0, b1, b2, b3

    def imported(self, text=STATEMENT, opening="0", closing_bal="10674.50"):
        plan = bank.plan_import(self.cfg, bank.parse_statement(self.cfg, "rel.csv", text.encode("utf-8")))
        return bank.apply_import(self.cfg, plan, user=self.expert, filename="rel.csv",
                                 opening_balance=D(opening), closing_balance=D(closing_bal))


class AmountParsingTests(ApiBase):
    def test_formats(self):
        P = bank.parse_decimal_amount
        self.assertEqual(P("1 234,50"), D("1234.50"))
        self.assertEqual(P("1 234,50"), D("1234.50"))
        self.assertEqual(P("1234.50"), D("1234.50"))
        self.assertEqual(P("1.234,50"), D("1234.50"))
        self.assertEqual(P("1,234.50"), D("1234.50"))
        self.assertEqual(P("(100,00)"), D("-100.00"))
        self.assertEqual(P("-12,5"), D("-12.5"))
        self.assertEqual(P("1.234.567,89"), D("1234567.89"))
        self.assertIsNone(P(""))
        for bad in ("1,234", "12.345", "abc", "1,2,3x"):
            with self.assertRaises(LedgerError):
                P(bad)


class ImportTests(BankBase):
    def test_import_preview_duplicates_and_idempotence(self):
        plan = bank.plan_import(self.cfg, bank.parse_statement(self.cfg, "r.csv", STATEMENT.encode()))
        self.assertEqual(bank.summarize(plan), {"new": 4, "duplicate": 0, "error": 0, "total": 4})
        st = self.imported()
        self.assertEqual((st.period_start, st.period_end), (date(2026, 1, 2), date(2026, 3, 12)))
        amounts = sorted(BankStatementLine.objects.filter(config=self.cfg).values_list("amount", flat=True))
        self.assertEqual(amounts, [D("-500.00"), D("-25.50"), D("1200.00"), D("10000.00")])
        again = bank.plan_import(self.cfg, bank.parse_statement(self.cfg, "r.csv", STATEMENT.encode()))
        self.assertEqual(bank.summarize(again), {"new": 0, "duplicate": 4, "error": 0, "total": 4})
        self.assertIsNone(bank.apply_import(self.cfg, again, user=self.expert))
        self.assertEqual(BankStatementLine.objects.count(), 4)

    def test_identical_twins_are_kept_once_each_and_not_reimported(self):
        text = "Date;Libellé;Référence;Débit;Crédit\n01/03/2026;FRAIS;;10,00;\n01/03/2026;FRAIS;;10,00;\n"
        self.imported(text, closing_bal="-20")
        self.assertEqual(BankStatementLine.objects.count(), 2)
        self.imported(text, closing_bal="-20")
        self.assertEqual(BankStatementLine.objects.count(), 2)
        three = text + "01/03/2026;FRAIS;;10,00;\n"
        self.imported(three, closing_bal="-30")
        self.assertEqual(BankStatementLine.objects.count(), 3)

    def test_errors_refuse_the_whole_file(self):
        bad = STATEMENT + "31/02/2026;X;;1,00;\n05/03/2026;Y;;abc;\n05/03/2026;Z;;1,00;2,00\n05/03/2026;W;;;\n"
        plan = bank.plan_import(self.cfg, bank.parse_statement(self.cfg, "r.csv", bad.encode()))
        self.assertEqual(bank.summarize(plan)["error"], 4)
        with self.assertRaisesMessage(LedgerError, "erreurs"):
            bank.apply_import(self.cfg, plan, user=self.expert)
        self.assertEqual(BankStatementLine.objects.count(), 0)

    def test_missing_column_and_mapping_validation(self):
        with self.assertRaisesMessage(LedgerError, "introuvable"):
            bank.parse_statement(self.cfg, "r.csv", b"Date;Autre\n01/03/2026;1\n")
        for bad in ({}, {"date": "D"}, {"date": "D", "amount": "M", "debit": "X", "credit": "Y"},
                    {"date": "D", "amount": "M", "date_format": "%Q%"}):
            with self.assertRaises(LedgerError):
                bank.validate_mapping(bad)

    def test_signed_amount_mapping_and_iso_dates(self):
        cfg = bank.save_config(self.company, config=self.cfg, mapping={"date": "Date", "label": "Label", "amount": "Montant"})
        rows = bank.parse_statement(cfg, "r.csv", b"Date,Label,Montant\n2026-03-01,A,-12.50\n2026-03-02,B,\"1 000,00\"\n")
        self.assertEqual([(r["date"], r["amount"]) for r in rows], [(date(2026, 3, 1), D("-12.50")), (date(2026, 3, 2), D("1000.00"))])

    def test_config_rules(self):
        with self.assertRaisesMessage(LedgerError, "déjà"):
            bank.save_config(self.company, account_code="5141", journal_code="BQ1", bank_name="X", mapping=MAPPING)
        with self.assertRaisesMessage(LedgerError, "classe 5"):
            bank.save_config(self.company, account_code="6111", journal_code="BQ1", bank_name="X", mapping=MAPPING)


class MatchingTests(BankBase):
    def test_proposals_then_reconcile_and_report(self):
        b0, b1, b2, b3 = self.books()
        self.imported()
        props = {p["statement_line"].label: p for p in bank.propose_matches(self.cfg)}
        self.assertEqual(set(props), {"VIR CAPITAL", "VIR CLIENT ALPHA", "CHEQUE 123"})  # fees + b3 have no partner
        self.assertEqual(props["CHEQUE 123"]["lines"][0].entry_id, b2.pk)                 # 2 days apart, ref CHQ123
        self.assertIn("référence trouvée", props["CHEQUE 123"]["reasons"])
        self.assertEqual(BankStatementLine.objects.filter(match__isnull=False).count(), 0)  # proposals are not applied
        for p in props.values():
            bank.reconcile(self.cfg, [p["statement_line"].pk], [l.pk for l in p["lines"]], user=self.expert)
        rep = bank.reconciliation_report(self.cfg, date(2026, 3, 31))
        m = rep["meta"]
        self.assertEqual((m["book_balance"], m["expected"], m["statement_balance"], m["gap"], m["reconciled"]),
                         (D("10400.00"), D("10674.50"), D("10674.50"), D("0.00"), True))
        kinds = [r["nature"] for r in rep["rows"] if r.get("date")]
        self.assertEqual(kinds, ["Paiement émis non débité (chèque / virement en cours)", "Opération du relevé non pointée"])

    def test_proposal_rules_window_amount_and_one_to_one(self):
        self.books()
        text = ("Date;Libellé;Référence;Débit;Crédit\n"
                "25/03/2026;LOIN;;500,00;\n"           # 17 days after the 500 cheque: outside the 5-day window
                "08/03/2026;AUTRE MONTANT;;501,00;\n")
        self.imported(text, closing_bal="0")
        self.assertEqual(bank.propose_matches(self.cfg), [])
        self.assertEqual(len(bank.propose_matches(self.cfg, window_days=30)), 1)

    def test_n_to_m_and_mismatch(self):
        self.books()
        text = "Date;Libellé;Référence;Débit;Crédit\n20/03/2026;GROUPE;;800,00;\n"
        self.imported(text, closing_bal="0")
        s = BankStatementLine.objects.get()
        lines = [l for l in bank.ledger_candidates(self.cfg) if l.credit > 0]
        self.assertEqual(sorted(l.credit for l in lines), [D("300.00"), D("500.00")])
        with self.assertRaisesMessage(LedgerError, "Montants différents"):
            bank.reconcile(self.cfg, [s.pk], [lines[0].pk], user=self.expert)
        m = bank.reconcile(self.cfg, [s.pk], [l.pk for l in lines], user=self.expert)  # 500 + 300 = 800
        self.assertEqual(m.lines.count(), 2)
        with self.assertRaisesMessage(LedgerError, "déjà pointée"):
            bank.reconcile(self.cfg, [s.pk], [lines[0].pk], user=self.expert)
        self.assertEqual(bank.unreconcile(m, user=self.expert), 2)
        self.assertTrue(AuditLog.objects.filter(action="UNRECONCILE").exists())
        self.assertEqual(BankStatementLine.objects.filter(match__isnull=False).count(), 0)

    def test_draft_lines_and_other_accounts_cannot_be_reconciled(self):
        self.books()
        draft = self.ent("BQ1", date(2026, 3, 12), [{"account": "5141", "credit": "25.50"}, {"account": "6111", "debit": "25.50"}],
                          validate=False)
        self.imported()
        s = BankStatementLine.objects.get(label="FRAIS TENUE COMPTE")
        with self.assertRaisesMessage(LedgerError, "validées"):
            bank.reconcile(self.cfg, [s.pk], [self.line(draft, "5141").pk], user=self.expert)
        other = EntryLine.objects.filter(account__code="4411").first()
        with self.assertRaisesMessage(LedgerError, "compte bancaire"):
            bank.reconcile(self.cfg, [s.pk], [other.pk], user=self.expert)

    def test_create_draft_entry_from_statement_line_then_match(self):
        self.books()
        self.imported()
        s = BankStatementLine.objects.get(label="FRAIS TENUE COMPTE")
        e = bank.create_entry_from_statement_line(s, "6111", user=self.expert, label="Frais bancaires")
        self.assertEqual(e.status, "DRAFT")
        self.assertEqual({(l.account.code, l.debit, l.credit) for l in e.lines.all()},
                         {("5141", D("0.00"), D("25.50")), ("6111", D("25.50"), D("0.00"))})
        self.assertEqual(bank.create_entry_from_statement_line(s, "6111", user=self.expert).pk, e.pk)  # idempotent
        self.assertEqual(Entry.objects.filter(source_ref=f"bank:{s.pk}").count(), 1)
        with self.assertRaisesMessage(LedgerError, "compte bancaire"):
            bank.create_entry_from_statement_line(BankStatementLine.objects.get(label="CHEQUE 123"), "5141", user=self.expert)
        self.assertNotIn(s.pk, [p["statement_line"].pk for p in bank.propose_matches(self.cfg) if p["lines"]])  # draft: no partner yet
        validate_entry(e, self.expert)
        got = [p for p in bank.propose_matches(self.cfg) if p["statement_line"].pk == s.pk]
        self.assertEqual(got[0]["lines"][0].entry_id, e.pk)

    def test_report_gap_and_carry_forward_over_a_year_end(self):
        b0, b1, b2, b3 = self.books()
        self.imported()
        for p in bank.propose_matches(self.cfg):
            bank.reconcile(self.cfg, [p["statement_line"].pk], [l.pk for l in p["lines"]], user=self.expert)
        # wrong statement balance -> the gap is shown, not hidden
        rep = bank.reconciliation_report(self.cfg, date(2026, 3, 31), D("10000.00"))
        self.assertEqual(rep["meta"]["gap"], D("-674.50"))
        self.assertFalse(rep["meta"]["reconciled"])
        # year end: the bank account is carried as ONE balance, the unreconciled items stay visible
        closing.provisional_close(self.fy, user=self.expert)
        ce = closing.generate_closing_entry(self.fy, user=self.expert)
        if ce:
            validate_entry(ce, self.expert)
        closing.create_next_fiscal_year(self.fy)
        an = closing.generate_opening_entry(self.fy, user=self.expert)
        validate_entry(an, self.expert)
        self.assertEqual(an.lines.filter(account__code="5141").count(), 1)
        self.assertEqual(an.lines.get(account__code="5141").debit, D("10400.00"))
        rep = bank.reconciliation_report(self.cfg, date(2027, 1, 31))
        self.assertEqual(rep["meta"]["book_balance"], D("10400.00"))   # the à-nouveaux line
        self.assertEqual(rep["meta"]["expected"], D("10674.50"))       # -(-300) still listed, -25.50 still pending
        self.assertTrue(rep["meta"]["reconciled"])
        listed = [r for r in rep["rows"] if r.get("entry_id")]
        self.assertEqual([r["amount"] for r in listed], [D("-300.00")])
        # the opening line itself can never be proposed for matching
        self.assertTrue(all(l.entry.source_module != "OPENING" for l in bank.ledger_candidates(self.cfg)))

    def test_reconciliation_pointer_survives_validated_immutability(self):
        b0, *_ = self.books()
        self.imported()
        s = BankStatementLine.objects.get(label="VIR CAPITAL")
        l = EntryLine.objects.select_related("entry").get(pk=self.line(b0, "5141").pk)
        bank.reconcile(self.cfg, [s.pk], [l.pk], user=self.expert)
        l = EntryLine.objects.select_related("entry").get(pk=l.pk)
        l.debit = D("1.00")
        with self.assertRaises(LedgerError):
            l.save()  # amounts remain immutable


# ------------------------------------------------------------------------------------------------ API
class StepFourApiTests(BankBase):
    def u(self, tail):
        return f"{self.base}/{tail}"

    def up(self, c, url, text, **extra):
        f = SimpleUploadedFile("rel.csv", text.encode("utf-8"))
        return c.post(url, {"file": f, **extra}, HTTP_X_CSRFTOKEN=c.token)

    def test_lettrage_flow_and_permissions(self):
        self.settings(lettering_tolerance=D("2.00"), lettering_gain_account=self.gain, lettering_loss_account=self.loss)
        i, p = self.invoice("1000", date(2026, 1, 10), "F1"), self.payment("998.50", date(2026, 2, 1), "V1")
        exp, col, aud, out = (self.as_user(u) for u in (self.expert, self.collab, self.client_user, self.outsider))
        acc = exp.get(self.u("lettering/accounts/")).json()
        self.assertEqual([(r["code"], r["open"], r["balance"]) for r in acc if r["code"] == self.a], [(self.a, 2, "1.50")])
        lst = exp.get(self.u(f"lettering/lines/?account={self.a}")).json()
        self.assertEqual((lst["count"], lst["open_balance"]), (2, "1.50"))
        ids = [r["id"] for r in lst["results"]]
        pr = exp.get(self.u("lettering/proposals/")).json()
        self.assertEqual([x["kind"] for x in pr["proposals"]], ["TOLERANCE"])
        self.assertEqual(self.post(aud, self.u("lettering/letter/"), {"line_ids": ids}).status_code, 403)
        self.assertEqual(self.post(out, self.u("lettering/letter/"), {"line_ids": ids}).status_code, 404)
        self.assertEqual(self.post(exp, self.u("lettering/letter/"), {"line_ids": []}).status_code, 400)
        r = self.post(col, self.u("lettering/letter/"), {"line_ids": ids})
        self.assertEqual(r.status_code, 400)  # a write-off needs the 'validate' right, a collaborateur only has write
        self.assertIn("droit de validation", r.json()["error"])
        r = self.post(exp, self.u("lettering/letter/"), {"line_ids": ids})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["lines"], r.json()["tolerance_entry"]), (3, True))
        self.assertEqual(self.post(col, self.u("lettering/unletter/"), {"line_id": ids[0]}).status_code, 403)  # needs validate
        r = self.post(exp, self.u("lettering/unletter/"), {"line_id": ids[0]})
        self.assertEqual((r.status_code, r.json()["lines"]), (200, 3))
        self.assertEqual(self.post(exp, self.u("lettering/unletter/"), {"group_id": "00000000-0000-0000-0000-000000000000"}).status_code, 404)
        self.assertEqual(exp.get(self.u("lettering/lines/?account=9999")).status_code, 404)

    def test_other_company_lines_are_invisible(self):
        from core.tests import make_company
        from django.core.management import call_command
        other = make_company(ice="000000000000019", name="Autre SARL")
        call_command("init_company_ledger", other.ice, verbosity=0)
        ofy = FiscalYear.objects.create(company=other, start_date=date(2026, 1, 1), end_date=date(2026, 12, 31))
        oj = Journal.objects.get(company=other, code="OD")
        oe = create_entry(other, oj, date(2026, 2, 1), "x", [{"account": "3421", "debit": "5"}, {"account": "7111", "credit": "5"}], validate=True)
        exp = self.as_user(self.expert)
        r = self.post(exp, self.u("lettering/letter/"), {"line_ids": [str(oe.lines.first().pk)]})
        self.assertEqual(r.status_code, 404)

    def test_settings_roundtrip(self):
        exp, col = self.as_user(self.expert), self.as_user(self.collab)
        url = self.u("settings/ledger/")
        r = self.post(exp, url, {"lettering_tolerance": "5,00", "lettering_gain_account": "7588", "lettering_loss_account": "6588"}, method="put")
        self.assertEqual(r.status_code, 200, r.content)
        j = exp.get(url).json()
        self.assertEqual((j["lettering_tolerance"], j["lettering_gain_account"], j["lettering_loss_account"]), ("5.00", "7588", "6588"))
        self.assertEqual(self.post(exp, url, {"lettering_tolerance": "-1"}, method="put").status_code, 400)
        self.assertEqual(self.post(exp, url, {"lettering_gain_account": "0000"}, method="put").status_code, 400)
        self.assertEqual(self.post(col, url, {"lettering_tolerance": "1"}, method="put").status_code, 403)

    def test_bank_api_end_to_end(self):
        self.books()
        exp, col, aud, out = (self.as_user(u) for u in (self.expert, self.collab, self.client_user, self.outsider))
        cfg_url = self.u("bank/configs/")
        body = {"account": "5141", "journal": "BQ1", "bank_name": "Autre", "column_mapping": MAPPING}
        self.assertEqual(self.post(col, cfg_url, body).status_code, 403)  # master data right needed
        self.assertEqual(self.post(exp, cfg_url, body).status_code, 400)  # already configured in setUp
        cfgs = exp.get(cfg_url).json()
        self.assertEqual(len(cfgs), 1)
        base = self.u(f"bank/configs/{cfgs[0]['id']}/")
        self.assertEqual(out.get(base).status_code, 404)
        pv = self.up(col, base + "import/preview/", STATEMENT)
        self.assertEqual((pv.status_code, pv.json()["summary"]["new"]), (200, 4))
        self.assertEqual(BankStatementLine.objects.count(), 0)  # a preview writes nothing
        self.assertEqual(self.up(aud, base + "import/", STATEMENT).status_code, 403)
        r = self.up(col, base + "import/", STATEMENT, opening_balance="0", closing_balance="10 674,50")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.up(col, base + "import/", STATEMENT).json()["statement_id"], None)  # idempotent
        self.assertEqual(self.up(col, base + "import/", "Date;Autre\n1;2\n").status_code, 400)
        props = exp.get(base + "proposals/").json()
        self.assertEqual(len(props), 3)
        self.assertEqual(exp.get(base + "proposals/?window=999").status_code, 400)
        for p in props:
            r = self.post(col, base + "reconcile/", {"statement_line_ids": [p["statement_line"]["id"]],
                                                      "entry_line_ids": [l["id"] for l in p["lines"]]})
            self.assertEqual(r.status_code, 200, r.content)
        un = exp.get(base + "statement-lines/?status=unmatched").json()
        self.assertEqual([x["label"] for x in un["results"]], ["FRAIS TENUE COMPTE"])
        self.assertEqual(len(exp.get(base + "ledger-lines/").json()["results"]), 1)
        sid = un["results"][0]["id"]
        r = self.post(col, self.u(f"bank/statement-lines/{sid}/create-entry/"), {"account": "6111"})
        self.assertEqual((r.status_code, r.json()["status"]), (200, "DRAFT"))
        self.assertEqual(self.post(col, self.u(f"bank/statement-lines/{sid}/create-entry/"), {"account": "9999"}).status_code, 200)  # idempotent: existing draft returned
        rep = exp.get(base + "report/?as_of=2026-03-31").json()
        self.assertEqual((rep["meta"]["gap"], rep["meta"]["reconciled"]), ("0.00", True))
        self.assertEqual(exp.get(base + "report/?as_of=2030-01-01").status_code, 400)  # no fiscal year there
        self.assertEqual(exp.get(base + "report/?as_of=2026-03-31&statement_balance=abc").status_code, 400)
        mid = BankStatementLine.objects.filter(match__isnull=False).first().match_id
        self.assertEqual(self.post(aud, self.u(f"bank/matches/{mid}/undo/"), {}).status_code, 403)
        self.assertEqual(self.post(col, self.u(f"bank/matches/{mid}/undo/"), {}).json()["lines"], 1)

    def test_report_exports(self):
        import pypdf
        from openpyxl import load_workbook
        self.books()
        self.imported()
        exp = self.as_user(self.expert)
        base = self.u(f"bank/configs/{self.cfg.id}/report/?as_of=2026-03-31")
        pdf = exp.get(base + "&format=pdf")
        self.assertEqual(pdf.status_code, 200)
        text = "\n".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(pdf.content)).pages)
        self.assertIn("rapprochement", text.lower())
        self.assertIn("Banque Test", text)
        ws = load_workbook(io.BytesIO(exp.get(base + "&format=xlsx").content)).active
        self.assertEqual([c.value for c in ws[1]][:2], ["Date", "Nature"])
        csv_ = exp.get(base + "&format=csv").content.decode("utf-8-sig")
        self.assertIn("Solde comptable", csv_)
