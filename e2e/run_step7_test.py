"""Browser test of step 7 (États financiers). Server running on a FRESH demo database."""
import os
import sys
import tempfile

from playwright.sync_api import expect, sync_playwright

BASE = os.environ.get("BASE_URL", "http://127.0.0.1:8000")
CANDIDATES = [
    os.environ.get("CHROME_PATH", ""),
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "/usr/bin/google-chrome",
]
CHROME = next((c for c in CANDIDATES if c and os.path.exists(c)), None)
errors = []
out_dir = tempfile.gettempdir()

with sync_playwright() as p:
    launch_kw = {"args": ["--no-sandbox"]}
    if CHROME:
        launch_kw["executable_path"] = CHROME
    b = p.chromium.launch(**launch_kw)
    page = b.new_page(viewport={"width": 1366, "height": 900})
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("requestfailed", lambda r: errors.append(f"REQFAIL {r.url}: {r.failure}") if BASE in r.url else None)
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "401" not in m.text and "400 (Bad Request)" not in m.text and "501" not in m.text and "ERR_NAME_NOT_RESOLVED" not in m.text else None)
    page.on("dialog", lambda d: d.accept())

    page.goto(BASE)
    page.fill("input[type=email]", "expert@demo.ma")
    page.fill("input[type=password]", "demo-password-123")
    page.click("text=Se connecter")
    expect(page.get_by_role("heading", name="DEMO SARL")).to_be_visible()

    # ---- Bilan: actif/passif, placeholder banner, checks OK, comparative N-1, drill-down
    page.get_by_role("link", name="Bilan", exact=True).click()
    expect(page.get_by_test_id("placeholder-warning")).to_be_visible()
    expect(page.get_by_test_id("checks")).to_contain_text("Contrôles : OK")
    expect(page.get_by_test_id("stmt-actif")).to_contain_text("TOTAL ACTIF")
    expect(page.get_by_test_id("stmt-passif")).to_contain_text("TOTAL PASSIF")
    # drill-down from A_TRESO -> account 5141 -> grand livre link
    page.get_by_role("button", name="A_TRESO").click()
    expect(page.get_by_test_id("line-detail")).to_contain_text("5141")
    page.screenshot(path=os.path.join(out_dir, "step7_bilan.png"))

    # ---- CPC, ESG, Tableau de financement
    page.get_by_role("link", name="CPC", exact=True).click()
    expect(page.get_by_test_id("checks")).to_contain_text("Contrôles : OK")
    expect(page.get_by_test_id("stmt-table")).to_contain_text("RÉSULTAT NET")
    expect(page.get_by_test_id("line-detail")).to_have_count(0)  # cleared when switching kind

    page.get_by_role("link", name="ESG", exact=True).click()
    expect(page.get_by_test_id("checks")).to_contain_text("Contrôles : OK")
    expect(page.get_by_test_id("check-ESG_CPC")).to_contain_text("✓")

    page.get_by_role("link", name="Tableau de financement", exact=True).click()
    expect(page.get_by_test_id("stmt-table")).to_contain_text("Capacité d'autofinancement")

    # ---- Résultat fiscal: add a deduction, verify recalculation, Simpl-IS stub message
    page.get_by_role("link", name="Résultat fiscal", exact=True).click()
    expect(page.get_by_test_id("fr-table")).to_contain_text("Amendes et pénalités")
    page.get_by_test_id("fr-kind").select_option("DEDUCTION")
    page.get_by_test_id("fr-label").fill("Abattement test E2E")
    page.get_by_test_id("fr-amount").fill("500")
    page.get_by_test_id("fr-add").click()
    expect(page.get_by_role("status")).to_contain_text("Ligne enregistrée")
    expect(page.get_by_test_id("fr-table")).to_contain_text("Abattement test E2E")
    page.get_by_test_id("simplis").click()
    expect(page.get_by_role("alert")).to_contain_text("format officiel non fourni")
    page.screenshot(path=os.path.join(out_dir, "step7_resultat_fiscal.png"))

    # ---- État ventes / achats par ICE
    page.get_by_role("link", name="État ventes / achats (ICE)", exact=True).click()
    expect(page.get_by_test_id("ice-ventes")).to_be_visible()
    page.get_by_test_id("ice-achats").click()

    # ---- Modèles d'états: open CPC template, verify formula editor & save
    page.get_by_role("link", name="Modèles d'états", exact=True).click()
    expect(page.get_by_test_id("tpl-list")).to_contain_text("PLACEHOLDER CPC")
    page.get_by_test_id("tpl-open-CPC").click()
    expect(page.get_by_test_id("tpl-editor")).to_be_visible()
    page.get_by_test_id("tpl-save").click()
    expect(page.get_by_role("status")).to_contain_text("Modèle enregistré")
    page.screenshot(path=os.path.join(out_dir, "step7_modeles.png"))

    b.close()

assert not errors, errors
print("STEP 7 BROWSER TEST OK")
