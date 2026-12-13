"""Step 9: pure payroll calculation engine tests — 15 hand-computed golden payslips + formula rubrics + net-to-gross.

IMPORTANT: Uses a clearly labelled PLACEHOLDER parameter set (rates matching docs/REFERENCE_DATA_STATUS.md 2026
CHECK values for human verification, NOT confirmed official law). Every figure is hand-computed in comments."""
from datetime import date
from decimal import Decimal as D

from django.test import SimpleTestCase, TestCase

from core.tests import make_company
from ledger.errors import LedgerError

from . import engine, seed, services
from .models import PayrollParameterSet

# Clearly labelled PLACEHOLDER parameter set for golden unit tests
PLACEHOLDER_PARAMS = engine.ParameterInput(
    cnss_employee_rate=D("4.48"), cnss_employer_rate=D("8.98"), cnss_ceiling=D("6000.00"),
    af_employer_rate=D("6.40"), amo_employee_rate=D("2.26"), amo_employer_rate=D("4.11"),
    tfp_employer_rate=D("1.60"), smig_monthly=D("3111.39"),
    working_days_per_month=26, working_hours_per_month=D("191.00"),
    frais_pro_rate_low=D("35.00"), frais_pro_threshold_annual=D("78000.00"),
    frais_pro_rate_high=D("25.00"), frais_pro_cap_annual=D("35000.00"),
    family_deduction_monthly=D("50.00"), family_deduction_max_persons=6,
    ir_method="ANNUAL",
    ir_brackets=(
        engine.Bracket(D("40000.00"), D("0.00"), D("0.00")),
        engine.Bracket(D("60000.00"), D("10.00"), D("4000.00")),
        engine.Bracket(D("80000.00"), D("20.00"), D("10000.00")),
        engine.Bracket(D("100000.00"), D("30.00"), D("18000.00")),
        engine.Bracket(D("180000.00"), D("34.00"), D("22000.00")),
        engine.Bracket(None, D("37.00"), D("27400.00")),
    ),
    anciennete_scale=(
        engine.AncienneteTier(2, D("5.00")), engine.AncienneteTier(5, D("10.00")),
        engine.AncienneteTier(12, D("15.00")), engine.AncienneteTier(20, D("20.00")),
        engine.AncienneteTier(25, D("25.00")),
    ),
)

JAN_START, JAN_END = date(2026, 1, 1), date(2026, 1, 31)


def calc(base, *, hire=JAN_START, deps=0, cimr_e="0", cimr_p="0", els=(), var=None, params=PLACEHOLDER_PARAMS):
    emp = engine.EmployeeInput(base_salary=D(base), hire_date=hire, dependents_count=deps,
                               cimr_rate_employee=D(cimr_e), cimr_rate_employer=D(cimr_p), elements=els)
    return engine.calculate_payslip(emp, var or engine.VariableInput(), params, JAN_START, JAN_END)


