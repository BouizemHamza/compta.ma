import { describe, expect, it } from "vitest";
import { apiToCents, centsToApi, formatCents, parseAmount } from "./money";

describe("parseAmount", () => {
  it.each([
    ["1 234,50", 123450], ["1234.5", 123450], ["1.234,50", 123450], ["1,234.50", 123450],
    ["0,1", 10], ["0,10", 10], ["12", 1200], ["12,", 1200], ["", 0], ["1.234", 123400], ["1 234 567,89", 123456789],
    ["1 234,50", 123450], ["1 234,50", 123450], [",5", 50], ["0.05", 5],
  ])("parses %s", (inp, out) => expect(parseAmount(inp)).toBe(out));

  it.each(["-5", "abc", "1,2,3,45", "1,234,56", "12,345,67", "1.2.3", "12,345678", "99999999999999", "1e5", "--"])(
    "rejects %s", (inp) => expect(parseAmount(inp)).toBeNull());
});

describe("cents arithmetic has no float error", () => {
  it("0,10 + 0,20 = 0,30", () => {
    expect(parseAmount("0,10")! + parseAmount("0,20")!).toBe(30);
    expect(formatCents(30)).toBe("0,30");
  });
  it("round trip format/parse", () => {
    for (const c of [0, 1, 99, 100, 123456, 99999999999999]) expect(parseAmount(formatCents(c))).toBe(c);
  });
  it("api strings", () => {
    expect(centsToApi(5)).toBe("0.05");
    expect(centsToApi(123450)).toBe("1234.50");
    expect(apiToCents("1234.50")).toBe(123450);
    expect(apiToCents("0.1")).toBe(10);
    expect(apiToCents("-0.30")).toBe(-30);
    expect(apiToCents("abc")).toBeNaN();
  });
  it("large amount stays exact", () => {
    expect(formatCents(parseAmount("9 999 999 999 999,99")!)).toBe("9 999 999 999 999,99");
  });
});
