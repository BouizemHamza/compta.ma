"""Browser test of step 10 (INEO): client uploads -> accountant processes -> draft entry -> validated -> client sees POSTED."""
import datetime
import os
import sys
import tempfile

from playwright.sync_api import expect, sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("BASE_URL", "http://127.0.0.1:8000")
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
Y = datetime.date.today().year

# Create a tiny valid PDF on disk for the client upload
pdf_path = os.path.join(out_dir, "facture_e2e.pdf")
with open(pdf_path, "wb") as fh:
    fh.write(
        b"%PDF-1.4\n% e2e-step10-facture-unique\n1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n"
        b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n"
        b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] >>endobj\n"
        b"trailer<< /Root 1 0 R >>\n%%EOF\n"
    )

with sync_playwright() as p:
    launch_kw = {"args": ["--no-sandbox"]}
    if CHROME:
        launch_kw["executable_path"] = CHROME
    b = p.chromium.launch(**launch_kw)
    page = b.new_page(viewport={"width": 1366, "height": 900})
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("requestfailed", lambda r: errors.append(f"REQFAIL {r.url}: {r.failure}") if BASE in r.url else None)
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "401" not in m.text and "400 (Bad Request)" not in m.text and "ERR_NAME_NOT_RESOLVED" not in m.text and "Permissions policy violation: unload" not in m.text else None)
    page.on("dialog", lambda d: d.accept())

    # ---- 1. CLIENT_USER logs in -> simplified portal only, uploads PDF + comments
    page.goto(BASE)
    page.fill("input[type=email]", "portail@demo.ma")
    page.fill("input[type=password]", "demo-password-123")
    page.click("text=Se connecter")
    expect(page.get_by_test_id("client-portal")).to_be_visible()
    # accounting navigation must NOT exist
    expect(page.get_by_role("link", name="Saisie des écritures")).to_have_count(0)
    page.get_by_test_id("portal-upload").set_input_files(pdf_path)
    expect(page.get_by_role("status")).to_contain_text("déposée")
    expect(page.get_by_test_id("portal-docs")).to_contain_text("facture_e2e.pdf")
    page.get_by_test_id("portal-open-facture_e2e.pdf").click()
    page.get_by_test_id("portal-comment-input").fill("Facture fournitures mars")
    page.get_by_test_id("portal-comment-send").click()
    expect(page.get_by_test_id("portal-comments")).to_contain_text("Facture fournitures mars")
    page.screenshot(path=os.path.join(out_dir, "step10_portal.png"))
    page.click("text=Déconnexion")

    # ---- 2. Accountant logs in -> pending reminders -> inbox -> side-by-side treatment -> propose draft -> validate
    page.fill("input[type=email]", "expert@demo.ma")
    page.fill("input[type=password]", "demo-password-123")
    page.click("text=Se connecter")
    expect(page.get_by_role("heading", name="DEMO SARL")).to_be_visible()

    page.get_by_role("link", name="Pièces en attente", exact=True).click()
    expect(page.get_by_test_id("ineo-pending")).to_contain_text("DEMO SARL")

    page.get_by_role("link", name="Boîte de réception", exact=True).click()
    expect(page.get_by_test_id("ineo-inbox")).to_contain_text("facture_e2e.pdf")
    page.get_by_test_id("treat-facture_e2e.pdf").click()
    expect(page.get_by_test_id("doc-status")).to_contain_text("Reçue")

    page.get_by_test_id("ex-tiers").select_option(label="Casa Fournitures SARL (44110001)")
    page.get_by_test_id("ex-num").fill("FA-INEO-E2E")
    page.get_by_test_id("ex-date").fill(f"{Y}-03-15")
    page.get_by_test_id("ex-ht").fill("1000.00")
    page.get_by_test_id("ex-tva").fill("200.00")
    page.get_by_test_id("ex-ttc").fill("1200.00")
    page.get_by_test_id("ex-account").fill("6111")
    page.get_by_test_id("ex-propose").click()
    expect(page.get_by_role("status")).to_contain_text("brouillon")
    expect(page.get_by_test_id("ex-entry-link")).to_be_visible()
    page.screenshot(path=os.path.join(out_dir, "step10_traitement.png"))

    # Navigate to entries list and validate the proposed INEO draft entry
    page.get_by_test_id("ex-entry-link").click()
    row = page.locator("tr.draft", has_text="FA-INEO-E2E")
    expect(row).to_contain_text("Brouillon")
    row.get_by_role("button", name="Valider").click()
    expect(page.get_by_role("status")).to_contain_text("validée")
    page.click("text=Déconnexion")

    # ---- 3. Client logs back in -> sees POSTED ("Comptabilisée")!
    page.fill("input[type=email]", "portail@demo.ma")
    page.fill("input[type=password]", "demo-password-123")
    page.click("text=Se connecter")
    expect(page.get_by_test_id("client-portal")).to_be_visible()
    doc_row = page.get_by_test_id("portal-docs").locator("tr", has_text="facture_e2e.pdf")
    expect(doc_row).to_contain_text("Comptabilisée")
    page.screenshot(path=os.path.join(out_dir, "step10_portal_posted.png"))

    b.close()

os.unlink(pdf_path)
assert not errors, errors
print("STEP 10 BROWSER TEST OK")
