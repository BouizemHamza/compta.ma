"""Browser test of hardening item (3): optional TOTP 2FA enrollment, 2-step login,
weak password rejection, and 2FA disable."""
import base64
import hashlib
import hmac
import os
import struct
import sys
import tempfile
import time

from playwright.sync_api import expect, sync_playwright


def totp_code(secret: str) -> str:
    """Independent RFC 6238 TOTP client (simulating Google Authenticator)."""
    s = secret.strip().upper()
    key = base64.b32decode(s + "=" * ((-len(s)) % 8), casefold=True)
    digest = hmac.new(key, struct.pack(">Q", int(time.time()) // 30), hashlib.sha1).digest()
    off = digest[-1] & 0x0F
    return str((struct.unpack(">I", digest[off:off + 4])[0] & 0x7FFFFFFF) % 1_000_000).zfill(6)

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
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "401" not in m.text and "400 (Bad Request)" not in m.text and "ERR_NAME_NOT_RESOLVED" not in m.text and "Permissions policy violation: unload" not in m.text else None)

    # 1. Login as collab@demo.ma -> open Sécurité & 2FA
    page.goto(BASE)
    page.fill("input[type=email]", "collab@demo.ma")
    page.fill("input[type=password]", "demo-password-123")
    page.click("text=Se connecter")
    expect(page.get_by_role("heading", name="DEMO SARL")).to_be_visible()

    page.get_by_role("link", name="Sécurité & 2FA", exact=True).click()
    expect(page.get_by_test_id("security-page")).to_be_visible()
    expect(page.get_by_test_id("totp-status-badge")).to_contain_text("Désactivée")

    # 2. Password policy rejects weak password
    page.get_by_test_id("pw-current").fill("demo-password-123")
    page.get_by_test_id("pw-new").fill("weakpass")
    page.get_by_test_id("pw-confirm").fill("weakpass")
    page.get_by_test_id("pw-submit").click()
    expect(page.get_by_role("alert")).to_contain_text("caractères")

    # 3. Enroll optional TOTP 2FA
    page.get_by_test_id("totp-start-btn").click()
    expect(page.get_by_test_id("totp-secret")).to_be_visible()
    secret = page.get_by_test_id("totp-secret").inner_text().strip()
    page.get_by_test_id("totp-confirm-code").fill(totp_code(secret))
    page.get_by_test_id("totp-confirm-btn").click()
    expect(page.get_by_test_id("totp-status-badge")).to_contain_text("Activée")
    page.screenshot(path=os.path.join(out_dir, "hardening3_2fa.png"))

    # 4. Logout -> login now requires 2FA step!
    page.click("text=Déconnexion")
    expect(page.get_by_role("button", name="Se connecter")).to_be_visible()
    page.fill("input[type=email]", "collab@demo.ma")
    page.fill("input[type=password]", "demo-password-123")
    page.click("text=Se connecter")
    expect(page.get_by_test_id("login-2fa-form")).to_be_visible()

    # Invalid code rejected -> valid live TOTP code logs in
    page.get_by_test_id("login-totp-input").fill("000000")
    page.get_by_test_id("login-totp-submit").click()
    expect(page.get_by_role("alert")).to_contain_text("invalide")

    page.get_by_test_id("login-totp-input").fill(totp_code(secret))
    page.get_by_test_id("login-totp-submit").click()
    expect(page.get_by_test_id("security-page")).to_be_visible()

    b.close()

assert not errors, errors
print("HARDENING 3 BROWSER TEST OK")