class GoldenPayslipTests(SimpleTestCase):
    def test_01_below_cnss_ceiling_zero_ir(self):
        # base=3500: CNSS=156.80, AMO=79.10, fp_base=3264.10, fp(35%)=1142.44, sni=2121.66 (annual 25459.92 <=40k -> IR 0)
        # net=3264.10; pat: CNSS=314.30, AF=224.00, AMO=143.85, TFP=56.00 -> employer_cost=4238.15
        r = calc("3500.00")
        self.assertEqual((r.cnss_base, r.cnss_employee, r.amo_employee), (D("3500.00"), D("156.80"), D("79.10")))
        self.assertEqual((r.frais_pro, r.net_taxable, r.ir_net, r.net_to_pay),
                         (D("1142.44"), D("2121.66"), D("0.00"), D("3264.10")))
        self.assertEqual((r.cnss_employer, r.af_employer, r.amo_employer, r.tfp_employer, r.employer_cost),
                         (D("314.30"), D("224.00"), D("143.85"), D("56.00"), D("4238.15")))

    def test_02_at_cnss_ceiling_10pct_ir(self):
        # base=6000: CNSS=268.80, AMO=135.60, fp_base=5595.60, fp(35%)=1958.46, sni=3637.14 (ann 43645.68 -> 10% -4000 = 364.568/12 = 30.38)
        r = calc("6000.00")
        self.assertEqual((r.cnss_base, r.cnss_employee, r.amo_employee, r.frais_pro),
                         (D("6000.00"), D("268.80"), D("135.60"), D("1958.46")))
        self.assertEqual((r.net_taxable, r.ir_gross, r.ir_net, r.net_to_pay),
                         (D("3637.14"), D("30.38"), D("30.38"), D("5565.22")))

    def test_03_frais_pro_at_78000_threshold_stays_35pct(self):
        # base=6500 (ann 78000 <= 78000 -> 35%): CNSS capped 268.80, AMO=146.90, fp_base=6084.30, fp=2129.51
        # sni=3954.79 (ann 47457.48 -> 745.748/12 = 62.15), net=6022.15
        r = calc("6500.00")
        self.assertEqual((r.cnss_base, r.frais_pro, r.ir_net, r.net_to_pay),
                         (D("6000.00"), D("2129.51"), D("62.15"), D("6022.15")))

    def test_04_frais_pro_above_78000_drops_to_25pct(self):
        # base=6600 (ann 79200 > 78000 -> 25%): CNSS=268.80, AMO=149.16, fp_base=6182.04, fp=1545.51
        # sni=4636.53 (ann 55638.36 -> 1563.836/12 = 130.32), net=6051.72
        r = calc("6600.00")
        self.assertEqual((r.frais_pro, r.net_taxable, r.ir_net, r.net_to_pay),
                         (D("1545.51"), D("4636.53"), D("130.32"), D("6051.72")))

    def test_05_ir_bracket_20pct(self):
        # base=8000: CNSS=268.80, AMO=180.80, fp_base=7550.40, fp=1887.60, sni=5662.80 (ann 67953.60 -> 20% -10k = 3590.72/12 = 299.23)
        r = calc("8000.00")
        self.assertEqual((r.net_taxable, r.ir_net, r.net_to_pay), (D("5662.80"), D("299.23"), D("7251.17")))

    def test_06_ir_bracket_30pct(self):
        # base=10000: CNSS=268.80, AMO=226.00, fp_base=9505.20, fp=2376.30, sni=7128.90 (ann 85546.80 -> 30% -18k = 7664.04/12 = 638.67)
        r = calc("10000.00")
        self.assertEqual((r.net_taxable, r.ir_net, r.net_to_pay), (D("7128.90"), D("638.67"), D("8866.53")))

    def test_07_ir_bracket_34pct_and_frais_pro_at_cap(self):
        # base=15000: CNSS=268.80, AMO=339.00, fp_base=14392.20, 25%=3598.05 capped at 35000/12=2916.67
        # sni=11475.53 (ann 137706.36 -> 34% -22k = 24820.1624/12 = 2068.35), net=12323.85
        r = calc("15000.00")
        self.assertEqual((r.frais_pro, r.net_taxable, r.ir_net, r.net_to_pay),
                         (D("2916.67"), D("11475.53"), D("2068.35"), D("12323.85")))

    def test_08_ir_bracket_37pct_top(self):
        # base=25000: CNSS=268.80, AMO=565.00, fp_base=24166.20, fp=2916.67 (cap), sni=21249.53
        # ann 254994.36 -> 37% -27400 = 66947.9132/12 = 5578.99, net=18587.21
        r = calc("25000.00")
        self.assertEqual((r.frais_pro, r.net_taxable, r.ir_net, r.net_to_pay),
                         (D("2916.67"), D("21249.53"), D("5578.99"), D("18587.21")))

    def test_09_family_deduction_3_persons(self):
        # base=10000, 3 deps -> ir_gross=638.67, fam=150.00, ir_net=488.67, net=9016.53
        r = calc("10000.00", deps=3)
        self.assertEqual((r.ir_gross, r.family_deduction, r.ir_net, r.net_to_pay),
                         (D("638.67"), D("150.00"), D("488.67"), D("9016.53")))

    def test_10_family_deduction_6_and_cap(self):
        # base=10000, 6 deps -> fam=300.00; 8 deps also capped at 6 -> fam=300.00, ir_net=338.67, net=9166.53
        r6 = calc("10000.00", deps=6)
        r8 = calc("10000.00", deps=8)
        self.assertEqual((r6.family_deduction, r6.ir_net, r6.net_to_pay), (D("300.00"), D("338.67"), D("9166.53")))
        self.assertEqual((r8.family_deduction, r8.ir_net, r8.net_to_pay), (D("300.00"), D("338.67"), D("9166.53")))

    def test_11_overtime_25_50_100_tiers(self):
        # base=3820 (hourly=20.00 exact): 4h@25%=100 + 2h@50%=60 + 1h@100%=40 -> gross=4020.00
        # CNSS=180.10, AMO=90.85, fp_base=3749.05, fp=1312.17, sni=2436.88 -> IR 0, net=3749.05
        v = engine.VariableInput(overtime_25_hours=D("4"), overtime_50_hours=D("2"), overtime_100_hours=D("1"))
        r = calc("3820.00", var=v)
        self.assertEqual((r.gross_salary, r.cnss_employee, r.amo_employee, r.ir_net, r.net_to_pay),
                         (D("4020.00"), D("180.10"), D("90.85"), D("0.00"), D("3749.05")))

    def test_12_anciennete_and_cimr(self):
        # base=10000, hired 2020-01-01 (6 yrs -> 10% = 1000), CIMR 3%/3%: gross=11000, CNSS=268.80, AMO=248.60, CIMR=330
        # fp_base=10152.60, fp=2538.15, sni=7614.45 (ann 91373.40 -> 30% -18k = 9412.02/12 = 784.34), net=9368.26
        r = calc("10000.00", hire=date(2020, 1, 1), cimr_e="3.00", cimr_p="3.00")
        self.assertEqual((r.gross_salary, r.cimr_employee, r.cimr_employer, r.ir_net, r.net_to_pay),
                         (D("11000.00"), D("330.00"), D("330.00"), D("784.34"), D("9368.26")))

    def test_13_mid_month_hire_prorata(self):
        # base=6200, hired 2026-01-16 (16/31 days = 3200.00 exact): CNSS=143.36, AMO=72.32, net=2984.32
        r = calc("6200.00", hire=date(2026, 1, 16))
        self.assertEqual((r.gross_salary, r.cnss_employee, r.amo_employee, r.ir_net, r.net_to_pay),
                         (D("3200.00"), D("143.36"), D("72.32"), D("0.00"), D("2984.32")))

    def test_14_unpaid_absence(self):
        # base=5200, 2/26 unpaid absence = 400.00 -> gross=4800.00, CNSS=215.04, AMO=108.48, IR=0, net=4476.48
        r = calc("5200.00", var=engine.VariableInput(unpaid_absence_days=D("2")))
        self.assertEqual((r.gross_salary, r.cnss_employee, r.amo_employee, r.ir_net, r.net_to_pay),
                         (D("4800.00"), D("215.04"), D("108.48"), D("0.00"), D("4476.48")))

    def test_15_advance_repayment_and_stc(self):
        # base=5000 + stc_leave=1000 (taxable/CNSS) + stc_severance_exempt=4000 (exempt) -> gross=10000, taxable/CNSS=6000
        # Same cotisations/IR as payslip #2 (268.80, 135.60, 30.38) - advance 500 = 9065.22
        v = engine.VariableInput(advance_deduction=D("500.00"), is_stc=True,
                                 stc_leave_indemnity=D("1000.00"), stc_severance_exempt=D("4000.00"))
        r = calc("5000.00", var=v)
        self.assertEqual((r.gross_salary, r.gross_taxable, r.ir_net, r.advances_deducted, r.net_to_pay),
                         (D("10000.00"), D("6000.00"), D("30.38"), D("500.00"), D("9065.22")))

    def test_safe_formula_rubric_and_rejection_of_unsafe_input(self):
        el = engine.ElementInput(code="P10", label="Prime 10%", kind="PRIME", formula="BASE * 0.10")
        r = calc("5000.00", els=(el,))
        self.assertEqual(r.gross_salary, D("5500.00"))
        with self.assertRaises(LedgerError):
            engine.eval_rubric_formula("__import__('os').system('x')", {"BASE": D("5000")})
        with self.assertRaises(LedgerError):
            engine.eval_rubric_formula("SOLDE_D(6111)", {"BASE": D("5000")})

    def test_net_to_gross_reverse_simulation_round_trip(self):
        for target in (D("4500.00"), D("8000.00"), D("15000.00")):
            with self.subTest(target=target):
                emp = engine.EmployeeInput(base_salary=D("0"), hire_date=JAN_START, dependents_count=1)
                sim = engine.simulate_net_to_gross(target, emp, engine.VariableInput(), PLACEHOLDER_PARAMS, JAN_START, JAN_END)
                self.assertTrue(sim["within_tolerance"], sim)
                self.assertLessEqual(abs(sim["achieved_net"] - target), D("0.01"))
                # Verify round trip directly
                recheck = calc(str(sim["base_salary"]), deps=1)
                self.assertEqual(recheck.net_to_pay, sim["achieved_net"])


