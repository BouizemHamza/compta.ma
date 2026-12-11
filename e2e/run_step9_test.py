"""Browser test of step 9 (PAIE). Server running on a FRESH demo database."""
import os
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

    # ---- Paramètres légaux: CHECK warning banner + parameter table + mapping
    page.get_by_role("link", name="Paramètres légaux", exact=True).click()
    expect(page.get_by_test_id("check-warning")).to_be_visible()
    expect(page.get_by_test_id("param-card").first).to_contain_text("À CONFIRMER")
    expect(page.get_by_test_id("map-table")).to_contain_text("6171")
    page.screenshot(path=os.path.join(out_dir, "step9_params.png"))

    # ---- Salariés: see fictional demo employees + net-to-gross simulator
    page.get_by_role("link", name="Salariés", exact=True).click()
    expect(page.get_by_test_id("emp-table")).to_contain_text("Tazi Nadia")
    page.get_by_test_id("sim-net").fill("8000")
    page.get_by_test_id("sim-run").click()
    expect(page.get_by_test_id("sim-result")).to_contain_text("Salaire brut estimé")

    # ---- Variables & calcul: open January, inspect slips, validate, post to PAI, test CNSS stub
    page.get_by_role("link", name="Variables & calcul", exact=True).click()
    page.get_by_test_id("open-p-1").click()
    expect(page.get_by_test_id("slips-table")).to_contain_text("Tazi Nadia")
    page.get_by_test_id("paie-validate").click()
    expect(page.get_by_role("status")).to_contain_text("validée")
    page.get_by_test_id("paie-post").click()
    expect(page.get_by_role("status")).to_contain_text("brouillon")
    expect(page.get_by_test_id("paie-entry-link")).to_be_visible()
    page.get_by_test_id("stub-cnss").click()
    expect(page.get_by_role("alert")).to_contain_text("format officiel non fourni")
    page.screenshot(path=os.path.join(out_dir, "step9_calcul.png"))

    # ---- Bulletins: consult payslip detail & YTD
    page.get_by_role("link", name="Bulletins", exact=True).click()
    page.get_by_test_id("bul-period").select_option(index=1)
    page.get_by_test_id("bul-open-SAL001").click()
    expect(page.get_by_test_id("bul-detail")).to_contain_text("Cumul Net à payer (YTD)")
    page.screenshot(path=os.path.join(out_dir, "step9_bulletin.png"))

    # ---- Permission check: collab@demo.ma without 'payroll' gets refused
    page.click("text=Déconnexion")
    page.fill("input[type=email]", "collab@demo.ma")
    page.fill("input[type=password]", "demo-password-123")
    page.click("text=Se connecter")
    expect(page.get_by_role("alert")).to_contain_text("Accès refusé")
    page.get_by_role("link", name="Salariés", exact=True).click()
    expect(page.get_by_role("alert")).to_contain_text("Accès refusé")

    b.close()

assert not errors, errors
print("STEP 9 BROWSER TEST OK")
