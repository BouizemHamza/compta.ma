// All money arithmetic is done in integer cents. Never use floating point for sums.
const MAX_CENTS = 999_999_999_999_999; // NUMERIC(15,2)

/** Parse user input ("1 234,50", "1234.5", "1.234,50", "1,234.50") to integer cents.
 *  Returns null when invalid. Negative numbers are rejected on purpose (debit/credit are positive).
 *  A single separator followed by exactly 3 digits is a thousands separator (an amount never has 3 decimals). */
export function parseAmount(input: string): number | null {
  let s = input.replace(/[\s  ]/g, "");
  if (s === "") return 0;
  if (!/^[0-9.,]+$/.test(s)) return null;
  const lastDot = s.lastIndexOf("."), lastComma = s.lastIndexOf(",");
  let decSep: "." | "," | null = null;
  if (lastDot >= 0 && lastComma >= 0) {
    decSep = lastDot > lastComma ? "." : ",";
  } else if (lastDot >= 0 || lastComma >= 0) {
    const sep = (lastDot >= 0 ? "." : ",") as "." | ",";
    const count = s.split(sep).length - 1;
    const after = s.length - s.lastIndexOf(sep) - 1;
    if (count === 1 && after !== 3) decSep = sep;
  }
  let intPart = s, frac = "";
  if (decSep) {
    const i = s.lastIndexOf(decSep);
    intPart = s.slice(0, i);
    frac = s.slice(i + 1);
    if (intPart.includes(decSep)) return null; // two decimal separators
  }
  // whatever separators remain in the integer part are thousands separators: strict groups of 3
  if (/[.,]/.test(intPart) && !/^\d{1,3}([.,]\d{3})+$/.test(intPart)) return null;
  intPart = intPart.replace(/[.,]/g, "");
  if (frac.length > 2 || /[.,]/.test(frac)) return null;
  if (intPart === "" && frac === "") return null;
  if (intPart.length > 13) return null;
  const cents = Number(intPart || "0") * 100 + Number((frac + "00").slice(0, 2));
  if (!Number.isSafeInteger(cents) || cents > MAX_CENTS) return null;
  return cents;
}

/** 123450 -> "1 234,50" (non-breaking space as thousands separator). */
export function formatCents(cents: number): string {
  const neg = cents < 0;
  const abs = Math.abs(cents);
  const int = Math.floor(abs / 100).toString().replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  const frac = (abs % 100).toString().padStart(2, "0");
  return `${neg ? "-" : ""}${int},${frac}`;
}

/** 123450 -> "1234.50" for the API (decimal string). */
export function centsToApi(cents: number): string {
  const neg = cents < 0;
  const abs = Math.abs(cents);
  return `${neg ? "-" : ""}${Math.floor(abs / 100)}.${(abs % 100).toString().padStart(2, "0")}`;
}

/** "1234.50" (API decimal string) -> cents, exactly, without floats. */
export function apiToCents(v: string): number {
  const m = /^(-?)(\d+)(?:\.(\d{1,2}))?$/.exec(v);
  if (!m) return NaN;
  const c = Number(m[2]) * 100 + Number(((m[3] ?? "") + "00").slice(0, 2));
  return m[1] ? -c : c;
}
