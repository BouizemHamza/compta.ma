import { describe, expect, it } from "vitest";
import { hasUnconfirmedParams, sumPayslips } from "./payroll";

describe("payroll UI helpers", () => {
  it("detects unconfirmed CHECK/PLACEHOLDER parameters", () => {
    expect(hasUnconfirmedParams([{ status: "CONFIRMED" }])).toBe(false);
    expect(hasUnconfirmedParams([{ status: "CONFIRMED" }, { status: "CHECK" }])).toBe(true);
    expect(hasUnconfirmedParams([{ status: "PLACEHOLDER" }])).toBe(true);
    expect(hasUnconfirmedParams([])).toBe(false);
  });

  it("sums payslips in integer cents without float drift", () => {
    const t = sumPayslips([
      { gross_salary: "5000.10", ir_net: "120.05", net_to_pay: "4543.05", employer_cost: "6050.20" },
      { gross_salary: "10000.20", ir_net: "1234.55", net_to_pay: "8150.15", employer_cost: "11890.30" },
    ]);
    expect(t).toEqual({ gross: 1500030, ir: 135460, net: 1269320, cost: 1794050 });
  });
});
