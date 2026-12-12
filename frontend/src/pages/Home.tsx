import { ReactNode, useState } from "react";
import { Link } from "react-router-dom";
import { api, qs } from "../api";
import { useApp } from "../AppContext";
import { apiToCents, formatCents } from "../lib/money";
import { useFetch } from "../lib/useFetch";
import type { DashMonth, Dashboard } from "../types";

const f = (v: string) => formatCents(apiToCents(v));
const MONTHS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];
const MONTHS_FULL = ["Janvier", "Février", "Mars", "Avril", "Mai", "Juin", "Juillet", "Août", "Septembre", "Octobre", "Novembre", "Décembre"];
const mLabel = (m: string) => MONTHS[Number(m.slice(5, 7)) - 1] ?? m;
const mFull = (m: string) => `${MONTHS_FULL[Number(m.slice(5, 7)) - 1] ?? m} ${m.slice(0, 4)}`;

const compact = (c: number) => {
  const a = Math.abs(c) / 100;
  return (c < 0 ? "-" : "") + (a >= 1e6 ? (a / 1e6).toFixed(1) + " M" : a >= 1e3 ? Math.round(a / 1e3) + " k" : String(Math.round(a)));
};

/** Safe integer-cents percentage display (1 decimal), avoids float money arithmetic. */
function pctLabel(numCents: number, denCents: number): string | null {
  if (denCents <= 0) return null;
  const tenths = Math.round((numCents * 1000) / denCents);
  const sign = tenths < 0 ? "-" : "";
  const abs = Math.abs(tenths);
  return `${sign}${Math.floor(abs / 10)},${abs % 10} %`;
}

