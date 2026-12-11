// Pure integer/BigInt helpers for analytic splitting and multi-currency conversion. Never uses float!

const RATE_SCALE = 1_000_000n;
const HALF_SCALE = 500_000n;
const PCT_SCALE = 10_000n;
const PCT_HALF = 5_000n;
const HUNDRED_SCALED = 1_000_000n; // 100.0000%

/** Parse an exchange rate string (up to 6 decimals, positive) into a scaled BigInt (rate * 1_000_000).
 *  Accepts dot or comma decimal separator. Returns null when invalid or <= 0. */
export function parseRateScaled(input: string): bigint | null {
  const s = input.replace(/[\s\u00a0\u202f]/g, "").replace(",", ".");
  if (!/^\d+(?:\.\d{1,6})?$/.test(s)) return null;
  const [i, f = ""] = s.split(".");
  if (i.length > 6) return null;
  const v = BigInt(i) * RATE_SCALE + BigInt((f + "000000").slice(0, 6));
  return v > 0n ? v : null;
}

/** Convert foreign currency cents to MAD cents using exact BigInt arithmetic (ROUND_HALF_UP). Never float. */
export function convertForeignToMadCents(foreignCents: number, rateScaled: bigint): number {
  if (!Number.isSafeInteger(foreignCents) || foreignCents <= 0 || rateScaled <= 0n) return 0;
  const mad = (BigInt(foreignCents) * rateScaled + HALF_SCALE) / RATE_SCALE;
  return Number(mad);
}

/** Parse a percentage string (up to 4 decimals, > 0 and <= 100) into scaled BigInt (pct * 10_000). */
export function parsePctScaled(input: string): bigint | null {
  const s = input.replace(/[\s\u00a0\u202f%]/g, "").replace(",", ".");
  if (!/^\d+(?:\.\d{1,4})?$/.test(s)) return null;
  const [i, f = ""] = s.split(".");
  if (i.length > 3) return null;
  const v = BigInt(i) * PCT_SCALE + BigInt((f + "0000").slice(0, 4));
  return v > 0n && v <= HUNDRED_SCALED ? v : null;
}

/** Split `lineCents` across percentage strings summing to 100%. Each split except the last is rounded half-up;
 *  the LAST split absorbs the rounding remainder so the sum equals `lineCents` to the exact cent.
 *  Returns null if percentages are invalid or do not sum to 100%. */
export function splitCentsByPercentages(lineCents: number, pctStrings: string[]): number[] | null {
  if (!Number.isSafeInteger(lineCents) || lineCents <= 0 || !pctStrings.length) return null;
  const pcts: bigint[] = [];
  let sumPct = 0n;
  for (const p of pctStrings) {
    const v = parsePctScaled(p);
    if (v === null) return null;
    pcts.push(v);
    sumPct += v;
  }
  if (sumPct !== HUNDRED_SCALED) return null;
  const total = BigInt(lineCents);
  const out: number[] = [];
  let running = 0n;
  for (let i = 0; i < pcts.length; i++) {
    if (i === pcts.length - 1) {
      out.push(Number(total - running));
    } else {
      const part = (total * pcts[i] + PCT_HALF * 100n) / HUNDRED_SCALED;
      running += part;
      out.push(Number(part));
    }
  }
  return out;
}
