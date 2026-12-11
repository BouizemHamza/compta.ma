"""Step 7: formula parser unit tests (no database needed for the pure parser tests)."""
from decimal import Decimal as D

from django.test import SimpleTestCase

from ledger.errors import LedgerError

from . import formula as fx
from .mapping import validate_lines


class FakeBal:
    """account code -> (debit, credit)"""
    def __init__(self, rows):
        self.rows = rows

    def value(self, func, specs):
        total = D("0")
        for code, (d, c) in self.rows.items():
            if not any(fx.spec_matches(s, code) for s in specs):
                continue
            net = d - c
            total += {"SOLDE_D": max(net, D("0")), "SOLDE_C": max(-net, D("0")), "SOLDE": net, "MVT_D": d, "MVT_C": c}[func]
        return total


def ev(text, rows=None, refs=None):
    bal = FakeBal(rows or {})
    return fx.evaluate(fx.parse(text), resolve_ref=lambda n: (refs or {})[n], account_value=bal.value)


ROWS = {"2111": (D("1000"), D("0")), "2112": (D("500"), D("0")), "2119": (D("0"), D("200")),
        "2811": (D("0"), D("300")), "3421": (D("700"), D("100")), "7111": (D("0"), D("900"))}


class ParserTests(SimpleTestCase):
    def test_arithmetic_precedence_and_parentheses(self):
        self.assertEqual(ev("2 + 3 * 4"), D("14"))          # 3*4 = 12, + 2
        self.assertEqual(ev("(2 + 3) * 4"), D("20"))
        self.assertEqual(ev("10 - 4 - 3"), D("3"))          # left associative: (10-4)-3
        self.assertEqual(ev("-5 + 2"), D("-3"))
        self.assertEqual(ev("2 * -3"), D("-6"))
        self.assertEqual(ev("7 / 2"), D("3.5"))
        self.assertEqual(ev("1.5 + 0.25"), D("1.75"))

    def test_account_functions_golden(self):
        # SOLDE_D(211-219): 2111 D1000, 2112 D500 -> 1500 ; 2119 is a credit balance (200) -> excluded from SOLDE_D
        self.assertEqual(ev("SOLDE_D(211-219)", ROWS), D("1500"))
        # SOLDE_C(211-219) = 200 (only 2119)
        self.assertEqual(ev("SOLDE_C(211-219)", ROWS), D("200"))
        # signed: 1000 + 500 - 200 = 1300
        self.assertEqual(ev("SOLDE(211-219)", ROWS), D("1300"))
        # prefix: 21 and 28 (D 1500 - C 200 - C 300 = 1000 signed)
        self.assertEqual(ev("SOLDE(21, 28)", ROWS), D("1000"))
        # nets of 3421: D700 C100 -> SOLDE_D 600 ; MVT_D 700 ; MVT_C 100
        self.assertEqual((ev("SOLDE_D(3421)", ROWS), ev("MVT_D(3421)", ROWS), ev("MVT_C(3421)", ROWS)),
                         (D("600"), D("700"), D("100")))
        # composite: net immobilisations = SOLDE_D(21) - SOLDE_C(21) - SOLDE_C(28) = 1500 - 200 - 300 = 1000
        self.assertEqual(ev("SOLDE_D(21) - SOLDE_C(21) - SOLDE_C(28)", ROWS), D("1000"))

    def test_range_matching_is_by_prefix_and_inclusive(self):
        self.assertTrue(fx.spec_matches(("211", "219"), "2119"))
        self.assertTrue(fx.spec_matches(("211", "219"), "211"))
        self.assertFalse(fx.spec_matches(("211", "219"), "2201"))
        self.assertFalse(fx.spec_matches(("211", "219"), "21"))       # shorter than the bound: no match
        self.assertTrue(fx.spec_matches(("7", "7"), "7111"))

    def test_generic_functions_and_references(self):
        self.assertEqual(ev("MAX(3, 9, 4)"), D("9"))
        self.assertEqual(ev("MIN(3, 9, 4)"), D("3"))
        self.assertEqual(ev("ABS(-12.5)"), D("12.5"))
        self.assertEqual(ev("A + B * 2", refs={"A": D("1"), "B": D("5")}), D("11"))

    def test_division_by_zero_is_a_formula_error(self):
        with self.assertRaises(fx.FormulaError):
            ev("5 / 0")
        with self.assertRaises(fx.FormulaError):
            ev("5 / (3 - 3)")

    def test_rounding_half_up_to_cents(self):
        self.assertEqual(fx.round_cents(D("2.675")), D("2.68"))
        self.assertEqual(fx.round_cents(D("1") / D("3")), D("0.33"))

    def test_malicious_and_invalid_input_is_rejected(self):
        bad = [
            "__import__('os').system('x')", "eval('1')", "exec('1')", "1; DROP TABLE ledger_entry",
            "SOLDE_D('211')", "SOLDE_D(211) ** 2", "a.b", "A.B", "SOLDE_D(21x)", "[1]", "{1}", "1 if 2 else 3",
            "lambda: 1", "SOLDE_D(211-21)", "SOLDE_D(219-211)", "SOLDE_D()", "SOLDE_D(1, )", "UNKNOWN(1)", "ABS(1, 2)",
            "SOLDE_D", "1 +", "* 2", "(1", "1)", "", "   ", "1 2", "SOLDE_D(2) SOLDE_C(3)", "'abc'", "1e5", "0x10",
            "SOLDE_D(12345678901)", "x" * 3000, "a-b-", "$1", "1 # comment", "1 -- 2 /* x */",
            "SOLDE_D(1+2)", "MAX(SOLDE_D(1), )",
        ]
        for text in bad:
            with self.subTest(text=text[:40]):
                with self.assertRaises(fx.FormulaError):
                    fx.parse(text)

    def test_nesting_depth_is_bounded(self):
        with self.assertRaises(fx.FormulaError):
            fx.parse("(" * 200 + "1" + ")" * 200)
        with self.assertRaises(fx.FormulaError):
            fx.parse("-" * 200 + "1")  # unary chain also bounded

    def test_lowercase_and_reserved_names_are_not_references(self):
        with self.assertRaises(fx.FormulaError):
            fx.parse("abc + 1")
        with self.assertRaises(fx.FormulaError):
            fx.parse("SOLDE_D + 1")

    def test_account_specs_and_refs_extraction(self):
        node = fx.parse("SOLDE_D(211-219, 22) - X + MAX(Y, MVT_C(7))")
        self.assertEqual(fx.refs_of(node), {"X", "Y"})
        self.assertEqual(fx.account_specs_of(node),
                         [("SOLDE_D", ("211", "219")), ("SOLDE_D", ("22", "22")), ("MVT_C", ("7", "7"))])


