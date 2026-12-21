import { Link, NavLink, Outlet } from "react-router-dom";
import { useApp } from "./AppContext";
import { useDesktop } from "./components/DesktopGate";
import { NAV } from "./nav";

export default function Layout() {
  const { user, companies, company, fiscalYears, fiscalYear, setCompanyId, setFiscalYearId, logout, t } = useApp();
  const { desktopMode, config, licenseStatus, licenseReadOnly } = useDesktop();
  const showDesktopLicenseUi = desktopMode && config?.mode !== "cloud";
  return (
    <div className="shell">
      <a href="#main-content" className="skip-link" data-testid="skip-link">
        {t("Aller au contenu principal")}
      </a>
      <aside className="sidebar" aria-label={t("Navigation principale")}>
        <div className="brand">
          <img src="/logo-mark-dark.svg" alt="" className="brand-mark" width={26} height={26} />
          <span>Compta<span className="brand-tld">.ma</span></span>
        </div>
        {NAV.map((s) => (
          <nav key={s.title} aria-label={t(s.title)}>
            <div className="nav-title">{t(s.title)}</div>
            {s.items.map((i) => (
              <NavLink key={i.to} to={i.to} end={i.to === "/"} className={({ isActive }) => "nav-item" + (isActive ? " active" : "")}>
                {t(i.label)}{i.soon && <span className="soon">{t("bientôt")}</span>}
              </NavLink>
            ))}
            {desktopMode && s.title === "Paramètres" && (
              <>
                <NavLink to="/parametres/connexion" className={({ isActive }) => "nav-item" + (isActive ? " active" : "")} data-testid="nav-desktop-conn">
                  Connexion serveur
                </NavLink>
                {showDesktopLicenseUi && (
                  <NavLink to="/parametres/licence" className={({ isActive }) => "nav-item" + (isActive ? " active" : "")} data-testid="nav-desktop-license">
                    Licence
                  </NavLink>
                )}
              </>
            )}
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
          <span className="muted">{user?.email}</span>
          <button type="button" onClick={() => logout()}>{t("Déconnexion")}</button>
        </header>
        {showDesktopLicenseUi && licenseReadOnly && (
          <div className="license-banner" role="alert" data-testid="license-expired-banner">
            <span>
              <strong>
                {licenseStatus?.status === "expired"
                  ? "Licence expirée — veuillez la renouveler."
                  : licenseStatus?.status === "invalid_signature"
                    ? "Jeton de licence invalide — veuillez réactiver votre licence."
                    : "Aucune licence active — veuillez activer votre licence."}
              </strong>{" "}
              Mode lecture seule actif : vos données restent consultables mais les modifications sont bloquées.
            </span>
            <Link to="/parametres/licence" className="btn">Activer / renouveler</Link>
          </div>
        )}
        <main id="main-content" className="content" tabIndex={-1}>
          {company ? <Outlet /> : <p className="muted">Aucune société accessible. Demandez à un administrateur de vous donner accès.</p>}
        </main>
      </div>
    </div>
  );
}
