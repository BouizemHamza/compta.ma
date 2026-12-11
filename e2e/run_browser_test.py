import sys
from playwright.sync_api import sync_playwright, expect

BASE = "http://127.0.0.1:8000"
errors = []
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1366, "height": 768})
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "401" not in m.text and "400 (Bad Request)" not in m.text else None)
    page.goto(BASE)
    # wrong password
    page.fill("input[type=email]", "expert@demo.ma"); page.fill("input[type=password]", "wrong")
    page.click("text=Se connecter")
    expect(page.get_by_role("alert")).to_contain_text("incorrect")
    page.fill("input[type=password]", "demo-password-123"); page.click("text=Se connecter")
    expect(page.get_by_role("heading", name="DEMO SARL")).to_be_visible()
    expect(page.get_by_text("Trésorerie")).to_be_visible()
    # one app: all modules in nav
    for t in ["Comptabilité", "TVA", "États financiers", "Paie", "INEO"]:
        expect(page.locator(".nav-title", has_text=t)).to_be_visible()
    page.screenshot(path="/tmp/e2e/1_home.png")

    # --- Saisie
    page.click("text=Saisie des écritures")
    page.get_by_label("Libellé de l'écriture").fill("Achat test E2E")
    cell = lambda name, n: page.get_by_label(f"{name} ligne {n}")
    cell("Compte", 1).click(); cell("Compte", 1).fill("611")
    expect(page.get_by_role("listbox").get_by_role("option").first).to_contain_text("6111")
    page.keyboard.press("Enter")            # accept 6111, go to Libellé
    page.keyboard.press("Enter")            # Libellé -> Débit
    page.keyboard.type("1 000,50"); page.keyboard.press("Enter")   # debit then skip credit -> row 2 col 0
    # row 2 should be prefilled with the balancing credit
    expect(cell("Crédit", 2)).to_have_value("1 000,50")
    cell("Compte", 2).fill("4411"); page.keyboard.press("Enter")
    expect(cell("Libellé", 2)).to_be_focused()
    # now break the balance: credit 900
    cell("Crédit", 2).fill("900")
    expect(page.get_by_test_id("diff")).to_contain_text("100,50")
    page.keyboard.press("Control+Enter")
    expect(page.get_by_role("status")).to_contain_text("déséquilibrée")
    page.screenshot(path="/tmp/e2e/2_unbalanced.png")
    # unknown account is refused on Enter
    cell("Compte", 2).fill("99999"); cell("Compte", 2).press("Enter")
    expect(page.locator(".error-inline")).to_contain_text("inconnu")
    expect(cell("Compte", 2)).to_be_focused()
    cell("Compte", 2).fill("4411"); cell("Compte", 2).press("Enter")
    expect(cell("Libellé", 2)).to_be_focused()
    # both sides on one line are impossible: typing a debit clears the credit
    cell("Crédit", 2).fill("1000,50")
    expect(page.get_by_test_id("diff")).to_contain_text("0,00 ✓")
    page.keyboard.press("Control+Enter")
    expect(page.get_by_role("status")).to_contain_text("validée")
    msg = page.get_by_role("status").inner_text(); print("SAVED:", msg)
    page.screenshot(path="/tmp/e2e/3_validated.png")

    # --- Entries list shows it as validated, read only
    page.click("text=Écritures >> nth=0") if False else page.get_by_role("link", name="Écritures", exact=True).click()
    row = page.locator("tr", has_text="Achat test E2E")
    expect(row).to_contain_text("Validée")
    expect(row.get_by_role("button", name="Modifier")).to_have_count(0)
    page.screenshot(path="/tmp/e2e/4_entries.png")
    # bulk-validate one of the demo drafts
    page.get_by_label("Statut").select_option("DRAFT")
    expect(page.locator("tbody tr")).to_have_count(2)
    page.get_by_role("checkbox").first.check()
    page.get_by_role("button", name="Valider la sélection (1)").click()
    expect(page.get_by_role("status")).to_contain_text("1 validée(s)")
    expect(page.locator("tbody tr")).to_have_count(1)
    # draft: validate one
    page.select_option("select >> nth=2", "DRAFT") if False else None
    # --- Balance
    page.get_by_role("link", name="Balance générale").click()
    expect(page.locator("tr", has_text="Achats de marchandises")).to_contain_text("59\u00a0600,50")
    totals = page.locator("tfoot").inner_text(); print("TOTALS:", totals.replace("\n", " | "))
    page.screenshot(path="/tmp/e2e/5_balance.png")

    # ---------------- STEP 2: master data
    page.get_by_role("link", name="Plan comptable").click()
    page.get_by_role("button", name="Nouveau compte").click()
    page.get_by_label("Code", exact=True).fill("6119"); page.get_by_label("Intitulé", exact=True).fill("Achats test E2E")
    page.get_by_role("button", name="Enregistrer").click()
    expect(page.get_by_role("status")).to_contain_text("6119 créé")
    page.get_by_placeholder("code ou intitulé").fill("6119")
    expect(page.get_by_test_id("accounts").locator("tbody tr")).to_have_count(1)
    # duplicate refused
    page.get_by_role("button", name="Nouveau compte").click()
    page.get_by_label("Code", exact=True).fill("6119"); page.get_by_label("Intitulé", exact=True).fill("Doublon")
    page.get_by_role("button", name="Enregistrer").click()
    expect(page.get_by_role("alert")).to_contain_text("existe déjà")
    page.get_by_role("button", name="Annuler").click()
    # chart import: a file with errors imports nothing, a good file imports
    open("/tmp/e2e/bad.csv", "w").write("code;label;type\n6130;Achats A;general\nABC;Mauvais;general\n")
    open("/tmp/e2e/good.csv", "w").write("code;label;type;lettrable\n6130;Achats A;general;0\n6131;Achats B;general;0\n34215;Clients divers;client;1\n")
    page.get_by_role("button", name="Importer un plan…").click()
    page.get_by_label("Fichier à importer").set_input_files("/tmp/e2e/bad.csv")
    expect(page.get_by_test_id("import-summary")).to_contain_text("1 erreur")
    expect(page.get_by_role("button", name="Importer", exact=True)).to_be_disabled()
    page.get_by_label("Fichier à importer").set_input_files("/tmp/e2e/good.csv")
    expect(page.get_by_test_id("import-summary")).to_contain_text("3 à créer")
    page.get_by_role("button", name="Importer", exact=True).click()
    expect(page.get_by_text("Import terminé : 3 créé(s)")).to_be_visible()
    page.get_by_label("Fichier à importer").set_input_files("/tmp/e2e/good.csv")   # second run: nothing to do
    expect(page.get_by_test_id("import-summary")).to_contain_text("3 inchangé(s)")
    page.get_by_role("button", name="Fermer").click()
    page.get_by_placeholder("code ou intitulé").fill("6131")
    expect(page.get_by_test_id("accounts").locator("tbody tr")).to_have_count(1)

    # tiers: automatic auxiliary account
    page.get_by_role("link", name="Tiers", exact=True).click()
    page.get_by_role("button", name="Nouveau tiers").click()
    page.get_by_label("Nom du tiers").fill("Client E2E SARL"); page.get_by_label("ICE du tiers").fill("003333333000055")
    page.get_by_role("button", name="Enregistrer").click()
    expect(page.get_by_role("status")).to_contain_text("compte 34210003")
    page.get_by_role("button", name="Nouveau tiers").click()
    page.get_by_label("Nom du tiers").fill("Mauvais ICE"); page.get_by_label("ICE du tiers").fill("123")
    page.get_by_role("button", name="Enregistrer").click()
    expect(page.get_by_role("alert")).to_contain_text("ICE")
    page.get_by_role("button", name="Annuler").click()

    # journals and TVA codes
    page.get_by_role("link", name="Journaux").click()
    page.get_by_role("button", name="Nouveau journal").click()
    page.get_by_label("Code journal").fill("BQ2"); page.get_by_label("Nom du journal").fill("Banque 2"); page.get_by_label("Contrepartie").fill("5141")
    page.get_by_role("button", name="Enregistrer").click()
    expect(page.get_by_role("status")).to_contain_text("Journal enregistré")
    expect(page.locator("tr", has_text="BQ2")).to_be_visible()
    page.get_by_role("link", name="Codes TVA").click()
    page.get_by_role("button", name="Nouveau code").click()
    page.get_by_label("Code TVA").fill("TVA20E2E"); page.get_by_label("Libellé TVA").fill("TVA 20% test"); page.get_by_label("Compte de TVA").fill("4455")
    page.get_by_role("button", name="Enregistrer").click()
    expect(page.locator("tr", has_text="TVA20E2E")).to_be_visible()

    # accounting settings + company
    page.get_by_role("link", name="Paramètres comptables").click()
    expect(page.get_by_label("Compte résultat bénéfice")).to_have_value("1191")
    page.get_by_label("Compte résultat bénéfice").fill("7777"); page.get_by_role("button", name="Enregistrer").click()
    expect(page.get_by_role("alert")).to_contain_text("inconnu")
    page.get_by_label("Compte résultat bénéfice").fill("1191"); page.get_by_role("button", name="Enregistrer").click()
    expect(page.get_by_role("status")).to_contain_text("enregistrés")
    page.get_by_role("link", name="Société", exact=True).click()
    page.get_by_label("Modèle comptable").select_option("SIMPLIFIE"); page.get_by_role("button", name="Enregistrer").click()
    expect(page.get_by_role("status")).to_contain_text("Société enregistrée")
    page.get_by_label("Modèle comptable").select_option("NORMAL"); page.get_by_role("button", name="Enregistrer").click()
    expect(page.get_by_role("status")).to_contain_text("Société enregistrée")

    # Saisie: choosing a tiers fills its auxiliary account
    page.get_by_role("link", name="Saisie des écritures").click()
    page.get_by_label("Colonnes avancées").check()
    page.get_by_label("Tiers ligne 1").select_option(label="Client E2E SARL")
    expect(page.get_by_label("Compte ligne 1")).to_have_value("34210003")

    # fiscal-year closing cycle through the screen
    page.get_by_role("link", name="Exercices").click()
    card = page.get_by_test_id("year-card").filter(has_text="01/01/2026 → 31/12/2026")
    expect(card).to_contain_text("Ouvert")
    expect(card.get_by_role("button", name="1. Clôturer provisoirement")).to_be_disabled()   # 1 draft left
    page.get_by_role("link", name="Écritures", exact=True).click()
    page.get_by_label("Statut").select_option("DRAFT")
    page.get_by_role("checkbox").first.check()
    page.get_by_role("button", name="Valider la sélection (1)").click()
    expect(page.get_by_role("status")).to_contain_text("1 validée(s)")
    page.get_by_role("link", name="Exercices").click()
    card = page.get_by_test_id("year-card").filter(has_text="01/01/2026 → 31/12/2026")
    card.get_by_role("button", name="1. Clôturer provisoirement").click()
    expect(card).to_contain_text("Clôture provisoire")
    card.get_by_role("button", name="Créer l'exercice suivant").click()
    expect(card.get_by_text("Exercice suivant : créé")).to_be_visible()
    card.get_by_role("button", name="Générer").nth(0).click()
    expect(card).to_contain_text("brouillon généré")
    card.get_by_role("button", name="Générer").nth(1).click()
    page.once("dialog", lambda d: d.accept())
    card.get_by_role("button", name="Verrouiller définitivement").click()
    expect(card).to_contain_text("Verrouillé")
    expect(page.get_by_test_id("year-card").filter(has_text="01/01/2027")).to_contain_text("Ouvert")
    page.screenshot(path="/tmp/e2e/6_year_locked.png")
    # placeholder module
    page.get_by_role("link", name="Paie").click()
    expect(page.get_by_text("bientôt disponible").first).to_be_visible()
    # logout
    page.click("text=Déconnexion")
    expect(page.get_by_role("button", name="Se connecter")).to_be_visible()
    b.close()
print("CONSOLE/PAGE ERRORS:", errors)
sys.exit(1 if errors else 0)