function Icon({ name }: { name: "up" | "down" | "scale" | "bank" | "plus" | "balance" | "book" | "check" | "link" | "bank-rec" | "tax" | "report" }) {
  const props = { width: 17, height: 17, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round" as const, strokeLinejoin: "round" as const, "aria-hidden": true };
  switch (name) {
    case "up": return <svg {...props}><polyline points="22 7 13.5 15.5 8.5 10.5 2 17" /><polyline points="16 7 22 7 22 13" /></svg>;
    case "down": return <svg {...props}><polyline points="22 17 13.5 8.5 8.5 13.5 2 7" /><polyline points="16 17 22 17 22 11" /></svg>;
    case "scale": return <svg {...props}><line x1="12" y1="3" x2="12" y2="21" /><path d="M5 7h14" /><path d="M3 14l2-7 2 7a2 2 0 0 1-4 0Z" /><path d="M17 14l2-7 2 7a2 2 0 0 1-4 0Z" /></svg>;
    case "bank": return <svg {...props}><rect x="2" y="6" width="20" height="12" rx="2" /><circle cx="12" cy="12" r="2.5" /><path d="M6 12h.01M18 12h.01" /></svg>;
    case "plus": return <svg {...props} width={15} height={15}><line x1="12" y1="5" x2="12" y2="19" /><line x1="5" y1="12" x2="19" y2="12" /></svg>;
    case "balance": return <svg {...props} width={15} height={15}><rect x="3" y="3" width="18" height="18" rx="2" /><line x1="3" y1="9" x2="21" y2="9" /><line x1="9" y1="21" x2="9" y2="9" /></svg>;
    case "book": return <svg {...props} width={15} height={15}><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" /><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" /></svg>;
    case "check": return <svg {...props} width={16} height={16}><polyline points="20 6 9 17 4 12" /></svg>;
    case "link": return <svg {...props}><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71" /><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71" /></svg>;
    case "bank-rec": return <svg {...props}><path d="M3 21h18" /><path d="M3 10h18" /><path d="M5 6l7-3 7 3" /><path d="M4 10v11M20 10v11M8 14v3M12 14v3M16 14v3" /></svg>;
    case "tax": return <svg {...props}><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><polyline points="14 2 14 8 20 8" /><line x1="9" y1="15" x2="15" y2="9" /><circle cx="9.5" cy="9.5" r=".5" /><circle cx="14.5" cy="14.5" r=".5" /></svg>;
    case "report": return <svg {...props}><line x1="18" y1="20" x2="18" y2="10" /><line x1="12" y1="20" x2="12" y2="4" /><line x1="6" y1="20" x2="6" y2="14" /></svg>;
  }
}

function Kpi({ label, value, tone, cardTone, icon, sub, pill, pillTone }: {
  label: string;
  value: string;
  tone?: "bad" | "good";
  cardTone: string;
  icon: ReactNode;
  sub?: string;
  pill?: string | null;
  pillTone?: "good" | "bad" | "warn";
}) {
  return (
    <div className={`kpi ${cardTone}`}>
      <div className="kpi-top">
        <span className="kpi-label">{label}</span>
        <span className="kpi-icon">{icon}</span>
      </div>
      <b className={"kpi-value" + (tone ? " " + tone : "")}>{value}<small> MAD</small></b>
      <div className="kpi-foot">
        {sub && <span className="kpi-sub">{sub}</span>}
        {pill && <span className={"kpi-pill" + (pillTone ? " " + pillTone : "")}>{pill}</span>}
      </div>
    </div>
  );
}

/** Interactive grouped bars (produits vs charges) + treasury curve. Plain SVG, server values only. */
function MonthlyChart({ months }: { months: DashMonth[] }) {
  const lastActive = months.reduce(
    (k, m, i) => (apiToCents(m.produits) || apiToCents(m.charges) || m.treasury !== months[Math.max(0, i - 1)].treasury ? i : k),
    0
  );
  const [hovered, setHovered] = useState<number | null>(null);
  const activeIdx = hovered ?? lastActive;
  const active = months[activeIdx];

  const W = 740, H = 260, L = 58, R = 16, T = 16, B = 32;
  const vals = months.flatMap((m) => [apiToCents(m.produits), apiToCents(m.charges), apiToCents(m.treasury)]);
  const max = Math.max(1, ...vals), min = Math.min(0, ...vals);
  const y = (v: number) => T + ((max - v) / (max - min)) * (H - T - B);
  const step = (W - L - R) / Math.max(1, months.length);
  const bw = Math.min(18, step * 0.32);
  const ticks = [0, 1, 2, 3, 4].map((i) => min + ((max - min) * i) / 4);
  const activeMonths = months.slice(0, lastActive + 1);
  const pts = activeMonths.map((m, i) => ({ x: L + step * i + step / 2, y: y(apiToCents(m.treasury)) }));
  const line = pts.map((p, i) => `${i ? "L" : "M"}${p.x},${p.y}`).join(" ");
  const area = pts.length > 1 ? `${line} L${pts[pts.length - 1].x},${y(0)} L${pts[0].x},${y(0)} Z` : "";

  const activeNetCents = active ? apiToCents(active.produits) - apiToCents(active.charges) : 0;

  return (
    <div>
      {active && (
        <div className="chart-strip">
          <div className="chart-metric">
            <span>Période sélectionnée</span>
            <strong>{mFull(active.month)}</strong>
          </div>
          <div className="chart-metric">
            <span>Produits</span>
            <strong className="num" style={{ color: "#059669", textAlign: "start" }}>{f(active.produits)} MAD</strong>
          </div>
          <div className="chart-metric">
            <span>Charges</span>
            <strong className="num" style={{ color: "#d97706", textAlign: "start" }}>{f(active.charges)} MAD</strong>
          </div>
          <div className="chart-metric">
            <span>Résultat du mois</span>
            <strong className={"num " + (activeNetCents < 0 ? "neg" : "ok")} style={{ textAlign: "start" }}>
              {formatCents(activeNetCents)} MAD
            </strong>
          </div>
          <div className="chart-metric">
            <span>Trésorerie cumulée</span>
            <strong className="num" style={{ color: "var(--brand)", textAlign: "start" }}>{f(active.treasury)} MAD</strong>
          </div>
        </div>
      )}
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label="Produits, charges et trésorerie par mois"
        className="chart"
        onMouseLeave={() => setHovered(null)}
      >
        <defs>
          <linearGradient id="grad-produits" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#10b981" />
            <stop offset="100%" stopColor="#059669" />
          </linearGradient>
          <linearGradient id="grad-charges" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#fbbf24" />
            <stop offset="100%" stopColor="#d97706" />
          </linearGradient>
          <linearGradient id="grad-treasury" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#1f4e8c" stopOpacity="0.16" />
            <stop offset="100%" stopColor="#1f4e8c" stopOpacity="0.01" />
          </linearGradient>
        </defs>

        {ticks.map((t, i) => (
          <g key={i}>
            <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} className={t === 0 ? "zero-line" : "grid-line"} />
            <text x={L - 8} y={y(t) + 4} textAnchor="end" className="axis">{compact(t)}</text>
          </g>
        ))}

        {area && <path d={area} className="area-t" />}

        {months.map((m, i) => {
          const x0 = L + step * i;
          const cx = x0 + step / 2;
          const p = apiToCents(m.produits), c = apiToCents(m.charges);
          const isAct = i === activeIdx;
          const hp = Math.abs(y(p) - y(0));
          const hc = Math.abs(y(c) - y(0));
          return (
            <g key={m.month} onMouseEnter={() => setHovered(i)} style={{ cursor: "pointer" }}>
              <title>{`${mFull(m.month)} — produits ${f(m.produits)} · charges ${f(m.charges)} · trésorerie ${f(m.treasury)}`}</title>
              <rect x={x0} y={T} width={step} height={H - T - B} fill="transparent" />
              {isAct && <rect x={x0 + 2} y={T} width={Math.max(0, step - 4)} height={H - T - B} rx={4} className="hover-band" />}
              {hp > 0 && <rect x={cx - bw - 1.5} y={Math.min(y(p), y(0))} width={bw} height={hp} rx={3} className="bar-p" opacity={hovered !== null && !isAct ? 0.55 : 1} />}
              {hc > 0 && <rect x={cx + 1.5} y={Math.min(y(c), y(0))} width={bw} height={hc} rx={3} className="bar-c" opacity={hovered !== null && !isAct ? 0.55 : 1} />}
              <text x={cx} y={H - 10} textAnchor="middle" className={"axis" + (isAct ? " active" : "")}>{mLabel(m.month)}</text>
            </g>
          );
        })}

        {line && <path d={line} className="line-t" fill="none" />}
        {pts.map((pt, i) => (
          <circle
            key={i}
            cx={pt.x}
            cy={pt.y}
            r={i === activeIdx ? 4.8 : 3.2}
            className={"dot-t" + (i === activeIdx ? " active" : "")}
            pointerEvents="none"
          />
        ))}
      </svg>
    </div>
  );
}

