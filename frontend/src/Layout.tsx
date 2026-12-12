import { NavLink, Outlet } from "react-router-dom";
import { useApp } from "./AppContext";
import { NAV } from "./nav";

export default function Layout() {
  const { user, companies, company, fiscalYears, fiscalYear, setCompanyId, setFiscalYearId, logout, lang, setLang, t } = useApp();
  return (
    <div className="shell">
      <a href="#main-content" className="skip-link" data-testid="skip-link">
        {t("Aller au contenu principal")}
      </a>
      <aside className="sidebar" aria-label={t("Navigation principale")}>
        <div className="brand">Compta MA</div>
        {NAV.map((s) => (
          <nav key={s.title} aria-label={t(s.title)}>
            <div className="nav-title">{t(s.title)}</div>
            {s.items.map((i) => (
              <NavLink key={i.to} to={i.to} end={i.to === "/"} className={({ isActive }) => "nav-item" + (isActive ? " active" : "")}>
                {t(i.label)}{i.soon && <span className="soon">{t("bientôt")}</span>}
              </NavLink>
            ))}
          </nav>
        ))}
      </aside>
      <div className="main">
        <header className="topbar">
          <label>{t("Société")}
            <select aria-label={t("Société")} value={company?.id ?? ""} onChange={(e) => setCompanyId(e.target.value)}>
              {companies.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </label>
          <label>{t("Exercice")}
            <select aria-label={t("Exercice")} value={fiscalYear?.id ?? ""} onChange={(e) => setFiscalYearId(e.target.value)}>
              {fiscalYears.map((y) => (
                <option key={y.id} value={y.id}>
                  {y.start_date.slice(0, 4)}{y.start_date.slice(0, 4) !== y.end_date.slice(0, 4) ? "–" + y.end_date.slice(0, 4) : ""} ({y.status === "OPEN" ? t("ouvert") : y.status === "LOCKED" ? t("clôturé") : t("clôture provisoire")})
                </option>
              ))}
            </select>
          </label>
          <span className="spacer" />
          <button
            type="button"
            onClick={() => setLang(lang === "fr" ? "ar" : "fr")}
            data-testid="lang-toggle"
            aria-label={lang === "fr" ? "Passer en arabe (RTL)" : "Passer en français (LTR)"}
          >
            {lang === "fr" ? "العربية" : "FR"}
          </button>
          <span className="muted">{user?.email}</span>
          <button type="button" onClick={() => logout()}>{t("Déconnexion")}</button>
        </header>
        <main id="main-content" className="content" tabIndex={-1}>
          {company ? <Outlet /> : <p className="muted">Aucune société accessible. Demandez à un administrateur de vous donner accès.</p>}
        </main>
      </div>
    </div>
  );
}
