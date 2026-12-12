import { Link } from "react-router-dom";
import { api, qs } from "../api";
import { useApp } from "../AppContext";
import { apiToCents, formatCents } from "../lib/money";
import { useFetch } from "../lib/useFetch";
import type { DashMonth, Dashboard } from "../types";

const f = (v: string) => formatCents(apiToCents(v));
const MONTHS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];
const mLabel = (m: string) => MONTHS[Number(m.slice(5, 7)) - 1];
const compact = (c: number) => {
  const a = Math.abs(c) / 100;
  return (c < 0 ? "-" : "") + (a >= 1e6 ? (a / 1e6).toFixed(1) + " M" : a >= 1e3 ? Math.round(a / 1e3) + " k" : String(Math.round(a)));
};

function Kpi({ label, value, tone, sub }: { label: string; value: string; tone?: "bad" | "good"; sub?: string }) {
  return (
    <div className="kpi">
      <span className="kpi-label">{label}</span>
      <b className={"kpi-value" + (tone ? " " + tone : "")}>{value}<small> MAD</small></b>
      {sub && <span className="kpi-sub">{sub}</span>}
    </div>
  );
}

/** Grouped bars (produits vs charges) + treasury line. Plain SVG: values are read from the server, nothing is computed here. */
function MonthlyChart({ months }: { months: DashMonth[] }) {
  const W = 720, H = 240, L = 56, R = 12, T = 12, B = 28;
  const vals = months.flatMap((m) => [apiToCents(m.produits), apiToCents(m.charges), apiToCents(m.treasury)]);
  const max = Math.max(1, ...vals), min = Math.min(0, ...vals);
  const y = (v: number) => T + ((max - v) / (max - min)) * (H - T - B);
  const step = (W - L - R) / Math.max(1, months.length);
  const bw = Math.min(18, step / 3);
  const ticks = [0, 1, 2, 3, 4].map((i) => min + ((max - min) * i) / 4);
  const lastActive = months.reduce((k, m, i) => (apiToCents(m.produits) || apiToCents(m.charges) || m.treasury !== months[Math.max(0, i - 1)].treasury ? i : k), 0);
  const line = months.slice(0, lastActive + 1).map((m, i) => `${i ? "L" : "M"}${L + step * i + step / 2},${y(apiToCents(m.treasury))}`).join(" ");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Produits, charges et trésorerie par mois" className="chart">
      {ticks.map((t, i) => (
        <g key={i}><line x1={L} x2={W - R} y1={y(t)} y2={y(t)} className="grid-line" /><text x={L - 6} y={y(t) + 4} textAnchor="end" className="axis">{compact(t)}</text></g>
      ))}
      {months.map((m, i) => {
        const cx = L + step * i + step / 2, p = apiToCents(m.produits), c = apiToCents(m.charges);
        return (
          <g key={m.month}>
            <title>{`${mLabel(m.month)} — produits ${f(m.produits)} · charges ${f(m.charges)} · trésorerie ${f(m.treasury)}`}</title>
            <rect x={cx - bw - 1} y={Math.min(y(p), y(0))} width={bw} height={Math.abs(y(p) - y(0))} className="bar-p" />
            <rect x={cx + 1} y={Math.min(y(c), y(0))} width={bw} height={Math.abs(y(c) - y(0))} className="bar-c" />
            <text x={cx} y={H - 10} textAnchor="middle" className="axis">{mLabel(m.month)}</text>
          </g>
        );
      })}
      <path d={line} className="line-t" fill="none" />
    </svg>
  );
}

export default function Home() {
  const { company, fiscalYear, t } = useApp();
  const { data, error, loading } = useFetch(
    () => (company && fiscalYear ? api<Dashboard>(`/companies/${company.id}/dashboard/` + qs({ fiscal_year: fiscalYear.id })) : Promise.resolve(null)),
    [company?.id, fiscalYear?.id]);
  if (!fiscalYear) return <p className="muted">Aucun exercice. Créez-en un dans Paramètres › Exercices.</p>;
  const fd = (iso: string) => iso.split("-").reverse().join("/");
  const topMax = data ? Math.max(1, ...data.top_charges.map((t) => apiToCents(t.amount))) : 1;
  const alerts: { text: string; to: string }[] = [];
  if (data) {
    if (data.drafts) alerts.push({ text: `${data.drafts} écriture(s) en brouillon à valider`, to: "/compta/ecritures" });
    if (data.open_items) alerts.push({ text: `${data.open_items} ligne(s) de tiers non lettrées`, to: "/compta/lettrage" });
    if (data.dotations_todo) alerts.push({ text: `${data.dotations_todo} dotation(s) aux amortissements à comptabiliser`, to: "/compta/immobilisations" });
  }
  return (
    <div className="dash">
      <div className="dash-head">
        <div>
          <h2>{company?.name}</h2>
          <p className="muted">Exercice du {fd(fiscalYear.start_date)} au {fd(fiscalYear.end_date)} · {data?.fiscal_year_status === "OPEN" ? "ouvert" : "clos"}</p>
        </div>
        <div className="dash-actions">
          <Link className="btn primary" to="/compta/saisie">{t("Nouvelle écriture")}</Link>
          <Link className="btn" to="/compta/balance">{t("Balance")}</Link>
        </div>
      </div>
      {error && <div className="error" role="alert">{error}</div>}
      {loading && !data && <p className="muted">{t("Chargement…")}</p>}
      {data && (
        <>
          <div className="kpis">
            <Kpi label={t("Produits")} value={f(data.produits)} />
            <Kpi label={t("Charges")} value={f(data.charges)} />
            <Kpi label={t("Résultat")} value={f(data.result)} tone={apiToCents(data.result) < 0 ? "bad" : "good"} sub={t("Produits − charges")} />
            <Kpi label={t("Trésorerie")} value={f(data.treasury)} tone={apiToCents(data.treasury) < 0 ? "bad" : undefined} sub={t("Comptes de classe 5")} />
          </div>
          <div className="dash-grid">
            <section className="card">
              <div className="card-title"><h3>{t("Activité mensuelle")}</h3>
                <span className="legend"><i className="sw p" /> {t("Produits")} <i className="sw c" /> {t("Charges")} <i className="sw t" /> {t("Trésorerie cumulée")}</span></div>
              <MonthlyChart months={data.months} />
            </section>
            <aside className="dash-side">
              <section className="card">
                <h3>À traiter</h3>
                {alerts.length ? <ul className="todo">{alerts.map((a) => <li key={a.to}><Link to={a.to}>{a.text}</Link></li>)}</ul>
                  : <p className="muted">Rien à traiter : tout est à jour.</p>}
                <p className="muted small">{data.validated} écriture(s) validée(s) sur l'exercice.</p>
              </section>
              <section className="card">
                <h3>Principales charges</h3>
                {!data.top_charges.length && <p className="muted">Aucune charge comptabilisée.</p>}
                {data.top_charges.map((t) => (
                  <div key={t.code} className="hbar">
                    <div className="hbar-top"><span>{t.code} {t.label}</span><b>{f(t.amount)}</b></div>
                    <div className="hbar-track"><div className="hbar-fill" style={{ width: `${(apiToCents(t.amount) / topMax) * 100}%` }} /></div>
                  </div>
                ))}
              </section>
            </aside>
          </div>
        </>
      )}
      <p className="muted small">Chiffres calculés sur les écritures validées, avant écriture de clôture.</p>
    </div>
  );
}