class ValidateLinesTests(SimpleTestCase):
    def L(self, code, formula="", parent="", **kw):
        return {"code": code, "label": code.title(), "formula": formula, "parent": parent, **kw}

    def test_valid_set(self):
        validate_lines([self.L("A", "SOLDE_D(2)"), self.L("B", "A * 2"), self.L("H", "", parent="")])

    def test_circular_reference_is_rejected(self):
        with self.assertRaisesMessage(LedgerError, "Référence circulaire"):
            validate_lines([self.L("A", "B + 1"), self.L("B", "A + 1")])
        with self.assertRaisesMessage(LedgerError, "Référence circulaire"):
            validate_lines([self.L("A", "A + 1")])
        with self.assertRaisesMessage(LedgerError, "Référence circulaire"):
            validate_lines([self.L("A", "B"), self.L("B", "C"), self.L("C", "A")])

    def test_unknown_reference_duplicate_and_bad_codes(self):
        with self.assertRaisesMessage(LedgerError, "ligne inconnue"):
            validate_lines([self.L("A", "ZZZ + 1")])
        with self.assertRaisesMessage(LedgerError, "en double"):
            validate_lines([self.L("A"), self.L("A")])
        for code in ("a", "1A", "SOLDE_D", "MAX", "A-B", ""):
            with self.subTest(code=code):
                with self.assertRaises(LedgerError):
                    validate_lines([self.L(code)])

    def test_parent_cycle_and_unknown_parent(self):
        with self.assertRaisesMessage(LedgerError, "Hiérarchie circulaire"):
            validate_lines([self.L("A", parent="B"), self.L("B", parent="A")])
        with self.assertRaisesMessage(LedgerError, "parent inconnu"):
            validate_lines([self.L("A", parent="NOPE")])

    def test_invalid_side_role_and_formula(self):
        with self.assertRaises(LedgerError):
            validate_lines([self.L("A", side="X")])
        with self.assertRaises(LedgerError):
            validate_lines([self.L("A", role="X")])
        with self.assertRaisesMessage(LedgerError, "formule invalide"):
            validate_lines([self.L("A", "__import__('os')")])
