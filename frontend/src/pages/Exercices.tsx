import { FormEvent, useEffect, useState } from "react";
import { api } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field } from "../components/common";
import { apiToCents, formatCents } from "../lib/money";
import type { FiscalYear, FiscalYearDetail } from "../types";

const STATUS: Record<string, string> = { OPEN: "Ouvert", PROVISIONALLY_CLOSED: "Clôture provisoire", LOCKED: "Verrouillé" };
const fd = (iso: string) => iso.split("-").reverse().join("/");
const draftLabel = (s: string | null) => (s === null ? "à générer" : s === "DRAFT" ? "brouillon généré" : "validée");

function YearCard({ id, base, canClose, onChange }: { id: string; base: string; canClose: boolean; onChange: () => void }) {
  const [d, setD] = useState<FiscalYearDetail | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const load = () => api<FiscalYearDetail>(`${base}/${id}/`).then(setD).catch((e: Error) => setMsg({ kind: "error", text: e.message }));
  useEffect(() => { load(); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  async function act(action: string, ok: string, confirm?: string) {
    if (confirm && !window.confirm(confirm)) return;
    setBusy(true); setMsg(null);
    try { setD(await api<FiscalYearDetail>(`${base}/${id}/${action}/`, { method: "POST" })); setMsg({ kind: "ok", text: ok }); onChange(); } catch (err) { setMsg({ kind: "error", text: (err as Error).message }); } finally { setBusy(false); }
  }
  if (!d) return <div className="card muted">Chargement…</div>;
  const result = apiToCents(d.result);
  return (
    <div className="card" data-testid="year-card">
      <div className="toolbar"><h3 style={{ margin: 0 }}>Exercice {fd(d.start_date)} → {fd(d.end_date)}</h3><span className={"badge " + d.status}>{STATUS[d.status]}</span></div>
      <p className="muted small">{d.entries} écriture(s) · {d.drafts} brouillon(s) · résultat {result >= 0 ? "bénéficiaire" : "déficitaire"} : <b className={result < 0 ? "neg" : ""}>{formatCents(result)} MAD</b></p>
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
      {canClose && d.status === "OPEN" && (
        <div>
          <button disabled={busy || d.drafts > 0} onClick={() => act("provisional-close", "Exercice clôturé provisoirement.")}>1. Clôturer provisoirement</button>
          {d.drafts > 0 && <span className="neg small"> Validez ou supprimez les {d.drafts} brouillon(s) d'abord.</span>}
        </div>
      )}
      {canClose && d.status === "PROVISIONALLY_CLOSED" && (
        <ol className="steps">
          <li>Exercice suivant : {d.next_year_id ? "créé" : <button disabled={busy} onClick={() => act("create-next", "Exercice suivant créé (12 mois).")}>Créer l'exercice suivant</button>}</li>
          <li>Écriture de clôture (classes 6 et 7) : {draftLabel(d.closing_entry)} <button disabled={busy || d.closing_entry === "VALIDATED"} onClick={() => act("closing-entry", "Écriture de clôture générée (brouillon).")}>Générer</button></li>
          <li>À-nouveaux de l'exercice suivant : {draftLabel(d.opening_entry)} <button disabled={busy || !d.next_year_id || d.opening_entry === "VALIDATED"} onClick={() => act("opening-entry", "À-nouveaux générés (brouillon).")}>Générer</button></li>
          <li><button className="primary" disabled={busy || !d.next_year_id} onClick={() => act("lock", "Exercice verrouillé.", "Verrouillage DÉFINITIF : l'écriture de clôture et les à-nouveaux seront validés et l'exercice ne pourra plus être modifié. Continuer ?")}>Verrouiller définitivement</button>
            {" "}<button disabled={busy} onClick={() => act("reopen", "Exercice rouvert.")}>Rouvrir</button></li>
        </ol>
      )}
      {d.status === "LOCKED" && <p className="muted small">Exercice définitif : plus aucune modification possible.</p>}
    </div>
  );
}

export default function Exercices() {
  const { company, can, fiscalYears, refreshYears } = useApp();
  const canClose = can("close_period");
  const last = fiscalYears[0];
  const nextStart = last ? new Date(new Date(last.end_date).getTime() + 86400000).toISOString().slice(0, 10) : `${new Date().getFullYear()}-01-01`;
  const [start, setStart] = useState(nextStart);
  const [end, setEnd] = useState(`${nextStart.slice(0, 4)}-12-31`);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const base = `/companies/${company?.id}/fiscal-years`;
  async function create(e: FormEvent) {
    e.preventDefault();
    setMsg(null);
    try { await api<FiscalYearDetail>(`${base}/create/`, { method: "POST", body: { start_date: start, end_date: end } }); setMsg({ kind: "ok", text: "Exercice créé." }); await refreshYears(); } catch (err) { setMsg({ kind: "error", text: (err as Error).message }); }
  }
  return (
    <div>
      <h2>Exercices</h2>
      <p className="muted small">Clôture : 1) clôture provisoire, 2) exercice suivant, 3) écriture de clôture et à-nouveaux (brouillons, régénérables), 4) verrouillage définitif.</p>
      {canClose && (
        <form className="card form-grid" onSubmit={create}>
          <Field label="Début"><input aria-label="Début de l'exercice" type="date" value={start} onChange={(e) => setStart(e.target.value)} required /></Field>
          <Field label="Fin"><input aria-label="Fin de l'exercice" type="date" value={end} onChange={(e) => setEnd(e.target.value)} required /></Field>
          <div className="toolbar"><button className="primary">Créer l'exercice</button></div>
        </form>
      )}
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
      {(fiscalYears as FiscalYear[]).map((y) => <YearCard key={y.id} id={y.id} base={base} canClose={canClose} onChange={() => refreshYears()} />)}
      {!fiscalYears.length && <p className="muted">Aucun exercice. Créez le premier ci-dessus.</p>}
    </div>
  );
}
