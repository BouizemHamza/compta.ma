import { apiToCents } from "./money";

export interface Amounts { debit: string; credit: string }

/** Totals of the selected lines in integer cents (never floats). diff = debit - credit. */
export function selectionTotals(lines: Amounts[]) {
  const debit = lines.reduce((s, l) => s + apiToCents(l.debit), 0);
  const credit = lines.reduce((s, l) => s + apiToCents(l.credit), 0);
  return { debit, credit, diff: debit - credit };
}

/** Can this selection be lettered? exact balance, or within the tolerance (tolerance in cents, 0 = off). */
export function letterVerdict(count: number, diff: number, toleranceCents: number): { ok: boolean; withEntry: boolean; reason: string } {
  if (count < 2) return { ok: false, withEntry: false, reason: "Sélectionnez au moins deux lignes." };
  if (diff === 0) return { ok: true, withEntry: false, reason: "" };
  if (toleranceCents <= 0) return { ok: false, withEntry: false, reason: "La sélection ne solde pas (aucune tolérance activée)." };
  if (Math.abs(diff) > toleranceCents) return { ok: false, withEntry: false, reason: "L'écart dépasse la tolérance." };
  return { ok: true, withEntry: true, reason: "" };
}

/** Bank matching: signed net of a ledger line ('net' string) against statement amounts, all in cents. */
export function sumCents(values: string[]): number {
  return values.reduce((s, v) => s + apiToCents(v), 0);
}
