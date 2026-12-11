import { useState } from "react";
import ReportView from "../components/ReportView";
import { api } from "../api";
import { useApp } from "../AppContext";
import { useFetch } from "../lib/useFetch";
import type { Journal } from "../types";

export default function JournauxEtats() {
  const { company, fiscalYear } = useApp();
  const [mode, setMode] = useState<"journal" | "central">("journal");
  const [journal, setJournal] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [drafts, setDrafts] = useState(false);
  const journals = useFetch(() => (company ? api<Journal[]>(`/companies/${company.id}/journals/`) : Promise.resolve([])), [company?.id]);
  const jid = journal || journals.data?.[0]?.id || "";
  const params = { date_from: from, date_to: to, include_drafts: drafts ? 1 : "", ...(mode === "journal" ? { journal: jid } : {}) };
  return (
    <div>
      <h2>Journaux</h2>
      <div className="toolbar">
        <label>État
          <select value={mode} onChange={(e) => setMode(e.target.value as "journal" | "central")} data-testid="jr-mode">
            <option value="journal">Journal détaillé</option>
            <option value="central">Centralisateur mensuel</option>
          </select>
        </label>
        {mode === "journal" && (
          <label>Journal
            <select value={jid} onChange={(e) => setJournal(e.target.value)} data-testid="jr-journal">
              {(journals.data ?? []).map((j) => <option key={j.id} value={j.id}>{j.code} - {j.name}</option>)}
            </select>
          </label>
        )}
        <label>Du<input type="date" value={from} min={fiscalYear?.start_date} max={fiscalYear?.end_date} onChange={(e) => setFrom(e.target.value)} /></label>
        <label>Au<input type="date" value={to} min={fiscalYear?.start_date} max={fiscalYear?.end_date} onChange={(e) => setTo(e.target.value)} /></label>
        <label className="inline"><input type="checkbox" checked={drafts} onChange={(e) => setDrafts(e.target.checked)} /> Avec brouillons</label>
      </div>
      <ReportView path={mode === "journal" ? "journal" : "journal-centralisateur"} params={params} ready={mode === "central" || !!jid} />
    </div>
  );
}
