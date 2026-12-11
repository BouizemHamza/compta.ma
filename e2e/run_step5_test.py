"""Browser test of step 5 (fixed assets) + new dashboard. Server running on a FRESH demo database."""
import datetime

from playwright.sync_api import expect, sync_playwright

BASE = "http://127.0.0.1:8000"
CHROME = "/usr/bin/google-chrome"  # adapt on Windows: C:\Program Files\Google\Chrome\Application\chrome.exe
Y = datetime.date.today().year
errors = []

with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1366, "height": 900})
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "401" not in m.text and "400 (Bad Request)" not in m.text else None)
    page.on("dialog", lambda d: d.accept())
    page.goto(BASE)
    page.fill("input[type=email]", "expert@demo.ma"); page.fill("input[type=password]", "demo-password-123")
    page.click("text=Se connecter")
    expect(page.get_by_role("heading", name="DEMO SARL")).to_be_visible()
    # dashboard: KPIs, chart, to-do list
    expect(page.get_by_text("Activité mensuelle")).to_be_visible()
    expect(page.get_by_role("img", name="Produits, charges et trésorerie par mois")).to_be_visible()
    expect(page.get_by_text("dotation(s) aux amortissements à comptabiliser")).to_be_visible()
    page.screenshot(path="/tmp/step5_dashboard.png")

    # fixed assets list + plan
    page.get_by_role("link", name="Immobilisations", exact=True).click()
    expect(page.get_by_test_id("as-list")).to_contain_text("IMMO-001")
    page.get_by_role("button", name="IMMO-001").click()
    expect(page.get_by_test_id("as-plan")).to_contain_text("À comptabiliser")
    page.screenshot(path="/tmp/step5_plan.png")

    # yearly dotations: preview then generate (draft)
    page.get_by_test_id("tab-dotations").click()
    expect(page.get_by_test_id("dot-list")).to_contain_text("IMMO-001")
    page.get_by_test_id("dot-generate").click()
    expect(page.get_by_role("status")).to_contain_text("1 écriture(s) de dotation créée(s)")
    expect(page.get_by_test_id("dot-list")).to_contain_text("Brouillon")
    expect(page.get_by_test_id("dot-generate")).to_be_disabled()   # idempotent: nothing left to generate

    # new asset from a purchase entry line (class 2)
    page.get_by_role("link", name="Écritures", exact=True).click()
    page.get_by_placeholder("libellé, n° pièce").fill("FA-IMMO-1")
    page.get_by_text("Achat matériel informatique (démo)").click()
    page.get_by_test_id("make-asset").first.click()
    expect(page.get_by_test_id("as-form")).to_be_visible()
    page.get_by_test_id("af-code").fill("IMMO-002")
    page.get_by_test_id("af-family").select_option(index=1)
    page.get_by_test_id("af-save").click()
    expect(page.get_by_role("alert").first).to_contain_text("existe déjà")   # that line already has a fiche (demo data)

    # families + settings
    page.get_by_role("link", name="Immobilisations", exact=True).click()
    page.get_by_test_id("tab-familles").click()
    page.get_by_test_id("ff-code").fill("VEH"); page.get_by_test_id("ff-label").fill("Véhicules (exemple)")
    page.get_by_test_id("ff-duration").fill("5")
    page.get_by_test_id("ff-asset").fill("2332"); page.get_by_test_id("ff-dep").fill("2833"); page.get_by_test_id("ff-exp").fill("6193")
    page.get_by_test_id("ff-add").click()
    expect(page.get_by_test_id("fam-list")).to_contain_text("VEH")
    page.get_by_test_id("st-prorata").select_option("FULL_YEAR")
    page.get_by_test_id("st-save").click()
    expect(page.get_by_role("status")).to_contain_text("Paramètres enregistrés")

    # new asset, then disposal (dotation of the period is still TODO -> sale accepted)
    page.get_by_test_id("tab-fiches").click()
    page.get_by_test_id("as-new").click()
    page.get_by_test_id("af-code").fill("IMMO-003"); page.get_by_test_id("af-label").fill("Camionnette")
    page.get_by_test_id("af-family").select_option(label="VEH Véhicules (exemple)")
    page.get_by_test_id("af-acq").fill(f"{Y}-01-01"); page.get_by_test_id("af-service").fill(f"{Y}-01-01")
    page.get_by_test_id("af-value").fill("50000"); page.get_by_test_id("af-save").click()
    expect(page.get_by_role("status")).to_contain_text("plan généré")
    expect(page.get_by_test_id("as-plan").locator("tbody tr")).to_have_count(5)
    page.get_by_test_id("as-dispose").click()
    page.get_by_test_id("ds-date").fill(f"{Y}-06-30"); page.get_by_test_id("ds-price").fill("30000")
    page.get_by_test_id("ds-go").click()
    expect(page.get_by_role("status")).to_contain_text("Sortie comptabilisée")
    page.get_by_test_id("as-status").select_option("CEDE")
    expect(page.get_by_test_id("as-list")).to_contain_text("IMMO-003")

    # reports
    page.get_by_test_id("tab-etats").click()
    expect(page.get_by_text("État des immobilisations")).to_be_visible()
    expect(page.get_by_text("Tableau des amortissements")).to_be_visible()
    page.screenshot(path="/tmp/step5_etats.png")
    b.close()

assert not errors, errors
print("STEP 5 BROWSER TEST OK")
