import { describe, expect, it } from "vitest";
import { letterVerdict, selectionTotals, sumCents } from "./lettering";

describe("lettering helpers", () => {
  it("totals in cents without float drift", () => {
    const t = selectionTotals([{ debit: "1000.00", credit: "0.00" }, { debit: "0.00", credit: "998.50" }]);
    expect(t).toEqual({ debit: 100000, credit: 99850, diff: 150 });
    expect(selectionTotals([{ debit: "0.10", credit: "0.00" }, { debit: "0.20", credit: "0.00" }]).debit).toBe(30);
  });
  it("verdict: exact, tolerance, refusals", () => {
    expect(letterVerdict(2, 0, 0).ok).toBe(true);
    expect(letterVerdict(1, 0, 0).ok).toBe(false);
    expect(letterVerdict(2, 150, 200)).toMatchObject({ ok: true, withEntry: true });
    expect(letterVerdict(2, -200, 200).ok).toBe(true);
    expect(letterVerdict(2, 201, 200).ok).toBe(false);
    expect(letterVerdict(2, 150, 0).ok).toBe(false);
  });
  it("sums signed bank amounts", () => {
    expect(sumCents(["-200.00", "-300.00"])).toBe(-50000);
    expect(sumCents(["800.00"])).toBe(80000);
  });
});
