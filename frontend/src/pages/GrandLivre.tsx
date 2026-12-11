import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import ReportView from "../components/ReportView";
import { api } from "../api";
import { useApp } from "../AppContext";
import { useFetch } from "../lib/useFetch";
import type { ThirdParty } from "../types";

export default function GrandLivre() {
  const { company, fiscalYear } = useApp();
  const [sp] = useSearchParams();
  const [mode, setMode] = useState<"general" | "auxiliary">("general");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [accFrom, setAccFrom] = useState(sp.get("account") ?? "");
  const [accTo, setAccTo] = useState(sp.get("account") ?? "");
  const [kind, setKind] = useState("");
  const [tp, setTp] = useState("");
  const [drafts, setDrafts] = useState(false);
  const [closing, setClosing] = useState(false);
  const tiers = useFetch(() => (company ? api<ThirdParty[]>(`/companies/${company.id}/third-parties/`) : Promise.resolve([])), [company?.id]);
  const common = { date_from: from, date_to: to, include_drafts: drafts ? 1 : "", include_closing: closing ? 1 : "" };
  const params = mode === "general"
    ? { ...common, account_from: accFrom, account_to: accTo }
    : { ...common, kind, third_party: tp };
  return (
    <div>
      <h2>Grand livre</h2>
      <div className="toolbar">
        <label>Type
          <select value={mode} onChange={(e) => setMode(e.target.value as "general" | "auxiliary")} data-testid="gl-mode">
            <option value="general">Général (par compte)</option>
            <option value="auxiliary">Auxiliaire (par tiers)</option>
          </select>
        </label>
        <label>Du<input type="date" value={from} min={fiscalYear?.start_date} max={fiscalYear?.end_date} onChange={(e) => setFrom(e.target.value)} /></label>
        <label>Au<input type="date" value={to} min={fiscalYear?.start_date} max={fiscalYear?.end_date} onChange={(e) => setTo(e.target.value)} /></label>
        {mode === "general" ? (
          <>
            <label>Compte de<input value={accFrom} onChange={(e) => setAccFrom(e.target.value.trim())} size={8} data-testid="gl-from" /></label>
            <label>à<input value={accTo} onChange={(e) => setAccTo(e.target.value.trim())} size={8} /></label>
          </>
        ) : (
          <>
            <label>Nature
              <select value={kind} onChange={(e) => { setKind(e.target.value); setTp(""); }}>
                <option value="">Tous</option><option value="CLIENT">Clients</option><option value="FOURNISSEUR">Fournisseurs</option>
              </select>
            </label>
            <label>Tiers
              <select value={tp} onChange={(e) => setTp(e.target.value)}>
                <option value="">Tous</option>
                {(tiers.data ?? []).filter((t) => !kind || t.kind === kind).map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </select>
            </label>
          </>
        )}
        <label className="inline"><input type="checkbox" checked={drafts} onChange={(e) => setDrafts(e.target.checked)} /> Avec brouillons</label>
        <label className="inline"><input type="checkbox" checked={closing} onChange={(e) => setClosing(e.target.checked)} /> Après clôture</label>
      </div>
      <ReportView path={mode === "general" ? "general-ledger" : "auxiliary-ledger"} params={params} />
    </div>
  );
}
