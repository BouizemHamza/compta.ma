import { describe, expect, it } from "vitest";
import { AR_LABELS, dirFor, normalizeLang, translate } from "./i18n";

describe("i18n & RTL helpers", () => {
  it("maps language codes to document direction", () => {
    expect(dirFor("fr")).toBe("ltr");
    expect(dirFor("ar")).toBe("rtl");
  });

  it("normalizes unknown language values safely to fr", () => {
    expect(normalizeLang("ar")).toBe("ar");
    expect(normalizeLang("fr")).toBe("fr");
    expect(normalizeLang("en")).toBe("fr");
    expect(normalizeLang(null)).toBe("fr");
  });

  it("translates core accounting labels to Arabic and falls back gracefully", () => {
    expect(translate("fr", "Tableau de bord")).toBe("Tableau de bord");
    expect(translate("ar", "Tableau de bord")).toBe("لوحة القيادة");
    expect(translate("ar", "Saisie des écritures")).toBe("إدخال القيود");
    expect(translate("ar", "Balance générale")).toBe("ميزان المراجعة العام");
    expect(translate("ar", "Unmapped custom text")).toBe("Unmapped custom text");
    expect(Object.keys(AR_LABELS).length).toBeGreaterThan(70);
  });
});
