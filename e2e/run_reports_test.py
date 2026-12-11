"""Browser test of the step 3 report screens (run with the server on demo data: python manage.py runserver)."""
from playwright.sync_api import sync_playwright, expect

BASE = "http://127.0.0.1:8000"
CHROME = "/usr/bin/google-chrome"  # adapt on Windows: C:\Program Files\Google\Chrome\Application\chrome.exe
errors = []
with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1366, "height": 768})
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "401" not in m.text else None)
    page.goto(BASE)
    page.fill("input[type=email]", "expert@demo.ma"); page.fill("input[type=password]", "demo-password-123")
    page.click("text=Se connecter")
    expect(page.get_by_role("heading", name="DEMO SARL")).to_be_visible()
    # balance -> drill-down to the grand livre of one account -> entry detail
    page.click("text=Balance générale")
    page.locator("table[data-testid=balance] a").first.click()
    expect(page.get_by_role("heading", name="Grand livre général")).to_be_visible()
    expect(page.get_by_test_id("report")).to_be_visible()
    page.locator("table[data-testid=report] a").first.click()
    expect(page.get_by_role("heading", name="Écritures")).to_be_visible()
    # exports are real downloads
    page.click("text=Grand livre")
    with page.expect_download() as d:
        page.get_by_test_id("export-xlsx").click()
    assert d.value.suggested_filename.endswith(".xlsx")
    # auxiliary ledger, journals, aged balance
    page.get_by_test_id("gl-mode").select_option("auxiliary")
    expect(page.get_by_role("heading", name="Grand livre auxiliaire")).to_be_visible()
    page.click("text=Journaux >> nth=0")
    expect(page.get_by_role("heading", name="Journaux")).to_be_visible()
    page.get_by_test_id("jr-mode").select_option("central")
    expect(page.get_by_role("heading", name="Journal centralisateur")).to_be_visible()
    page.click("text=Balance âgée")
    page.get_by_test_id("ag-asof").fill("2026-12-31")
    expect(page.get_by_role("heading", name="Balance âgée clients")).to_be_visible()
    page.get_by_test_id("ag-edges").fill("60,30")
    expect(page.get_by_role("alert").first).to_be_visible()  # invalid buckets are refused with a message
    b.close()
print("ERRORS:", errors)