class ReferenceData2026Tests(TestCase):
    """Tests for sourced 2026 IR (CGI 2026), CNSS (ACAPS + CHECK branches), and CIMR 2025 reference data."""

    def setUp(self):
        self.company = make_company()
        self.ps = seed.seed_parameter_set(self.company)
        self.params = services.to_parameter_input(self.ps)

    def test_ir_2026_brackets_and_boundary_continuity(self):
        expected = [
            ("40000.00", "0.00", "0.00"),
            ("60000.00", "10.00", "4000.00"),
            ("80000.00", "20.00", "10000.00"),
            ("100000.00", "30.00", "18000.00"),
            ("180000.00", "34.00", "22000.00"),
            (None, "37.00", "27400.00"),
        ]
        got = [(b["up_to"], b["rate"], b["deduction"]) for b in seed.IR_2026_ANNUAL]
        self.assertEqual(got, expected)
        self.assertEqual(seed.REFERENCE_STATUS_2026["ir_brackets"]["status"], PayrollParameterSet.Status.CONFIRMED)
        self.assertIn("JO n°7465 bis", seed.REFERENCE_STATUS_2026["ir_brackets"]["citation"])

        # Continuity invariant: tax(R) = R * rate - deduction must match on both sides of every boundary
        brackets = self.params.ir_brackets
        for prev_b, next_b in zip(brackets, brackets[1:]):
            bound = prev_b.up_to
            tax_left = bound * prev_b.rate / D("100") - prev_b.deduction
            tax_right = bound * next_b.rate / D("100") - next_b.deduction
            self.assertEqual(tax_left, tax_right, f"Discontinuity at {bound}")

    def test_cnss_branches_statuses_and_totals(self):
        br = seed.CNSS_2026_BRANCHES
        # CONFIRMED branches (ACAPS)
        self.assertEqual((br["allocations_familiales"]["employer_rate"], br["allocations_familiales"]["employee_rate"],
                          br["allocations_familiales"]["ceiling"], br["allocations_familiales"]["status"]),
                         (D("6.400"), D("0.000"), None, PayrollParameterSet.Status.CONFIRMED))
        self.assertEqual((br["prestations_court_terme"]["employer_rate"], br["prestations_court_terme"]["employee_rate"],
                          br["prestations_court_terme"]["ceiling"], br["prestations_court_terme"]["status"]),
                         (D("1.050"), D("0.520"), D("6000.00"), PayrollParameterSet.Status.CONFIRMED))
        self.assertEqual((br["prestations_long_terme"]["employer_rate"], br["prestations_long_terme"]["employee_rate"],
                          br["prestations_long_terme"]["ceiling"], br["prestations_long_terme"]["status"]),
                         (D("7.930"), D("3.960"), D("6000.00"), PayrollParameterSet.Status.CONFIRMED))
        # CHECK branches (convergent secondary sources, no primary decree)
        for key, pat, sal, cap in (
            ("amo", D("4.110"), D("2.260"), None),
            ("ipe", D("0.380"), D("0.190"), D("6000.00")),
            ("formation_professionnelle", D("1.600"), D("0.000"), None),
        ):
            self.assertEqual((br[key]["employer_rate"], br[key]["employee_rate"], br[key]["ceiling"], br[key]["status"]),
                             (pat, sal, cap, PayrollParameterSet.Status.CHECK))

        # Seeded parameter set reflects confirmed capped total (1.05+7.93=8.98 / 0.52+3.96=4.48) and stays CHECK overall
        self.assertEqual((self.ps.cnss_employer_rate, self.ps.cnss_employee_rate, self.ps.cnss_ceiling),
                         (D("8.980"), D("4.480"), D("6000.00")))
        self.assertEqual((self.ps.af_employer_rate, self.ps.amo_employer_rate, self.ps.amo_employee_rate, self.ps.tfp_employer_rate),
                         (D("6.400"), D("4.110"), D("2.260"), D("1.600")))
        self.assertEqual(self.ps.status, PayrollParameterSet.Status.CHECK)
        self.assertLessEqual(len(seed.SOURCE_NOTE_2026), 400)

    def test_cimr_2025_reference_parameters(self):
        cimr = seed.CIMR_2025_PARAMETERS
        self.assertEqual(cimr["exercice"], 2025)
        self.assertEqual(cimr["status"], PayrollParameterSet.Status.CONFIRMED)
        self.assertEqual(cimr["salaire_reference"]["value"], D("32.22"))
        self.assertEqual(cimr["valeur_point_liquidation"]["value"], D("19.33"))
        self.assertEqual(cimr["valeur_point_service"]["value"], D("13.54"))
        self.assertEqual(cimr["revalorisation_option_capital"]["value"], D("3.00"))

    def test_frais_pro_78000_threshold_on_seeded_2026_params(self):
        # CGI 2026 Art. 59-I: <= 78 000 MAD/yr (6 500 MAD/mo) -> 35%; > 78 000 MAD/yr -> 25%; cap 35 000/yr
        self.assertEqual((self.ps.frais_pro_rate_low, self.ps.frais_pro_threshold_annual,
                          self.ps.frais_pro_rate_high, self.ps.frais_pro_cap_annual),
                         (D("35.000"), D("78000.00"), D("25.000"), D("35000.00")))
        r_at = calc("6500.00", params=self.params)
        r_above = calc("6500.01", params=self.params)
        self.assertEqual(r_at.breakdown["fp_rate"], "35.00")
        self.assertEqual(r_at.frais_pro, D("2129.51"))
        self.assertEqual(r_above.breakdown["fp_rate"], "25.00")
        # fp_base = 6500.01 - 268.80 - 146.90 = 6084.31 -> 25% = 1521.08
        self.assertEqual(r_above.frais_pro, D("1521.08"))

    def test_seeded_2026_gross_10000_mad_per_month(self):
        # 10 000 MAD/mo: CNSS capped @ 6 000 -> sal 268.80 (CT 31.20 + LT 237.60), pat 538.80 (CT 63.00 + LT 475.80)
        # Uncapped: AF pat 640.00, AMO sal 226.00 / pat 411.00, TFP pat 160.00
        # Annual gross 120 000 > 78 000 -> fp 25% of (10000 - 268.80 - 226.00 = 9505.20) = 2376.30 (<= cap 2916.67)
        # Net taxable = 7128.90 (annual 85546.80 -> 30% - 18000 = 7664.04 / 12 = 638.67)
        # Net to pay = 8866.53; Employer cost = 10000 + 538.80 + 640 + 411 + 160 = 11749.80
        r = calc("10000.00", params=self.params)
        self.assertEqual((r.cnss_base, r.cnss_employee, r.cnss_employer), (D("6000.00"), D("268.80"), D("538.80")))
        self.assertEqual((r.af_employer, r.amo_employee, r.amo_employer, r.tfp_employer),
                         (D("640.00"), D("226.00"), D("411.00"), D("160.00")))
        self.assertEqual((r.frais_pro, r.net_taxable, r.ir_gross, r.ir_net, r.net_to_pay, r.employer_cost),
                         (D("2376.30"), D("7128.90"), D("638.67"), D("638.67"), D("8866.53"), D("11749.80")))
        # Art. 74 family deduction: 50 MAD/mo per dependent (600/yr), capped at 6 dependents (300/mo = 3600/yr)
        r6 = calc("10000.00", deps=6, params=self.params)
        r7 = calc("10000.00", deps=7, params=self.params)
        self.assertEqual((r6.family_deduction, r6.ir_net), (D("300.00"), D("338.67")))
        self.assertEqual((r7.family_deduction, r7.ir_net), (D("300.00"), D("338.67")))

    def test_seeded_2026_gross_50000_mad_per_month(self):
        # 50 000 MAD/mo: CNSS capped @ 6 000 -> sal 268.80, pat 538.80
        # Uncapped: AF pat 3200.00, AMO sal 1130.00 / pat 2055.00, TFP pat 800.00
        # fp_base = 50000 - 268.80 - 1130.00 = 48601.20; 25% = 12150.30 capped at 35000/12 = 2916.67
        # Net taxable = 45684.53 (annual 548214.36 -> 37% - 27400 = 175439.3132 / 12 = 14619.94)
        # Net to pay = 50000 - 268.80 - 1130.00 - 14619.94 = 33981.26
        # Employer cost = 50000 + 538.80 + 3200 + 2055 + 800 = 56593.80
        r = calc("50000.00", params=self.params)
        self.assertEqual((r.cnss_base, r.cnss_employee, r.cnss_employer), (D("6000.00"), D("268.80"), D("538.80")))
        self.assertEqual((r.af_employer, r.amo_employee, r.amo_employer, r.tfp_employer),
                         (D("3200.00"), D("1130.00"), D("2055.00"), D("800.00")))
        self.assertEqual((r.frais_pro, r.net_taxable, r.ir_gross, r.ir_net, r.net_to_pay, r.employer_cost),
                         (D("2916.67"), D("45684.53"), D("14619.94"), D("14619.94"), D("33981.26"), D("56593.80")))
