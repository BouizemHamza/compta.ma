// Pure logic of the "États financiers" screens (unit-tested). All money is handled in integer cents.
import { apiToCents } from "./money";

export interface StmtLine {
  code: string; label: string; order: number; parent: string; level: number; side: string; role: string;
  formula: string; n: string | null; n1: string | null; error: string | null;
}
export interface StmtCheck { code: string; label: string; ok: boolean; detail: string; expected: string | null; actual: string | null }

export const KIND_TITLES: Record<string, string> = {
  BILAN: "Bilan", CPC: "Compte de produits et charges (CPC)", ESG: "État des soldes de gestion (ESG)",
  TFR: "Tableau de financement (TFR)", FINANCEMENT: "Tableau de financement", ETIC: "ETIC",
};
export const KIND_ROUTES: Record<string, string> = {
  bilan: "BILAN", cpc: "CPC", esg: "ESG", tfr: "TFR", financement: "FINANCEMENT", etic: "ETIC",
};

/** Cents of an API decimal string, null when there is no value (title line, no previous year). */
export function cents(v: string | null | undefined): number | null {
  if (v === null || v === undefined) return null;
  const c = apiToCents(v);
  return Number.isNaN(c) ? null : c;
}

/** N - (N-1) in cents, null as soon as one side is missing. */
export function variation(l: Pick<StmtLine, "n" | "n1">): number | null {
  const a = cents(l.n), b = cents(l.n1);
  return a === null || b === null ? null : a - b;
}

/** Bilan: lines of each side. A line belongs to a side through its `side` field; lines without a side are ignored. */
export function splitSides(lines: StmtLine[]): { actif: StmtLine[]; passif: StmtLine[] } {
  return { actif: lines.filter((l) => l.side === "ACTIF"), passif: lines.filter((l) => l.side === "PASSIF") };
}

export function failedChecks(checks: StmtCheck[]): StmtCheck[] {
  return checks.filter((c) => !c.ok);
}

/** Overall verdict shown in the check panel: null when nothing was computed (no template). */
export function verdict(checks: StmtCheck[]): "ok" | "fail" | null {
  if (!checks.length) return null;
  return failedChecks(checks).length ? "fail" : "ok";
}

// ---------------------------------------------------------------- mapping editor
export interface EditLine { code: string; label: string; order: string; parent: string; side: string; role: string; formula: string }

export const emptyLine = (order: number): EditLine => ({ code: "", label: "", order: String(order), parent: "", side: "", role: "", formula: "" });

const CODE_RE = /^[A-Z][A-Z0-9_]{0,39}$/;
const RESERVED = ["SOLDE_D", "SOLDE_C", "SOLDE", "MVT_D", "MVT_C", "MAX", "MIN", "ABS"];

/** Quick client-side feedback; the SERVER stays the only authority (it parses the formula and detects cycles). */
export function lineProblems(lines: EditLine[]): Record<number, string> {
  const out: Record<number, string> = {};
  const seen = new Map<string, number>();
  const codes = new Set(lines.map((l) => l.code.trim()));
  lines.forEach((l, i) => {
    const code = l.code.trim();
    if (!CODE_RE.test(code) || RESERVED.includes(code)) out[i] = "Code invalide (majuscules, chiffres, _ ; commence par une lettre).";
    else if (seen.has(code)) out[i] = `Code en double (ligne ${(seen.get(code) ?? 0) + 1}).`;
    else if (!l.label.trim()) out[i] = "Libellé obligatoire.";
    else if (l.parent.trim() && !codes.has(l.parent.trim())) out[i] = "Parent inconnu.";
    else if (l.order.trim() !== "" && !/^\d+$/.test(l.order.trim())) out[i] = "Ordre : entier positif.";
    seen.set(code, i);
  });
  return out;
}

export function toPayload(lines: EditLine[]) {
  return lines.map((l) => ({ code: l.code.trim(), label: l.label.trim(), order: l.order.trim() === "" ? null : Number(l.order),
    parent: l.parent.trim(), side: l.side, role: l.role, formula: l.formula.trim() }));
}
