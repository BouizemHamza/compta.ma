"""Browser test of hardening item (2): cabinet dashboard across client companies,
quick navigation to pending docs/drafts, and payroll RBAC restriction for collaborateur."""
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

with sync_playwright() as p:
    launch_kw = {"args": ["--no-sandbox"]}
    if CHROME:
        launch_kw["executable_path"] = CHROME
    b = p.chromium.launch(**launch_kw)
    page = b.new_page(viewport={"width": 1366, "height": 900})
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("requestfailed", lambda r: errors.append(f"REQFAIL {r.url}: {r.failure}") if BASE in r.url else None)
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "401" not in m.text and "403" not in m.text and "400 (Bad Request)" not in m.text and "ERR_NAME_NOT_RESOLVED" not in m.text and "Permissions policy violation: unload" not in m.text else None)

    # 1. Expert logs in -> opens Vue cabinet -> checks KPIs + DEMO SARL row + jumps to INEO & Drafts
    page.goto(BASE)
    page.fill("input[type=email]", "expert@demo.ma")
    page.fill("input[type=password]", "demo-password-123")
    page.click("text=Se connecter")
    expect(page.get_by_role("heading", name="DEMO SARL")).to_be_visible()

    page.get_by_role("link", name="Vue cabinet", exact=True).click()
    expect(page.get_by_test_id("cabinet-dashboard")).to_be_visible()
    row = page.get_by_test_id("cab-row-000000000000019")
    expect(row).to_contain_text("DEMO SARL")
    expect(row).to_contain_text("1 en attente")
    expect(row).to_contain_text("2 brouillon(s)")
    expect(page.get_by_test_id("cab-payroll-000000000000019")).to_contain_text("salarié(s)")
    page.screenshot(path=os.path.join(out_dir, "hardening2_cabinet.png"))

    # Quick-jump to INEO inbox
    page.get_by_test_id("cab-docs-000000000000019").click()
    expect(page.get_by_test_id("ineo-inbox")).to_be_visible()

    # Back to Vue cabinet -> quick-jump to Draft entries
    page.get_by_role("link", name="Vue cabinet", exact=True).click()
    page.get_by_test_id("cab-drafts-000000000000019").click()
    expect(page.get_by_role("heading", name="Écritures")).to_be_visible()

    page.click("text=Déconnexion")
    expect(page.get_by_role("button", name="Se connecter")).to_be_visible()

    # 2. Collaborateur without 'payroll' sees "Restreint" in payroll column
    page.fill("input[type=email]", "collab@demo.ma")
    page.fill("input[type=password]", "demo-password-123")
    page.click("text=Se connecter")
    page.get_by_role("link", name="Vue cabinet", exact=True).click()
    expect(page.get_by_test_id("cab-payroll-000000000000019")).to_contain_text("Restreint")

    b.close()

assert not errors, errors
print("HARDENING 2 BROWSER TEST OK")
