"""Browser test of hardening item (1): users/roles administration (manage_users permission,
invite -> activate -> login, change role, deactivate -> blocked login)."""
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

    # 1. expert@demo.ma lacks manage_users -> blocked in UI
    page.goto(BASE)
    page.fill("input[type=email]", "expert@demo.ma")
    page.fill("input[type=password]", "demo-password-123")
    page.click("text=Se connecter")
    expect(page.get_by_role("heading", name="DEMO SARL")).to_be_visible()
    page.get_by_role("link", name="Utilisateurs & rôles", exact=True).click()
    expect(page.get_by_test_id("users-forbidden")).to_be_visible()
    page.click("text=Déconnexion")

    # 2. admin@demo.ma (SUPER_ADMIN) invites invitee@demo.ma
    page.fill("input[type=email]", "admin@demo.ma")
    page.fill("input[type=password]", "demo-password-123")
    page.click("text=Se connecter")
    page.get_by_role("link", name="Utilisateurs & rôles", exact=True).click()
    expect(page.get_by_test_id("users-table")).to_contain_text("expert@demo.ma")
    page.get_by_test_id("invite-email").fill("invitee@demo.ma")
    page.get_by_test_id("invite-name").fill("Salma Invitée")
    page.get_by_test_id("invite-role").select_option("COLLABORATEUR")
    page.get_by_test_id("invite-submit").click()
    expect(page.get_by_test_id("invite-link-path")).to_be_visible()
    invite_path = page.get_by_test_id("invite-link-path").inner_text().strip()
    expect(page.get_by_test_id("user-row-invitee@demo.ma")).to_contain_text("Invitation en attente")
    page.screenshot(path=os.path.join(out_dir, "hardening1_users.png"))
    page.click("text=Déconnexion")
    expect(page.get_by_role("button", name="Se connecter")).to_be_visible()

    # 3. Invitee activates account via invite link and logs in
    page.goto(BASE + invite_path)
    expect(page.get_by_test_id("accept-invite-page")).to_be_visible()
    page.get_by_test_id("accept-password").fill("InvitedPass!2026")
    page.get_by_test_id("accept-confirm").fill("InvitedPass!2026")
    page.get_by_test_id("accept-submit").click()
    expect(page.get_by_test_id("invite-activated")).to_contain_text("invitee@demo.ma")
    page.get_by_test_id("go-login").click()
    page.fill("input[type=email]", "invitee@demo.ma")
    page.fill("input[type=password]", "InvitedPass!2026")
    page.click("text=Se connecter")
    expect(page.get_by_role("heading", name="DEMO SARL")).to_be_visible()
    page.click("text=Déconnexion")

    # 4. Admin updates role to AUDITEUR and deactivates invitee@demo.ma
    page.fill("input[type=email]", "admin@demo.ma")
    page.fill("input[type=password]", "demo-password-123")
    page.click("text=Se connecter")
    page.get_by_role("link", name="Utilisateurs & rôles", exact=True).click()
    page.get_by_test_id("edit-co-invitee@demo.ma").click()
    page.get_by_test_id("edit-role-select").select_option("AUDITEUR")
    page.get_by_test_id("edit-role-save").click()
    expect(page.get_by_test_id("user-row-invitee@demo.ma")).to_contain_text("Auditeur externe")
    page.get_by_test_id("toggle-active-invitee@demo.ma").click()
    expect(page.get_by_test_id("user-row-invitee@demo.ma")).to_contain_text("Désactivé")
    page.click("text=Déconnexion")
    expect(page.get_by_role("button", name="Se connecter")).to_be_visible()

    # 5. Deactivated user cannot log in
    page.fill("input[type=email]", "invitee@demo.ma")
    page.fill("input[type=password]", "InvitedPass!2026")
    page.click("text=Se connecter")
    expect(page.get_by_role("alert")).to_contain_text("incorrect")

    b.close()

assert not errors, errors
print("HARDENING 1 BROWSER TEST OK")
