// Pure integer-cents & validation helpers for the Paie UI (unit-tested).
import { apiToCents } from "./money";

export interface PayslipSummary {
  id: string; period_id: string; period_label: string; employee_id: string; matricule: string; employee_name: string;
  status: "DRAFT" | "VALIDATED"; parameter_set_name: string; parameter_set_status: string;
  gross_salary: string; gross_taxable: string; cnss_base: string; cnss_employee: string; amo_employee: string;
  cimr_employee: string; frais_pro: string; net_taxable: string; ir_gross: string; family_deduction: string;
  ir_net: string; advances_deducted: string; net_to_pay: string;
  cnss_employer: string; af_employer: string; amo_employer: string; tfp_employer: string; cimr_employer: string;
  employer_cost: string; breakdown: Record<string, string | number>;
}

export const PERIOD_STATUS_LABEL: Record<string, string> = {
  OPEN: "Ouverte", CALCULATED: "Calculée", VALIDATED: "Validée", POSTED: "Comptabilisée",
};

export const PARAM_STATUS_LABEL: Record<string, string> = {
  CHECK: "À CONFIRMER (CHECK)", CONFIRMED: "Confirmé", PLACEHOLDER: "Fictif (tests)",
};

/** True when any parameter set or mapping still carries an unconfirmed status (CHECK / PLACEHOLDER). */
export function hasUnconfirmedParams(items: { status: string }[]): boolean {
  return items.some((x) => x.status !== "CONFIRMED");
}

/** Exact integer-cent totals across a list of payslips (no float drift). */
export function sumPayslips(slips: Pick<PayslipSummary, "gross_salary" | "ir_net" | "net_to_pay" | "employer_cost">[]) {
  let gross = 0, ir = 0, net = 0, cost = 0;
  for (const s of slips) {
    gross += apiToCents(s.gross_salary) || 0;
    ir += apiToCents(s.ir_net) || 0;
    net += apiToCents(s.net_to_pay) || 0;
    cost += apiToCents(s.employer_cost) || 0;
  }
  return { gross, ir, net, cost };
}
