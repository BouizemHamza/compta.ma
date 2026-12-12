import { FormEvent, useState } from "react";
import { api } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field } from "../components/common";
import { useFetch } from "../lib/useFetch";
import type { TvaProrataRateDto, TvaSettingsDto } from "../types";

export default function TvaParametres() {
  const { company, can } = useApp();
  const manage = can("manage_master_data");
  const base = `/companies/${company?.id}/tva`;
  const st = useFetch(() => (company ? api<TvaSettingsDto>(`${base}/settings/`) : Promise.resolve(null)), [company?.id]);
  const rates = useFetch(() => (company ? api<TvaProrataRateDto[]>(`${base}/prorata/`) : Promise.resolve([])), [company?.id]);
  const [f, setF] = useState<Partial<TvaSettingsDto>>({});
  const [rate, setRate] = useState({ year: String(new Date().getFullYear()), percentage: "" });
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const cur = st.data ? { ...st.data, ...f } : undefined;

  async function save(e: FormEvent) {
    e.preventDefault();
    try { await api(`${base}/settings/`, { method: "PUT", body: cur }); setF({}); st.reload(); setMsg({ kind: "ok", text: "Paramètres enregistrés." }); }
    catch (err) { setMsg({ kind: "error", text: (err as Error).message }); }
  }
  async function addRate(e: FormEvent) {
    e.preventDefault();
    try { await api(`${base}/prorata/`, { method: "POST", body: rate }); rates.reload(); setMsg({ kind: "ok", text: "Taux de prorata enregistré." }); }
    catch (err) { setMsg({ kind: "error", text: (err as Error).message }); }
  }
  return (
    <div>
      <h2>Paramètres TVA</h2>
      <p className="muted small">Ces comptes et ce prorata sont des données propres à la société : aucun n'est imposé par l'application (voir docs/OPEN_QUESTIONS.md).</p>
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
      {cur && (
        <form className="card form-grid" onSubmit={save}>
          <fieldset disabled={!manage} className="form-grid contents">
            <Field label="Compte TVA due"><input value={cur.account_due} onChange={(e) => setF({ ...f, account_due: e.target.value })} data-testid="tp-due" /></Field>
            <Field label="Compte crédit de TVA"><input value={cur.account_credit} onChange={(e) => setF({ ...f, account_credit: e.target.value })} data-testid="tp-credit" /></Field>
            <div className="form-checks">
              <label className="check">
                <input type="checkbox" checked={cur.prorata_enabled} onChange={(e) => setF({ ...f, prorata_enabled: e.target.checked })} />
                <span>Appliquer le prorata de déduction annuel</span>
              </label>
            </div>
          </fieldset>
          {manage && <div className="toolbar"><button className="primary" data-testid="tp-save">Enregistrer</button></div>}
        </form>
      )}
      <h3>Prorata de déduction par année</h3>
      <table className="grid"><thead><tr><th>Année</th><th className="num">Pourcentage</th></tr></thead>
        <tbody>{(rates.data ?? []).map((r) => <tr key={r.year}><td>{r.year}</td><td className="num">{r.percentage}%</td></tr>)}
          {!rates.data?.length && <tr><td colSpan={2} className="muted">Aucun taux saisi.</td></tr>}</tbody></table>
      {manage && (
        <form className="toolbar" onSubmit={addRate}>
          <Field label="Année"><input value={rate.year} onChange={(e) => setRate({ ...rate, year: e.target.value })} size={6} /></Field>
          <Field label="Pourcentage"><input value={rate.percentage} onChange={(e) => setRate({ ...rate, percentage: e.target.value })} size={6} /></Field>
          <button className="primary">Ajouter</button>
        </form>
      )}
    </div>
  );
}
