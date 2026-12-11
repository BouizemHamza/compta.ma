import { describe, expect, it } from "vitest";
import { formatBytes, invoiceGapCents, isPortalOnly } from "./ineo";

describe("INEO helpers", () => {
  it("detects CLIENT_USER portal-only accounts", () => {
    expect(isPortalOnly(["upload"])).toBe(true);
    expect(isPortalOnly(["read", "write", "upload"])).toBe(false);
    expect(isPortalOnly(["read"])).toBe(false);
  });

  it("checks HT + TVA = TTC in integer cents", () => {
    expect(invoiceGapCents("1000.00", "200.00", "1200.00")).toBe(0);
    expect(invoiceGapCents("1000.00", "200.00", "1200.05")).toBe(-5);
    expect(invoiceGapCents("bad", "0", "10")).toBeNull();
  });

  it("formats file sizes cleanly", () => {
    expect(formatBytes(512)).toBe("512 o");
    expect(formatBytes(2048)).toBe("2.0 Ko");
  });
});
