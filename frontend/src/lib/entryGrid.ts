import { centsToApi, parseAmount } from "./money";

export interface GridSplit {
  section: string;
  amount: string;
  percentage: string;
}

export interface GridLine {
  account: string;
  label: string;
  debit: string;
  credit: string;
  due_date: string;
  tax_code: string;
  third_party: string;
  currency_code?: string;
  exchange_rate?: string;
  foreign_amount?: string;
  analytic_splits?: GridSplit[];
}

export type Column = "account" | "label" | "debit" | "credit" | "due_date" | "tax_code" | "third_party";

export const BASIC_COLUMNS: Column[] = ["account", "label", "debit", "credit"];
export const ADVANCED_COLUMNS: Column[] = ["account", "label", "debit", "credit", "due_date", "tax_code", "third_party"];

export const emptyLine = (): GridLine => ({
  account: "", label: "", debit: "", credit: "", due_date: "", tax_code: "", third_party: "",
  currency_code: "MAD", exchange_rate: "", foreign_amount: "", analytic_splits: [],
});

export function cents(v: string): number {
  const c = parseAmount(v);
  return c === null ? 0 : c;
}

export function totals(lines: GridLine[]) {
  let debit = 0, credit = 0;
  for (const l of lines) {
    debit += cents(l.debit);
    credit += cents(l.credit);
  }
  return { debit, credit, diff: debit - credit };
}

/** What a NEW line should be pre-filled with so the entry balances: the opposite side of the gap. */
export function balancingSuggestion(lines: GridLine[]): { side: "debit" | "credit"; cents: number } | null {
  const { diff } = totals(lines);
  if (diff === 0) return null;
  return diff > 0 ? { side: "credit", cents: diff } : { side: "debit", cents: -diff };
}

export function isBlank(l: GridLine): boolean {
  return !l.account.trim() && !l.debit.trim() && !l.credit.trim() && !l.label.trim();
}

/** Lines the user actually filled (blank trailing rows are ignored). */
export function filledLines(lines: GridLine[]): GridLine[] {
  return lines.filter((l) => !isBlank(l));
}

/** Per-row error messages (French), index = row in `lines`. */
export function lineErrors(lines: GridLine[]): Record<number, string> {
  const out: Record<number, string> = {};
  lines.forEach((l, i) => {
    if (isBlank(l)) return;
    if (!l.account.trim()) { out[i] = "Compte manquant."; return; }
    const d = parseAmount(l.debit), c = parseAmount(l.credit);
    if (d === null || c === null) { out[i] = "Montant invalide."; return; }
    if (d > 0 && c > 0) { out[i] = "Débit ET crédit renseignés : choisir un seul côté."; return; }
    if (d === 0 && c === 0) { out[i] = "Montant manquant."; }
  });
  return out;
}

/** Can this grid be saved at all (as a draft)? */
export function canSaveDraft(lines: GridLine[]): boolean {
  const f = filledLines(lines);
  return f.length >= 2 && Object.keys(lineErrors(lines)).length === 0;
}

export function canValidate(lines: GridLine[]): boolean {
  return canSaveDraft(lines) && totals(filledLines(lines)).diff === 0;
}

export function toPayloadLines(lines: GridLine[]) {
  return filledLines(lines).map((l) => {
    const out: Record<string, unknown> = {
      account: l.account.trim(),
      label: l.label,
      debit: centsToApi(cents(l.debit)),
      credit: centsToApi(cents(l.credit)),
      due_date: l.due_date || null,
      tax_code: l.tax_code || null,
      third_party: l.third_party || null,
    };
    const ccy = (l.currency_code || "MAD").trim().toUpperCase();
    if (ccy && ccy !== "MAD") {
      const fa = parseAmount(l.foreign_amount ?? "");
      out.currency_code = ccy;
      out.exchange_rate = (l.exchange_rate ?? "").replace(",", ".").trim();
      out.foreign_amount = fa !== null ? centsToApi(fa) : (l.foreign_amount ?? "").trim();
    }
    if (l.analytic_splits && l.analytic_splits.length > 0) {
      out.analytic_splits = l.analytic_splits.map((s) => {
        const a = parseAmount(s.amount);
        return a !== null && a > 0
          ? { section: s.section, amount: centsToApi(a) }
          : { section: s.section, percentage: s.percentage.replace(",", ".").trim() };
      });
    }
    return out;
  });
}

/** Enter-key navigation. After debit we skip credit when debit has an amount (and vice versa);
 *  Enter on the last cell of the last row asks for a new row. */
export function nextPosition(cols: Column[], row: number, col: number, rowCount: number, line: GridLine):
  { row: number; col: number; addRow: boolean } {
  let c = col + 1;
  const name = cols[col];
  if (name === "debit" && cents(line.debit) > 0) c = cols.indexOf("credit") + 1;
  if (c >= cols.length) {
    return row + 1 >= rowCount ? { row: row + 1, col: 0, addRow: true } : { row: row + 1, col: 0, addRow: false };
  }
  return { row, col: c, addRow: false };
}

/** Set one side and clear the opposite side (a line has exactly one side). */
export function setAmount(line: GridLine, side: "debit" | "credit", value: string): GridLine {
  const other = side === "debit" ? "credit" : "debit";
  return value.trim() !== "" ? { ...line, [side]: value, [other]: "" } : { ...line, [side]: value };
}
