"""Browser test of hardening item (4): backup & restore admin screen
(forbidden for expert, admin downloads .tar.gz backup + verifies it back via UI)."""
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
    ctx = b.new_context(viewport={"width": 1366, "height": 900}, accept_downloads=True)
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("requestfailed", lambda r: errors.append(f"REQFAIL {r.url}: {r.failure}") if BASE in r.url else None)
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "401" not in m.text and "403" not in m.text and "400 (Bad Request)" not in m.text and "ERR_NAME_NOT_RESOLVED" not in m.text and "Permissions policy violation: unload" not in m.text else None)

    # 1. expert@demo.ma lacks manage_users -> blocked on Sauvegarde screen
    page.goto(BASE)
    page.fill("input[type=email]", "expert@demo.ma")
    page.fill("input[type=password]", "demo-password-123")
    page.click("text=Se connecter")
    expect(page.get_by_role("heading", name="DEMO SARL")).to_be_visible()
    page.get_by_role("link", name="Sauvegarde & restauration", exact=True).click()
    expect(page.get_by_test_id("backup-forbidden")).to_be_visible()
    page.click("text=Déconnexion")
    expect(page.get_by_role("button", name="Se connecter")).to_be_visible()

    # 2. admin@demo.ma downloads verified .tar.gz backup & verifies it via UI upload
    page.fill("input[type=email]", "admin@demo.ma")
    page.fill("input[type=password]", "demo-password-123")
    page.click("text=Se connecter")
    expect(page.get_by_test_id("backup-page")).to_be_visible()

    with page.expect_download() as dl_info:
        page.get_by_test_id("backup-download-btn").click()
    dl = dl_info.value
    saved = os.path.join(out_dir, "e2e_h4_downloaded_backup.tar.gz")
    dl.save_as(saved)
    expect(page.get_by_role("status")).to_contain_text("Sauvegarde téléchargée")

    # Upload the just-downloaded archive into the verify widget -> must pass SHA-256 verification!
    page.get_by_test_id("backup-verify-input").set_input_files(saved)
    expect(page.get_by_test_id("backup-verify-result")).to_contain_text("Archive valide")
    page.screenshot(path=os.path.join(out_dir, "hardening4_backup.png"))

    os.unlink(saved)
    b.close()

assert not errors, errors
print("HARDENING 4 BROWSER TEST OK")
