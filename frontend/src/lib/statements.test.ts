import { describe, expect, it } from "vitest";
import { cents, emptyLine, failedChecks, lineProblems, splitSides, toPayload, variation, verdict, type StmtCheck, type StmtLine } from "./statements";

const L = (code: string, side = "", n: string | null = null, n1: string | null = null): StmtLine =>
  ({ code, label: code, order: 0, parent: "", level: 0, side, role: "", formula: "", n, n1, error: null });

describe("statement helpers", () => {
  it("parses API decimals into cents and keeps null for missing values", () => {
    expect(cents("160000.00")).toBe(16000000);
    expect(cents("-0.05")).toBe(-5);
    expect(cents(null)).toBeNull();
    expect(cents("abc")).toBeNull();
  });
  it("variation is exact in cents and null when a side is missing", () => {
    expect(variation({ n: "30000.00", n1: "5000.00" })).toBe(2500000);
    expect(variation({ n: "0.10", n1: "0.30" })).toBe(-20);       // no float drift
    expect(variation({ n: "10.00", n1: null })).toBeNull();
    expect(variation({ n: null, n1: null })).toBeNull();
  });
  it("splits a bilan by side and ignores lines without a side", () => {
    const s = splitSides([L("A", "ACTIF"), L("P", "PASSIF"), L("X"), L("B", "ACTIF")]);
    expect(s.actif.map((l) => l.code)).toEqual(["A", "B"]);
    expect(s.passif.map((l) => l.code)).toEqual(["P"]);
  });
  it("verdict reports a failure and never hides it", () => {
    const ok: StmtCheck = { code: "A", label: "a", ok: true, detail: "", expected: null, actual: null };
    const ko: StmtCheck = { ...ok, code: "B", ok: false };
    expect(verdict([])).toBeNull();
    expect(verdict([ok])).toBe("ok");
    expect(verdict([ok, ko])).toBe("fail");
    expect(failedChecks([ok, ko]).map((c) => c.code)).toEqual(["B"]);
  });
});

describe("mapping editor validation", () => {
  const line = (o: Partial<ReturnType<typeof emptyLine>>) => ({ ...emptyLine(10), label: "x", ...o });
  it("accepts a valid set", () => {
    expect(lineProblems([line({ code: "A" }), line({ code: "B", parent: "A" })])).toEqual({});
  });
  it("flags bad codes, duplicates, unknown parents and bad order", () => {
    const p = lineProblems([line({ code: "a" }), line({ code: "SOLDE_D" }), line({ code: "OK" }), line({ code: "OK" }),
      line({ code: "C", parent: "ZZ" }), line({ code: "D", order: "x1" }), line({ code: "E", label: " " })]);
    expect(Object.keys(p).map(Number)).toEqual([0, 1, 3, 4, 5, 6]);
    expect(p[3]).toContain("double");
  });
  it("builds the API payload with trimmed values and a numeric order", () => {
    expect(toPayload([{ code: " A ", label: " Lib ", order: "20", parent: "", side: "ACTIF", role: "", formula: " SOLDE_D(2) " }]))
      .toEqual([{ code: "A", label: "Lib", order: 20, parent: "", side: "ACTIF", role: "", formula: "SOLDE_D(2)" }]);
    expect(toPayload([{ ...emptyLine(0), code: "A", label: "l", order: "" }])[0].order).toBeNull();
  });
});
