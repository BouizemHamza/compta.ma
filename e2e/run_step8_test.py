"""Browser test of step 8 (Analytic accounting & Multi-currency). Server running on a FRESH demo database."""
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
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "401" not in m.text and "400 (Bad Request)" not in m.text and "ERR_NAME_NOT_RESOLVED" not in m.text else None)
    page.on("dialog", lambda d: d.accept())

    page.goto(BASE)
    page.fill("input[type=email]", "expert@demo.ma")
    page.fill("input[type=password]", "demo-password-123")
    page.click("text=Se connecter")
    expect(page.get_by_role("heading", name="DEMO SARL")).to_be_visible()

    # ---- Analytique: balance, grand livre, setup
    page.get_by_role("link", name="Analytique", exact=True).click()
    expect(page.get_by_text("Agence Casablanca")).to_be_visible()
    page.screenshot(path=os.path.join(out_dir, "step8_analytic_bal.png"))
    page.get_by_test_id("tab-an-gl").click()
    expect(page.get_by_text("Achat ventilé analytique").first).to_be_visible()
    page.get_by_test_id("tab-an-setup").click()
    expect(page.get_by_test_id("an-axes-table")).to_contain_text("PROJ")
    expect(page.get_by_test_id("an-keys-table")).to_contain_text("K6040")

    # ---- Saisie with Analytique + Devises
    page.get_by_role("link", name="Saisie des écritures", exact=True).click()
    page.get_by_test_id("toggle-analytic").check()
    page.get_by_test_id("toggle-fx").check()
    page.get_by_label("Libellé de l'écriture").fill("Achat EUR analytique E2E")
    page.get_by_label("Compte ligne 1").fill("6111")
    page.get_by_test_id("fx-ccy-0").select_option("EUR")
    expect(page.get_by_test_id("fx-rate-0")).not_to_have_value("")
    page.get_by_test_id("fx-amt-0").fill("100")
    # 100 EUR @ 10.80 = 1080,00 MAD
    expect(page.get_by_label("Débit ligne 1")).to_have_value("1\u00a0080,00")
    page.get_by_test_id("analytic-btn-0").click()
    expect(page.get_by_test_id("analytic-dialog")).to_be_visible()
    page.get_by_test_id("analytic-key-pick").select_option(label="K6040 — Répartition 60/40")
    page.get_by_test_id("split-apply").click()
    expect(page.get_by_test_id("analytic-btn-0")).to_contain_text("Ventilé (2)")
    page.get_by_label("Compte ligne 2").fill("4411")
    page.get_by_label("Crédit ligne 2").fill("1080")
    page.get_by_role("button", name="Valider (Ctrl+Entrée)").click()
    expect(page.get_by_role("status")).to_contain_text("validée")

    # ---- Entries list shows Analytique + Devise badges
    page.get_by_role("link", name="Écritures", exact=True).click()
    row = page.locator("tr", has_text="Achat EUR analytique E2E")
    expect(row).to_contain_text("Analytique")
    expect(row).to_contain_text("Devise")

    # ---- Devises & réévaluation
    page.get_by_role("link", name="Devises & réévaluation", exact=True).click()
    expect(page.get_by_test_id("fx-currencies")).to_contain_text("EUR")
    expect(page.get_by_test_id("fx-rates")).to_contain_text("11.000000")
    page.get_by_test_id("tab-fx-reval").click()
    expect(page.get_by_test_id("reval-gain")).to_contain_text("200,00")
    page.get_by_test_id("reval-post").click()
    expect(page.get_by_role("status")).to_contain_text("réévaluation créée en brouillon")
    expect(page.get_by_test_id("reval-entry-link")).to_be_visible()
    page.screenshot(path=os.path.join(out_dir, "step8_reval.png"))
    page.get_by_test_id("tab-fx-bal").click()
    expect(page.get_by_role("cell", name="EUR")).to_be_visible()

    b.close()

assert not errors, errors
print("STEP 8 BROWSER TEST OK")
