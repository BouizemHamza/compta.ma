import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, qs } from "../api";
import { useApp } from "../AppContext";
import { Banner } from "../components/common";
import { formatCents } from "../lib/money";
import { cents, KIND_ROUTES, KIND_TITLES, splitSides, variation, verdict, type StmtCheck, type StmtLine } from "../lib/statements";
import { useFetch } from "../lib/useFetch";

interface Computed {
  kind: string; message: string; ok: boolean | null; lines: StmtLine[]; checks: StmtCheck[];
  template: { id: string; name: string; version: string; is_placeholder: boolean; source_note: string; valid_from: string } | null;
  previous_year: { start_date: string; end_date: string } | null;
}
interface LineDetail { code: string; label: string; formula: string; refs: string[]; accounts: { function: string; code: string; label: string; debit: string; credit: string; net: string }[] }

const fm = (v: string | null) => { const c = cents(v); return c === null ? "" : formatCents(c); };

export default function EtatsFinanciers() {
  const { kind: route = "bilan" } = useParams();
  const kind = KIND_ROUTES[route] ?? "BILAN";
  const { company, fiscalYear } = useApp();
  const [openLine, setOpenLine] = useState<{ kind: string; code: string } | null>(null);
  const open = openLine && openLine.kind === kind ? openLine.code : "";
  const setOpen = (code: string) => setOpenLine(code ? { kind, code } : null);
  const { data, error, loading } = useFetch(
    () => (company && fiscalYear ? api<Computed>(`/companies/${company.id}/statements/compute/` + qs({ kind, fiscal_year: fiscalYear.id })) : Promise.resolve(null)),
    [company?.id, fiscalYear?.id, kind]);
  const detail = useFetch(
    () => (company && fiscalYear && open ? api<LineDetail>(`/companies/${company.id}/statements/line/` + qs({ kind, fiscal_year: fiscalYear.id, code: open })) : Promise.resolve(null)),
    [company?.id, fiscalYear?.id, kind, open]);
  const href = (fmt: string) => `/api/companies/${company?.id}/statements/compute/` + qs({ kind, fiscal_year: fiscalYear?.id, format: fmt });
  const v = data ? verdict(data.checks) : null;

  function table(lines: StmtLine[], testId: string) {
    return (
      <table className="grid" data-testid={testId}>
        <thead><tr><th>Code</th><th>Libellé</th><th className="num">Exercice N</th><th className="num">N-1</th><th className="num">Variation</th></tr></thead>
        <tbody>
          {lines.map((l) => {
            const delta = variation(l);
            return (
              <tr key={l.code} className={l.error ? "row-error" : undefined}>
                <td>{l.formula ? <button className="link" onClick={() => setOpen(l.code)} title="Voir les comptes">{l.code}</button> : l.code}</td>
                <td style={{ paddingLeft: 6 + l.level * 18, fontWeight: l.formula ? undefined : 600 }}>{l.label}{l.error && <span className="error-inline"> — {l.error}</span>}</td>
                <td className="num" data-testid={`n-${l.code}`}>{fm(l.n)}</td>
                <td className="num">{fm(l.n1)}</td>
                <td className="num">{delta === null ? "" : formatCents(delta)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    );
  }

  const sides = data ? splitSides(data.lines) : null;
  const hasSides = !!sides && (sides.actif.length > 0 || sides.passif.length > 0);

  return (
    <div>
      <h2>{KIND_TITLES[kind] ?? kind}</h2>
      {error && <div className="error">{error}</div>}
      {loading && !data && <p className="muted">Chargement…</p>}
      {data && !data.template && (
        <div className="card">
          <p>{data.message}</p>
          <Link to="/etats/modeles">Ouvrir les modèles d'états</Link>
        </div>
      )}
      {data?.template && (
        <>
          {data.template.is_placeholder && (
            <div className="error" role="alert" data-testid="placeholder-warning">
              Modèle FICTIF (PLACEHOLDER) : ce n'est pas le modèle officiel. Ne pas utiliser pour une liasse réelle tant que l'expert n'a pas fourni le modèle officiel.
            </div>
          )}
          <p className="muted small">Modèle : {data.template.name} {data.template.version && `(${data.template.version})`} — valide depuis le {data.template.valid_from.split("-").reverse().join("/")}
            {data.previous_year ? ` — comparatif : exercice clos le ${data.previous_year.end_date.split("-").reverse().join("/")}` : " — pas d'exercice précédent"}</p>
          <div className={v === "fail" ? "error" : "info"} data-testid="checks" role={v === "fail" ? "alert" : "status"}>
            <strong>{v === "fail" ? "Contrôles : ÉCHEC" : "Contrôles : OK"}</strong>
            <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
              {data.checks.map((c) => (
                <li key={c.code} data-testid={`check-${c.code}`}>{c.ok ? "✓" : "✗"} {c.label}{!c.ok && <> — {c.detail}{c.expected !== null && ` (attendu ${fm(c.expected)}, obtenu ${fm(c.actual)})`}</>}</li>
              ))}
            </ul>
          </div>
          <div className="toolbar">
            <a className="btn" data-testid="export-pdf" href={href("pdf")}>PDF</a>
            <a className="btn" data-testid="export-xlsx" href={href("xlsx")}>Excel</a>
            <a className="btn" data-testid="export-csv" href={href("csv")}>CSV</a>
          </div>
          {hasSides && sides ? (
            <div className="two-cols">
              <div><h3>Actif</h3>{table(sides.actif, "stmt-actif")}</div>
              <div><h3>Passif</h3>{table(sides.passif, "stmt-passif")}</div>
            </div>
          ) : table(data.lines, "stmt-table")}
          {data.lines.length === 0 && <p className="muted">Le modèle ne contient aucune ligne.</p>}
          {open && (
            <div className="card" data-testid="line-detail">
              <div className="card-title"><h3>Ligne {open}</h3><button onClick={() => setOpen("")}>Fermer</button></div>
              {detail.loading && <p className="muted">Chargement…</p>}
              {detail.error && <div className="error">{detail.error}</div>}
              {detail.data && (
                <>
                  <p className="small"><code>{detail.data.formula}</code></p>
                  {detail.data.refs.length > 0 && <p className="small">Lignes utilisées : {detail.data.refs.map((r) => <button key={r} className="link" onClick={() => setOpen(r)}>{r}</button>)}</p>}
                  <table className="grid">
                    <thead><tr><th>Fonction</th><th>Compte</th><th>Intitulé</th><th className="num">Débit</th><th className="num">Crédit</th><th className="num">Solde (D-C)</th></tr></thead>
                    <tbody>
                      {detail.data.accounts.map((a) => (
                        <tr key={a.function + a.code}>
                          <td>{a.function}</td>
                          <td><Link to={`/compta/grand-livre?account=${a.code}`} title="Voir le grand livre et les écritures">{a.code}</Link></td>
                          <td>{a.label}</td><td className="num">{fm(a.debit)}</td><td className="num">{fm(a.credit)}</td><td className="num">{fm(a.net)}</td>
                        </tr>
                      ))}
                      {!detail.data.accounts.length && <tr><td colSpan={6} className="muted">Aucun compte mouvementé pour cette ligne.</td></tr>}
                    </tbody>
                  </table>
                </>
              )}
            </div>
          )}
        </>
      )}
      {!fiscalYear && <Banner kind="error">Aucun exercice sélectionné.</Banner>}
    </div>
  );
}
