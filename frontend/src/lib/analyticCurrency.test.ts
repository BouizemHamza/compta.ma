import { describe, expect, it } from "vitest";
import { convertForeignToMadCents, parsePctScaled, parseRateScaled, splitCentsByPercentages } from "./analyticCurrency";

describe("multi-currency integer arithmetic", () => {
  it("parses rates up to 6 decimals and rejects bad inputs", () => {
    expect(parseRateScaled("10.825")).toBe(10_825_000n);
    expect(parseRateScaled("10,825123")).toBe(10_825_123n);
    expect(parseRateScaled("0")).toBeNull();
    expect(parseRateScaled("-10")).toBeNull();
    expect(parseRateScaled("1.1234567")).toBeNull();
    expect(parseRateScaled("abc")).toBeNull();
  });

  it("converts foreign cents to MAD cents with half-up rounding and zero float drift", () => {
    // 100.00 EUR * 10.855 = 1085.50 MAD
    expect(convertForeignToMadCents(10000, parseRateScaled("10.855")!)).toBe(108550);
    // 33.33 EUR * 10.85 = 361.6305 -> 361.63 MAD
    expect(convertForeignToMadCents(3333, parseRateScaled("10.85")!)).toBe(36163);
    // 1.00 EUR * 10.005 = 10.005 -> rounds half-up to 10.01 MAD (1001 cents)
    expect(convertForeignToMadCents(100, parseRateScaled("10.005")!)).toBe(1001);
    // classic float trap: 10.05 * 1.135 -> 11.40675 -> 11.41 MAD
    expect(convertForeignToMadCents(1005, parseRateScaled("1.135")!)).toBe(1141);
  });
});

describe("analytic percentage splitting", () => {
  it("splits exact cent sums with last split absorbing rounding remainder", () => {
    // 100.00 MAD split 33.33% / 33.33% / 33.34% -> 33.33 + 33.33 + 33.34 = 100.00
    expect(splitCentsByPercentages(10000, ["33.33", "33.33", "33.34"])).toEqual([3333, 3333, 3334]);
    // 10.00 MAD split 33.3333% / 33.3333% / 33.3334% -> 333 + 333 + 334 = 1000 cents
    expect(splitCentsByPercentages(1000, ["33.3333", "33.3333", "33.3334"])).toEqual([333, 333, 334]);
    // 0.05 MAD split 50% / 50% -> 3 + 2 = 5 cents (half-up on first: 2.5 -> 3, remainder 2)
    expect(splitCentsByPercentages(5, ["50", "50"])).toEqual([3, 2]);
  });

  it("rejects percentages that do not sum to 100%", () => {
    expect(parsePctScaled("0")).toBeNull();
    expect(parsePctScaled("101")).toBeNull();
    expect(splitCentsByPercentages(10000, ["50", "40"])).toBeNull();
    expect(splitCentsByPercentages(0, ["100"])).toBeNull();
  });
});
