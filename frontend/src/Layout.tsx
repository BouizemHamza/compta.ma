import { NavLink, Outlet } from "react-router-dom";
import { useApp } from "./AppContext";
import { NAV } from "./nav";

export default function Layout() {
  const { user, companies, company, fiscalYears, fiscalYear, setCompanyId, setFiscalYearId, logout } = useApp();
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">Compta MA</div>
        {NAV.map((s) => (
          <nav key={s.title}>
            <div className="nav-title">{s.title}</div>
            {s.items.map((i) => (
              <NavLink key={i.to} to={i.to} end={i.to === "/"} className={({ isActive }) => "nav-item" + (isActive ? " active" : "")}>
                {i.label}{i.soon && <span className="soon">bientôt</span>}
              </NavLink>
            ))}
          </nav>
        ))}
      </aside>
      <div className="main">
        <header className="topbar">
          <label>Société
            <select aria-label="Société" value={company?.id ?? ""} onChange={(e) => setCompanyId(e.target.value)}>
              {companies.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </label>
          <label>Exercice
            <select aria-label="Exercice" value={fiscalYear?.id ?? ""} onChange={(e) => setFiscalYearId(e.target.value)}>
              {fiscalYears.map((y) => (
                <option key={y.id} value={y.id}>{y.start_date.slice(0, 4)}{y.start_date.slice(0, 4) !== y.end_date.slice(0, 4) ? "–" + y.end_date.slice(0, 4) : ""} ({y.status === "OPEN" ? "ouvert" : y.status === "LOCKED" ? "clôturé" : "clôture provisoire"})</option>
              ))}
            </select>
          </label>
          <span className="spacer" />
          <span className="muted">{user?.email}</span>
          <button onClick={() => logout()}>Déconnexion</button>
        </header>
        <main className="content">
          {company ? <Outlet /> : <p className="muted">Aucune société accessible. Demandez à un administrateur de vous donner accès.</p>}
        </main>
      </div>
    </div>
  );
}
