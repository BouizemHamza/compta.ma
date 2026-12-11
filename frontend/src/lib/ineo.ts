// Pure helpers for INEO pre-accounting & CLIENT_USER portal (unit-tested).
import { parseAmount } from "./money";

export const DOC_KINDS: Record<string, string> = {
  PURCHASE_INVOICE: "Facture d'achat",
  SALES_INVOICE: "Facture de vente",
  BANK_STATEMENT: "Relevé bancaire",
  EXPENSE: "Note de frais",
  OTHER: "Autre pièce",
};

export const DOC_STATUSES: Record<string, string> = {
  RECEIVED: "Reçue",
  IN_TREATMENT: "En traitement",
  POSTED: "Comptabilisée",
  REJECTED: "Rejetée",
};

/** True for CLIENT_USER portal-only accounts: they have 'upload' but NOT 'read'. */
export function isPortalOnly(permissions: string[]): boolean {
  return permissions.includes("upload") && !permissions.includes("read");
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} o`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} Ko`;
  return `${(n / (1024 * 1024)).toFixed(2)} Mo`;
}

/** Exact integer-cent check of HT + TVA == TTC (returns gap in cents or null if incomplete). */
export function invoiceGapCents(htStr: string, tvaStr: string, ttcStr: string): number | null {
  const ht = parseAmount(htStr), tva = parseAmount(tvaStr || "0"), ttc = parseAmount(ttcStr);
  if (ht === null || tva === null || ttc === null) return null;
  return (ht + tva) - ttc;
}
