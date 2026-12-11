import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { useApp } from "../AppContext";
import { Banner } from "../components/common";
import ReportView from "../components/ReportView";
import { apiToCents, formatCents } from "../lib/money";
import { useFetch } from "../lib/useFetch";
import type { TvaDeclarationDto, TvaPeriodDto } from "../types";

const fd = (iso: string) => iso.split("-").reverse().join("/");
const fm = (v: string) => formatCents(apiToCents(v));
const STATUS: Record<string, string> = { DRAFT: "Brouillon", VALIDATED: "Validée", FILED: "Déposée" };
type Msg = { kind: "ok" | "error"; text: string } | null;

export default function TvaDeclarations() {
  const { company, can } = useApp();
  const [year, setYear] = useState(new Date().getFullYear());
  const [sel, setSel] = useState<TvaDeclarationDto | null>(null);
  const [msg, setMsg] = useState<Msg>(null);
  const base = `/companies/${company?.id}/tva`;
  const list = useFetch(() => (company ? api<TvaPeriodDto[]>(`${base}/periods/?year=${year}`) : Promise.resolve([])), [company?.id, year]);
  const fail = (e: unknown) => setMsg({ kind: "error", text: (e as Error).message });

  async function calculate(p: TvaPeriodDto) {
    setMsg(null);
    try { setSel(await api<TvaDeclarationDto>(`${base}/calculate/`, { method: "POST", body: { period_start: p.start, period_end: p.end } })); list.reload(); }
    catch (e) { fail(e); }
  }
  async function open(p: TvaPeriodDto) {
    if (!p.declaration) return;
    try { setSel(await api<TvaDeclarationDto>(`${base}/declarations/${p.declaration.id}/`)); } catch (e) { fail(e); }
  }
  async function validate() {
    if (!sel || !window.confirm("Valider cette déclaration ? Une écriture de solde sera créée en brouillon et la déclaration ne pourra plus être recalculée.")) return;
    try { setSel(await api<TvaDeclarationDto>(`${base}/declarations/${sel.id}/validate/`, { method: "POST", body: {} })); setMsg({ kind: "ok", text: "Déclaration validée." }); list.reload(); }
    catch (e) { fail(e); }
  }
  async function file() {
    if (!sel) return;
    try { setSel(await api<TvaDeclarationDto>(`${base}/declarations/${sel.id}/file/`, { method: "POST", body: {} })); setMsg({ kind: "ok", text: "Déclaration marquée déposée." }); list.reload(); }
    catch (e) { fail(e); }
  }
  return (
    <div>
      <h2>Déclarations TVA</h2>
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
      <div className="toolbar">
        <label>Année<select value={year} onChange={(e) => { setYear(Number(e.target.value)); setSel(null); }}>
          {[year - 1, year, year + 1].map((y) => <option key={y} value={y}>{y}</option>)}</select></label>
      </div>
      <table className="grid" data-testid="tva-periods">
        <thead><tr><th>Période</th><th className="num">Collectée</th><th className="num">Déductible</th><th className="num">TVA due</th><th className="num">Crédit à reporter</th><th>Statut</th><th></th></tr></thead>
        <tbody>
          {(list.data ?? []).map((p) => (
            <tr key={p.start} className={sel?.id === p.declaration?.id ? "selected" : ""}>
              <td>{p.label}</td>
              <td className="num">{p.declaration ? fm(p.declaration.collectee) : ""}</td>
              <td className="num">{p.declaration ? fm((Number(p.declaration.deductible_charges) + Number(p.declaration.deductible_immos)).toFixed(2)) : ""}</td>
              <td className="num">{p.declaration ? fm(p.declaration.tva_due) : ""}</td>
              <td className="num">{p.declaration ? fm(p.declaration.credit_carried) : ""}</td>
              <td>{p.declaration ? STATUS[p.declaration.status] : ""}</td>
              <td className="actions">
                {can("write") && (!p.declaration || p.declaration.status === "DRAFT") && <button onClick={() => calculate(p)} data-testid="tva-calc">Calculer</button>}
                {p.declaration && <button className="link" onClick={() => open(p)}>Voir</button>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {sel && (
        <div className="card" data-testid="tva-detail">
          <div className="toolbar">
            <h3 style={{ margin: 0 }}>Déclaration {fd(sel.period_start)} - {fd(sel.period_end)} ({sel.regime === "DEBIT" ? "débits" : "encaissements"})</h3>
            <span className="spacer" />
            {can("validate") && sel.status === "DRAFT" && <button className="primary" data-testid="tva-validate" onClick={validate}>Valider</button>}
            {can("validate") && sel.status === "VALIDATED" && <button onClick={file}>Marquer déposée</button>}
            {sel.entry_id && <Link to={`/compta/ecritures?open=${sel.entry_id}`}>Écriture de solde</Link>}
          </div>
          <div className="tiles">
            <div className="tile"><span>TVA collectée</span><b>{fm(sel.collectee)}</b></div>
            <div className="tile"><span>TVA déductible charges</span><b>{fm(sel.deductible_charges)}</b></div>
            <div className="tile"><span>TVA déductible immobilisations</span><b>{fm(sel.deductible_immos)}</b></div>
            <div className="tile"><span>Crédit reporté</span><b>{fm(sel.credit_reported)}</b></div>
            <div className="tile"><span>TVA due</span><b className={apiToCents(sel.tva_due) > 0 ? "neg" : ""}>{fm(sel.tva_due)}</b></div>
            <div className="tile"><span>Crédit à reporter</span><b>{fm(sel.credit_carried)}</b></div>
          </div>
          <table className="grid" data-testid="tva-items">
            <thead><tr><th>Date</th><th>Pièce</th><th>Tiers</th><th>Nature</th><th>Taux</th><th className="num">Base</th><th className="num">TVA</th><th>Part</th></tr></thead>
            <tbody>
              {(sel.items ?? []).map((it) => (
                <tr key={it.id}>
                  <td>{fd(it.document_date)}</td><td>{it.document_ref}</td><td>{it.third_party_name}</td>
                  <td>{it.kind}</td><td>{it.rate}%</td><td className="num">{fm(it.base)}</td><td className="num">{fm(it.tva_amount)}</td>
                  <td>{Number(it.fraction) < 100 ? `${it.fraction}%` : ""}</td>
                </tr>
              ))}
              {!sel.items?.length && <tr><td colSpan={8} className="muted">Aucune pièce dans cette période.</td></tr>}
            </tbody>
          </table>
          <h4>Impression</h4>
          <ReportView path={`reports/tva-declaration/${sel.id}`} params={{}} absolute ready />
          <h4>Détail par ICE</h4>
          <ReportView path={`reports/tva-detail-ice/${sel.id}`} params={{}} absolute ready />
        </div>
      )}
    </div>
  );
}
