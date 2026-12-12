"""Browser test of hardening item (6): Arabic/RTL pass on main screens + keyboard/accessibility pass."""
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


def assert_no_horizontal_overflow(page, label: str):
    ov = page.evaluate("() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth })")
    assert ov["sw"] <= ov["cw"] + 2, f"Horizontal overflow on {label}: scrollWidth={ov['sw']} > clientWidth={ov['cw']}"


with sync_playwright() as p:
    launch_kw = {"args": ["--no-sandbox"]}
    if CHROME:
        launch_kw["executable_path"] = CHROME
    b = p.chromium.launch(**launch_kw)
    page = b.new_page(viewport={"width": 1366, "height": 900})
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("requestfailed", lambda r: errors.append(f"REQFAIL {r.url}: {r.failure}") if BASE in r.url else None)
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "401" not in m.text and "400 (Bad Request)" not in m.text and "ERR_NAME_NOT_RESOLVED" not in m.text and "Permissions policy violation: unload" not in m.text else None)

    # 1. Login page: switch FR -> AR (RTL)
    page.goto(BASE)
    expect(page.get_by_test_id("lang-toggle")).to_have_text("العربية")
    assert page.evaluate("() => document.documentElement.dir") in ("", "ltr")
    page.get_by_test_id("lang-toggle").click()
    assert page.evaluate("() => [document.documentElement.lang, document.documentElement.dir]") == ["ar", "rtl"]
    expect(page.get_by_role("button", name="تسجيل الدخول")).to_be_visible()
    assert_no_horizontal_overflow(page, "login-ar")

    # 2. Log in in Arabic RTL mode
    page.fill("input[type=email]", "expert@demo.ma")
    page.fill("input[type=password]", "demo-password-123")
    page.get_by_role("button", name="تسجيل الدخول").click()
    expect(page.get_by_role("heading", name="DEMO SARL")).to_be_visible()

    # Verify sidebar is visually on the RIGHT in RTL (sidebar.x > main.x)
    aside_box = page.locator("aside.sidebar").bounding_box()
    main_box = page.locator("main#main-content").bounding_box()
    assert aside_box and main_box and aside_box["x"] > main_box["x"], f"Expected sidebar on right in RTL: {aside_box} vs {main_box}"
    expect(page.locator("main")).to_contain_text("العائدات")
    assert_no_horizontal_overflow(page, "home-ar")
    page.screenshot(path=os.path.join(out_dir, "hardening6_home_ar.png"))

    # 3. Check main screens in Arabic RTL + numeric LTR isolation
    page.get_by_role("link", name="لوحة المكتب", exact=True).click()
    expect(page.get_by_role("heading", name="لوحة قيادة المكتب")).to_be_visible()
    assert_no_horizontal_overflow(page, "cabinet-ar")

    page.get_by_role("link", name="إدخال القيود", exact=True).click()
    expect(page.get_by_role("heading", name="إدخال القيود")).to_be_visible()
    assert_no_horizontal_overflow(page, "saisie-ar")

    page.get_by_role("link", name="القيود المحاسبية", exact=True).click()
    expect(page.get_by_role("heading", name="القيود المحاسبية")).to_be_visible()
    assert_no_horizontal_overflow(page, "entries-ar")

    page.get_by_role("link", name="ميزان المراجعة العام", exact=True).click()
    expect(page.get_by_role("heading", name="ميزان المراجعة العام")).to_be_visible()
    num_dir = page.locator("table[data-testid=balance] th.num").first.evaluate("el => getComputedStyle(el).direction")
    assert num_dir == "ltr", f"Expected numeric column direction=ltr in RTL, got {num_dir}"
    assert_no_horizontal_overflow(page, "balance-ar")
    page.screenshot(path=os.path.join(out_dir, "hardening6_balance_ar.png"))

    # 4. Keyboard & accessibility checks: skip-link focusable & moves into viewport, lang toggle via Enter -> FR LTR
    skip = page.get_by_test_id("skip-link")
    skip.focus()
    skip_box = skip.bounding_box()
    assert skip_box and skip_box["x"] >= 0 and skip_box["width"] > 50, f"Skip link not visible on focus: {skip_box}"

    toggle = page.get_by_test_id("lang-toggle")
    toggle.focus()
    page.keyboard.press("Enter")
    assert page.evaluate("() => [document.documentElement.lang, document.documentElement.dir]") == ["fr", "ltr"]
    expect(page.get_by_role("heading", name="Balance générale")).to_be_visible()
    aside_ltr = page.locator("aside.sidebar").bounding_box()
    main_ltr = page.locator("main#main-content").bounding_box()
    assert aside_ltr and main_ltr and aside_ltr["x"] < main_ltr["x"], f"Expected sidebar on left in LTR: {aside_ltr} vs {main_ltr}"

    b.close()

assert not errors, errors
print("HARDENING 6 BROWSER TEST OK")
