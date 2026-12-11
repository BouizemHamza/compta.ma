import { describe, expect, it } from "vitest";
import { ADVANCED_COLUMNS, BASIC_COLUMNS, balancingSuggestion, canSaveDraft, canValidate, emptyLine, lineErrors,
  nextPosition, setAmount, toPayloadLines, totals } from "./entryGrid";

const L = (account: string, debit = "", credit = "") => ({ ...emptyLine(), account, debit, credit });

describe("totals and balance", () => {
  it("sums without float error", () => {
    const t = totals([L("6111", "0,10"), L("6111", "0,20"), L("4411", "", "0,30")]);
    expect(t).toEqual({ debit: 30, credit: 30, diff: 0 });
  });
  it("suggests the opposite side for the gap", () => {
    expect(balancingSuggestion([L("6111", "100,00")])).toEqual({ side: "credit", cents: 10000 });
    expect(balancingSuggestion([L("4411", "", "55,50")])).toEqual({ side: "debit", cents: 5550 });
    expect(balancingSuggestion([L("6111", "1"), L("4411", "", "1")])).toBeNull();
  });
});

describe("validation", () => {
  it("both sides filled is an error", () => {
    expect(lineErrors([L("6111", "5", "5")])[0]).toMatch(/seul côté/);
  });
  it("missing amount / account / invalid / negative", () => {
    expect(lineErrors([L("6111")])[0]).toMatch(/Montant manquant/);
    expect(lineErrors([L("", "5")])[0]).toMatch(/Compte manquant/);
    expect(lineErrors([L("6111", "abc")])[0]).toMatch(/invalide/);
    expect(lineErrors([L("6111", "-5")])[0]).toMatch(/invalide/);
  });
  it("blank rows are ignored; need 2 lines; validate needs balance", () => {
    const rows = [L("6111", "100"), L("4411", "", "100"), emptyLine()];
    expect(canSaveDraft(rows)).toBe(true);
    expect(canValidate(rows)).toBe(true);
    expect(canSaveDraft([L("6111", "100"), emptyLine()])).toBe(false);
    const unbalanced = [L("6111", "100"), L("4411", "", "90")];
    expect(canSaveDraft(unbalanced)).toBe(true);
    expect(canValidate(unbalanced)).toBe(false);
  });
  it("payload uses decimal strings", () => {
    expect(toPayloadLines([L("6111", "1 234,5"), L("4411", "", "1234.50"), emptyLine()])).toEqual([
      { account: "6111", label: "", debit: "1234.50", credit: "0.00", due_date: null, tax_code: null, third_party: null },
      { account: "4411", label: "", debit: "0.00", credit: "1234.50", due_date: null, tax_code: null, third_party: null },
    ]);
  });
});

describe("navigation", () => {
  it("moves right, skips credit after a debit, adds a row at the end", () => {
    const filledDebit = L("6111", "10");
    expect(nextPosition(BASIC_COLUMNS, 0, 0, 2, filledDebit)).toEqual({ row: 0, col: 1, addRow: false });
    expect(nextPosition(BASIC_COLUMNS, 0, 2, 2, filledDebit)).toEqual({ row: 1, col: 0, addRow: false }); // skips credit
    expect(nextPosition(BASIC_COLUMNS, 1, 2, 2, filledDebit)).toEqual({ row: 2, col: 0, addRow: true });
    const emptyDebit = L("4411");
    expect(nextPosition(BASIC_COLUMNS, 0, 2, 2, emptyDebit)).toEqual({ row: 0, col: 3, addRow: false });
    expect(nextPosition(BASIC_COLUMNS, 0, 3, 1, emptyDebit)).toEqual({ row: 1, col: 0, addRow: true });
  });
  it("advanced columns: after credit continues to due_date", () => {
    expect(nextPosition(ADVANCED_COLUMNS, 0, 3, 1, L("4411", "", "5"))).toEqual({ row: 0, col: 4, addRow: false });
    expect(nextPosition(ADVANCED_COLUMNS, 0, 2, 1, L("6111", "5"))).toEqual({ row: 0, col: 4, addRow: false });
  });
  it("setAmount clears the opposite side", () => {
    expect(setAmount(L("6111", "", "7"), "debit", "5")).toMatchObject({ debit: "5", credit: "" });
    expect(setAmount(L("6111", "5"), "debit", "")).toMatchObject({ debit: "", credit: "" });
  });
});
