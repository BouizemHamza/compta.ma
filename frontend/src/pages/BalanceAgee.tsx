import { useState } from "react";
import ReportView from "../components/ReportView";

const today = () => new Date().toISOString().slice(0, 10);

export default function BalanceAgee() {
  const [kind, setKind] = useState("CLIENT");
  const [asOf, setAsOf] = useState(today());
  const [edges, setEdges] = useState("30,60,90");
  const [drafts, setDrafts] = useState(false);
  const ok = /^\d+(,\d+)*$/.test(edges) && !!asOf;
  return (
    <div>
      <h2>Balance âgée</h2>
      <p className="muted small">Postes non lettrés, âgés depuis leur échéance (date de l'écriture si pas d'échéance).</p>
      <div className="toolbar">
        <label>Nature
          <select value={kind} onChange={(e) => setKind(e.target.value)} data-testid="ag-kind">
            <option value="CLIENT">Clients</option><option value="FOURNISSEUR">Fournisseurs</option>
          </select>
        </label>
        <label>Arrêtée au<input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} data-testid="ag-asof" /></label>
        <label>Tranches (jours)<input value={edges} onChange={(e) => setEdges(e.target.value.replace(/\s/g, ""))} size={12} data-testid="ag-edges" /></label>
        <label className="inline"><input type="checkbox" checked={drafts} onChange={(e) => setDrafts(e.target.checked)} /> Avec brouillons</label>
      </div>
      {!ok && <div className="error">Tranches : nombres séparés par des virgules (ex. 30,60,90).</div>}
      <ReportView path="aged-balance" ready={ok} params={{ kind, as_of: asOf, edges, include_drafts: drafts ? 1 : "" }} />
    </div>
  );
}