export default function Home() {
  const { company, fiscalYear, t } = useApp();
  const { data, error, loading } = useFetch(
    () => (company && fiscalYear ? api<Dashboard>(`/companies/${company.id}/dashboard/` + qs({ fiscal_year: fiscalYear.id })) : Promise.resolve(null)),
    [company?.id, fiscalYear?.id]);

  if (!fiscalYear) return <p className="muted">Aucun exercice. Créez-en un dans Paramètres › Exercices.</p>;

  const fd = (iso: string) => iso.split("-").reverse().join("/");
  const produitsC = data ? apiToCents(data.produits) : 0;
  const chargesC = data ? apiToCents(data.charges) : 0;
  const resultC = data ? apiToCents(data.result) : 0;
  const treasuryC = data ? apiToCents(data.treasury) : 0;
  const topMax = data ? Math.max(1, ...data.top_charges.map((x) => apiToCents(x.amount))) : 1;

  const marginPct = pctLabel(resultC, produitsC);
  const chargeRatio = pctLabel(chargesC, produitsC);

  const alerts: { count: number; text: string; to: string; tone: "warn" | "blue" | "indigo" }[] = [];
  if (data) {
    if (data.drafts) alerts.push({ count: data.drafts, text: `${data.drafts} écriture(s) en brouillon à valider`, to: "/compta/ecritures", tone: "warn" });
    if (data.open_items) alerts.push({ count: data.open_items, text: `${data.open_items} ligne(s) de tiers non lettrées`, to: "/compta/lettrage", tone: "blue" });
    if (data.dotations_todo) alerts.push({ count: data.dotations_todo, text: `${data.dotations_todo} dotation(s) aux amortissements à comptabiliser`, to: "/compta/immobilisations", tone: "indigo" });
  }
  const isOpen = data?.fiscal_year_status === "OPEN";

  return (
    <div className="dash">
      <div className="dash-hero">
        <div className="dash-head">
          <div>
            <div className="dash-title-row">
              <h2>{company?.name}</h2>
              {data && (
                <span className={"badge " + (isOpen ? "ok" : "LOCKED")}>
                  <i className={"dash-dot" + (isOpen ? "" : " closed")} />
                  {isOpen ? "Exercice ouvert" : "Exercice clos"}
                </span>
              )}
            </div>
            <div className="dash-meta">
              <span>Exercice du <strong>{fd(fiscalYear.start_date)}</strong> au <strong>{fd(fiscalYear.end_date)}</strong></span>
              {company?.ice && <><span>·</span><span>ICE <code>{company.ice}</code></span></>}
            </div>
          </div>
          <div className="dash-actions">
            <Link className="btn primary" to="/compta/saisie"><Icon name="plus" /> {t("Nouvelle écriture")}</Link>
            <Link className="btn" to="/compta/balance"><Icon name="balance" /> {t("Balance")}</Link>
            <Link className="btn" to="/compta/grand-livre"><Icon name="book" /> {t("Grand livre")}</Link>
          </div>
        </div>
      </div>

      {error && <div className="error" role="alert">{error}</div>}
      {loading && !data && <p className="muted">{t("Chargement…")}</p>}

      {data && (
        <>
          <div className="kpis">
            <Kpi
              label={t("Produits")}
              value={f(data.produits)}
              cardTone="tone-produits"
              icon={<Icon name="up" />}
              sub="Comptes de classe 7"
            />
            <Kpi
              label={t("Charges")}
              value={f(data.charges)}
              cardTone="tone-charges"
              icon={<Icon name="down" />}
              sub="Comptes de classe 6"
              pill={chargeRatio ? `${chargeRatio} des produits` : null}
              pillTone="warn"
            />
            <Kpi
              label={t("Résultat")}
              value={f(data.result)}
              tone={resultC < 0 ? "bad" : "good"}
              cardTone={resultC < 0 ? "tone-bad" : "tone-good"}
              icon={<Icon name="scale" />}
              sub={t("Produits − charges")}
              pill={marginPct ? `Marge ${marginPct}` : null}
              pillTone={resultC < 0 ? "bad" : "good"}
            />
            <Kpi
              label={t("Trésorerie")}
              value={f(data.treasury)}
              tone={treasuryC < 0 ? "bad" : undefined}
              cardTone="tone-treasury"
              icon={<Icon name="bank" />}
              sub={t("Comptes de classe 5")}
              pill={treasuryC < 0 ? "Solde négatif" : "Solde positif"}
              pillTone={treasuryC < 0 ? "bad" : "good"}
            />
          </div>

          <div className="dash-grid">
            <section className="dash-card">
              <div className="card-title">
                <div>
                  <h3>{t("Activité mensuelle")}</h3>
                  <div className="card-subtitle">Survolez un mois pour afficher le détail mensuel</div>
                </div>
                <span className="legend">
                  <span className="legend-item"><i className="sw p" /> {t("Produits")}</span>
                  <span className="legend-item"><i className="sw c" /> {t("Charges")}</span>
                  <span className="legend-item"><i className="sw t" /> {t("Trésorerie cumulée")}</span>
                </span>
              </div>
              <MonthlyChart months={data.months} />
            </section>

            <aside className="dash-side">
              <section className="dash-card">
                <div className="card-title">
                  <h3>À traiter</h3>
                  <span className={"badge " + (alerts.length ? "" : "ok")}>
                    {alerts.length ? `${alerts.length} point(s)` : "À jour"}
                  </span>
                </div>
                {alerts.length ? (
                  <ul className="todo-list">
                    {alerts.map((a) => (
                      <li key={a.to}>
                        <Link to={a.to} className="todo-item">
                          <span className="todo-left">
                            <span className={`todo-pill ${a.tone}`}>{a.count}</span>
                            <span>{a.text}</span>
                          </span>
                          <span className="todo-chev" aria-hidden="true">›</span>
                        </Link>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <div className="todo-clear"><Icon name="check" /> Rien à traiter : tout est à jour.</div>
                )}
                <div className="mini-stats">
                  <div className="mini-stat">
                    <span>Écritures validées</span>
                    <strong className="num" style={{ textAlign: "start" }}>{data.validated}</strong>
                  </div>
                  <div className="mini-stat">
                    <span>Brouillons</span>
                    <strong className="num" style={{ textAlign: "start", color: data.drafts > 0 ? "#b45309" : undefined }}>{data.drafts}</strong>
                  </div>
                </div>
              </section>

              <section className="dash-card">
                <div className="card-title">
                  <h3>Principales charges</h3>
                  <span className="badge">Top 5 · Classe 6</span>
                </div>
                {!data.top_charges.length && <p className="muted" style={{ margin: 0 }}>Aucune charge comptabilisée.</p>}
                {data.top_charges.map((ch) => {
                  const amtC = apiToCents(ch.amount);
                  const share = chargesC > 0 ? Math.round((amtC * 100) / chargesC) : null;
                  return (
                    <Link key={ch.code} to={`/compta/grand-livre?account=${encodeURIComponent(ch.code)}`} className="hbar">
                      <div className="hbar-top">
                        <span className="hbar-name">
                          <span className="hbar-code">{ch.code}</span>
                          <span>{ch.label}</span>
                        </span>
                        <span className="hbar-amt">
                          <b>{f(ch.amount)}</b>
                          {share !== null && <span className="hbar-pct">{share}%</span>}
                        </span>
                      </div>
                      <div className="hbar-track">
                        <div className="hbar-fill" style={{ width: `${Math.max(3, (amtC / topMax) * 100)}%` }} />
                      </div>
                    </Link>
                  );
                })}
              </section>
            </aside>
          </div>

          <div className="quick-grid">
            <Link to="/compta/lettrage" className="quick-card">
              <span className="quick-ico"><Icon name="link" /></span>
              <div>
                <div className="quick-title">Lettrage tiers</div>
                <div className="quick-desc">{data.open_items} ligne(s) ouverte(s) à rapprocher</div>
              </div>
            </Link>
            <Link to="/compta/rapprochement" className="quick-card">
              <span className="quick-ico"><Icon name="bank-rec" /></span>
              <div>
                <div className="quick-title">Rapprochement bancaire</div>
                <div className="quick-desc">Import de relevés et état de rapprochement</div>
              </div>
            </Link>
            <Link to="/tva/declarations" className="quick-card">
              <span className="quick-ico"><Icon name="tax" /></span>
              <div>
                <div className="quick-title">Déclarations TVA</div>
                <div className="quick-desc">Calcul mensuel/trimestriel et détail par ICE</div>
              </div>
            </Link>
            <Link to="/etats/BILAN" className="quick-card">
              <span className="quick-ico"><Icon name="report" /></span>
              <div>
                <div className="quick-title">États financiers</div>
                <div className="quick-desc">Bilan, CPC, ESG et tableau de financement</div>
              </div>
            </Link>
          </div>
        </>
      )}

      <p className="dash-foot">Chiffres calculés sur les écritures validées, avant écriture de clôture.</p>
    </div>
  );
}
