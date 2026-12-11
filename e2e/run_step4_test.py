"""Browser test of step 4 (lettrage + bank reconciliation). Server running on demo data."""
import datetime
import os
import tempfile

from playwright.sync_api import expect, sync_playwright

BASE = "http://127.0.0.1:8000"
CHROME = "/usr/bin/google-chrome"  # adapt on Windows: C:\Program Files\Google\Chrome\Application\chrome.exe
Y = datetime.date.today().year
STATEMENT = (f"Date;Libellé;Référence;Débit;Crédit\n02/01/{Y};VIR CAPITAL;CAP-1;;100 000,00\n"
             f"25/01/{Y};VIR CLIENT;RB-001;;10 000,00\n05/03/{Y};VIR ATLAS;FV-D1;;1 000,00\n"
             f"06/03/{Y};VIR MAROC;RB-D2;;998,50\n12/03/{Y};FRAIS TENUE COMPTE;;25,50;\n")
errors = []
path = os.path.join(tempfile.mkdtemp(), "releve.csv")
open(path, "w", encoding="utf-8").write(STATEMENT)

with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1366, "height": 900})
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "401" not in m.text else None)
    page.on("dialog", lambda d: d.accept("6111") if d.type == "prompt" else d.accept())
    page.goto(BASE)
    page.fill("input[type=email]", "expert@demo.ma"); page.fill("input[type=password]", "demo-password-123")
    page.click("text=Se connecter")
    expect(page.get_by_role("heading", name="DEMO SARL")).to_be_visible()

    # ---- lettrage: proposals are shown, nothing is applied until the user clicks
    page.click("text=Lettrage >> nth=0")
    page.get_by_test_id("lt-account").select_option(label=page.locator("[data-testid=lt-account] option", has_text="3421").first.inner_text())
    page.get_by_test_id("lt-propose").click()
    expect(page.get_by_test_id("lt-proposals")).to_contain_text("Même référence")
    expect(page.get_by_test_id("lt-proposals")).to_contain_text("Dans la tolérance")
    page.get_by_test_id("lt-proposals").locator("div.proposal", has_text="Dans la tolérance").get_by_role("button", name="Appliquer").click()
    expect(page.get_by_role("status")).to_contain_text("écriture d'écart créée")
    # manual lettering of the same-reference pair with a live balance
    boxes = page.get_by_label("Sélectionner FV-D1")
    boxes.nth(0).check(); boxes.nth(1).check()
    expect(page.get_by_test_id("lt-diff")).to_contain_text("0,00")
    page.get_by_test_id("lt-letter").click()
    expect(page.get_by_role("status")).to_contain_text("Lettrage")
    # délettrage (expert has the validate right)
    page.get_by_test_id("lt-status").select_option("lettered")
    expect(page.get_by_test_id("lt-lines")).to_contain_text("Délettrer")
    page.get_by_test_id("lt-lines").locator("button.link").first.click()
    expect(page.get_by_role("status")).to_contain_text("Délettrage effectué")

    # ---- bank
    page.click("text=Rapprochement bancaire")
    page.get_by_test_id("bk-tab-import").click()
    page.get_by_label("Relevé bancaire").set_input_files(path)
    expect(page.get_by_test_id("bk-import-summary")).to_contain_text("5 nouvelle(s)")
    page.get_by_test_id("bk-import-apply").click()
    expect(page.get_by_role("status")).to_contain_text("5 ligne(s) importée(s)")
    expect(page.get_by_test_id("bk-proposals")).to_be_visible()
    page.get_by_test_id("bk-proposals").get_by_role("button", name="Pointer").first.click()
    expect(page.get_by_role("status")).to_contain_text("Pointage enregistré")
    # manual N-to-M selection: the button stays disabled while amounts differ
    page.get_by_label("Relevé FRAIS TENUE COMPTE").check()
    expect(page.get_by_test_id("bk-pair")).to_be_disabled()
    page.get_by_test_id("bk-stmt").locator("tr", has_text="FRAIS TENUE").get_by_role("button", name="Créer l'écriture").click()
    expect(page.get_by_role("status")).to_contain_text("brouillon")
    # re-import the same file: nothing new
    page.get_by_test_id("bk-tab-import").click()
    page.get_by_label("Relevé bancaire").set_input_files(path)
    expect(page.get_by_test_id("bk-import-summary")).to_contain_text("0 nouvelle(s)")
    # reconciliation state + exports
    page.get_by_test_id("bk-tab-etat").click()
    expect(page.get_by_role("heading", name="État de rapprochement bancaire", exact=False)).to_be_visible()
    expect(page.get_by_test_id("export-pdf")).to_be_visible()
    b.close()
print("ERRORS:", errors)
