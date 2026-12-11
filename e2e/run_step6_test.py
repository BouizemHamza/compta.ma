"""Browser test of step 6 (TVA). Server running on a FRESH demo database."""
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
    page.on("dialog", lambda d: d.accept(str(datetime.date.today())) if d.type == "prompt" else d.accept())
    page.goto(BASE)
    page.fill("input[type=email]", "expert@demo.ma"); page.fill("input[type=password]", "demo-password-123")
    page.click("text=Se connecter")
    expect(page.get_by_role("heading", name="DEMO SARL")).to_be_visible()

    # ---- declarations: calculate January (partial payment, regime encaissement), check numbers, validate
    page.get_by_role("link", name="Déclarations TVA", exact=True).click()
    row = page.get_by_test_id("tva-periods").locator("tr", has_text=f"01/{Y}")
    row.get_by_test_id("tva-calc").click()
    expect(page.get_by_test_id("tva-detail")).to_contain_text("TVA collectée")
    page.screenshot(path="/tmp/step6_declaration.png")
    page.get_by_test_id("tva-validate").click()
    expect(page.get_by_role("status")).to_contain_text("validée")
    expect(page.get_by_text("Écriture de solde")).to_be_visible()

    # February should show the complementary part of the same invoice
    page.get_by_role("link", name="Déclarations TVA", exact=True).click()
    row2 = page.get_by_test_id("tva-periods").locator("tr", has_text=f"02/{Y}")
    row2.get_by_test_id("tva-calc").click()
    expect(page.get_by_test_id("tva-items")).to_contain_text("TVA-DEMO")

    # ---- TVA-seule invoices
    page.get_by_role("link", name="Factures (TVA seule)", exact=True).click()
    expect(page.get_by_test_id("inv-list")).to_contain_text("TVA-SEULE-1")
    page.get_by_test_id("inv-new").click()
    page.get_by_test_id("inv-tiers").fill("Nouveau client démo")
    page.get_by_test_id("inv-number").fill("TVA-SEULE-2")
    page.get_by_test_id("inv-date").fill(f"{Y}-03-01")
    page.get_by_test_id("inv-ht").fill("2000")
    page.get_by_test_id("inv-taxcode").select_option(label="TVA20 (20.00%)")
    page.get_by_test_id("inv-save").click()
    expect(page.get_by_role("status")).to_contain_text("Facture enregistrée")
    expect(page.get_by_test_id("inv-list")).to_contain_text("TVA-SEULE-2")

    # ---- settings
    page.get_by_role("link", name="Paramètres TVA", exact=True).click()
    expect(page.get_by_test_id("tp-due")).to_have_value("4456")
    page.get_by_test_id("tp-save").click()
    expect(page.get_by_role("status")).to_contain_text("Paramètres enregistrés")
    page.screenshot(path="/tmp/step6_params.png")
    b.close()

assert not errors, errors
print("STEP 6 BROWSER TEST OK")
