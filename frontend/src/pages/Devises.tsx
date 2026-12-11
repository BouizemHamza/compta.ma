import { FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { api, qs } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field, ImportWizard } from "../components/common";
import ReportView from "../components/ReportView";
import { apiToCents, formatCents } from "../lib/money";
import { useFetch } from "../lib/useFetch";
import type { CurrencyDto, ExchangeRateDto, RevalPreviewDto } from "../types";

const fm = (v: string) => formatCents(apiToCents(v));

export default function Devises() {
  const { company, fiscalYear, can } = useApp();
  const manage = can("manage_master_data");
  const write = can("write");
  const base = `/companies/${company?.id}`;
  const [tab, setTab] = useState<"rates" | "reval" | "balances">("rates");
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [importing, setImporting] = useState(false);

  const currencies = useFetch(() => (company ? api<CurrencyDto[]>(`${base}/currencies/`) : Promise.resolve([])), [company?.id]);
  const rates = useFetch(() => (company ? api<ExchangeRateDto[]>(`${base}/exchange-rates/`) : Promise.resolve([])), [company?.id]);
  const reval = useFetch(
    () => (company && fiscalYear && tab === "reval" ? api<RevalPreviewDto>(`${base}/currency/revaluation/` + qs({ fiscal_year: fiscalYear.id })) : Promise.resolve(null)),
    [company?.id, fiscalYear?.id, tab]);

  const [ccyForm, setCcyForm] = useState({ code: "", label: "" });
  const [rateForm, setRateForm] = useState({ currency: "", rate_date: new Date().toISOString().slice(0, 10), rate: "", source: "Manuel" });
  const [balCcy, setBalCcy] = useState("");
  const fail = (e: unknown) => setMsg({ kind: "error", text: (e as Error).message });

  async function addCurrency(e: FormEvent) {
    e.preventDefault(); setMsg(null);
    try { await api(`${base}/currencies/`, { method: "POST", body: ccyForm }); setCcyForm({ code: "", label: "" }); setMsg({ kind: "ok", text: "Devise ajoutée." }); currencies.reload(); }
    catch (err) { fail(err); }
  }
  async function addRate(e: FormEvent) {
    e.preventDefault(); setMsg(null);
    try { await api(`${base}/exchange-rates/`, { method: "POST", body: rateForm }); setRateForm({ ...rateForm, rate: "" }); setMsg({ kind: "ok", text: "Taux enregistré." }); rates.reload(); }
    catch (err) { fail(err); }
  }
  async function delRate(id: string) {
    try { await api(`${base}/exchange-rates/${id}/`, { method: "DELETE" }); rates.reload(); } catch (err) { fail(err); }
  }
  async function postReval() {
    if (!fiscalYear) return;
    setMsg(null);
    try {
      const r = await api<{ entry_id: string }>(`${base}/currency/revaluation/` + qs({ fiscal_year: fiscalYear.id }), { method: "POST", body: {} });
      setMsg({ kind: "ok", text: `Écriture de réévaluation créée en brouillon (${r.entry_id.slice(0, 8)}).` });
      reval.reload();
    } catch (err) { fail(err); }
  }

  return (
    <div>
      <h2>Devises & réévaluation</h2>
      <p className="muted small">Le MAD reste la vérité comptable : chaque ligne en devise stocke son équivalent MAD arrondi au centime (taux jusqu'à 6 décimales).</p>
      <div className="tabs">
        <button className={tab === "rates" ? "active" : ""} onClick={() => setTab("rates")} data-testid="tab-fx-rates">Devises & taux</button>
        <button className={tab === "reval" ? "active" : ""} onClick={() => setTab("reval")} data-testid="tab-fx-reval">Réévaluation de clôture</button>
        <button className={tab === "balances" ? "active" : ""} onClick={() => setTab("balances")} data-testid="tab-fx-bal">Soldes par tiers</button>
      </div>
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}

      {tab === "rates" && (
        <div>
          <div className="two-cols">
            <div>
              <h3>Devises actives</h3>
              <table className="grid" data-testid="fx-currencies">
                <thead><tr><th>Code</th><th>Intitulé</th><th>Statut</th></tr></thead>
                <tbody>
                  <tr><td><b>MAD</b></td><td>Dirham marocain (devise de référence)</td><td>Base</td></tr>
                  {(currencies.data ?? []).map((c) => <tr key={c.id}><td><b>{c.code}</b></td><td>{c.label}</td><td>{c.is_active ? "Active" : "Inactive"}</td></tr>)}
                </tbody>
              </table>
              {manage && (
                <form className="card toolbar" onSubmit={addCurrency}>
                  <Field label="Code ISO"><input value={ccyForm.code} size={5} onChange={(e) => setCcyForm({ ...ccyForm, code: e.target.value.toUpperCase() })} required data-testid="ccy-code" /></Field>
                  <Field label="Intitulé"><input value={ccyForm.label} onChange={(e) => setCcyForm({ ...ccyForm, label: e.target.value })} required data-testid="ccy-label" /></Field>
                  <button className="primary" data-testid="ccy-add">Ajouter</button>
                </form>
              )}
            </div>
            <div>
              <div className="card-title">
                <h3>Taux de change datés (1 devise = X MAD)</h3>
                {manage && <button onClick={() => setImporting(true)}>Importer CSV/Excel…</button>}
              </div>
              {importing && (
                <ImportWizard title="Importer des taux de change" basePath={`${base}/exchange-rates/import`} onClose={() => setImporting(false)} onDone={() => rates.reload()}
                  hint="Colonnes attendues : currency (ou devise), date (AAAA-MM-JJ ou JJ/MM/AAAA), rate (ou taux, jusqu'à 6 décimales), source (optionnel)."
                  describe={(r) => `${r.code ?? ""} — ${r.message}`} />
              )}
              {manage && (
                <form className="card toolbar" onSubmit={addRate}>
                  <Field label="Devise"><select value={rateForm.currency} onChange={(e) => setRateForm({ ...rateForm, currency: e.target.value })} required data-testid="rate-ccy">
                    <option value="">—</option>{currencies.data?.map((c) => <option key={c.id} value={c.code}>{c.code}</option>)}
                  </select></Field>
                  <Field label="Date"><input type="date" value={rateForm.rate_date} onChange={(e) => setRateForm({ ...rateForm, rate_date: e.target.value })} required data-testid="rate-date" /></Field>
                  <Field label="Taux"><input value={rateForm.rate} size={10} placeholder="10.850000" onChange={(e) => setRateForm({ ...rateForm, rate: e.target.value })} required data-testid="rate-val" /></Field>
                  <Field label="Source"><input value={rateForm.source} size={12} onChange={(e) => setRateForm({ ...rateForm, source: e.target.value })} /></Field>
                  <button className="primary" data-testid="rate-add">Enregistrer</button>
                </form>
              )}
              <table className="grid" data-testid="fx-rates">
                <thead><tr><th>Devise</th><th>Date</th><th className="num">Taux (MAD)</th><th>Source</th><th></th></tr></thead>
                <tbody>
                  {(rates.data ?? []).map((r) => (
                    <tr key={r.id}><td><b>{r.currency}</b></td><td>{r.rate_date}</td><td className="num">{r.rate}</td><td className="muted small">{r.source}</td>
                      <td>{manage && <button onClick={() => delRate(r.id)}>✕</button>}</td></tr>
                  ))}
                  {!rates.data?.length && <tr><td colSpan={5} className="muted">Aucun taux enregistré.</td></tr>}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {tab === "reval" && (
        <div>
          <p className="muted small">Calcul des écarts de conversion latents sur les créances et dettes en devises non lettrées à la date de clôture de l'exercice. Les comptes d'écart de conversion actif/passif sont configurés dans Paramètres comptables (Q26).</p>
          {reval.error && <div className="error">{reval.error}</div>}
          {reval.loading && !reval.data && <p className="muted">Chargement…</p>}
          {reval.data && (
            <>
              <div className="tiles">
                <div className="tile"><span>Date de clôture</span><b>{reval.data.as_of.split("-").reverse().join("/")}</b></div>
                <div className="tile"><span>Écarts de conversion Actif (pertes)</span><b className="neg" data-testid="reval-loss">{fm(reval.data.total_loss)}</b></div>
                <div className="tile"><span>Écarts de conversion Passif (gains)</span><b className="ok" data-testid="reval-gain">{fm(reval.data.total_gain)}</b></div>
              </div>
              <div className="toolbar">
                {reval.data.existing_entry_id ? (
                  <Link className="btn" to={`/compta/ecritures?open=${reval.data.existing_entry_id}`} data-testid="reval-entry-link">Voir l'écriture de réévaluation</Link>
                ) : (
                  write && (apiToCents(reval.data.total_loss) > 0 || apiToCents(reval.data.total_gain) > 0) && (
                    <button className="primary" onClick={postReval} data-testid="reval-post">Générer l'écriture de réévaluation (brouillon)</button>
                  )
                )}
              </div>
              <table className="grid" data-testid="reval-table">
                <thead><tr><th>Date</th><th>Pièce</th><th>Compte</th><th>Tiers</th><th>Sens</th><th>Devise</th><th className="num">Montant dev.</th><th className="num">MAD hist.</th><th className="num">Taux clôt.</th><th className="num">MAD rééval.</th><th className="num">Perte lat.</th><th className="num">Gain lat.</th></tr></thead>
                <tbody>
                  {reval.data.items.map((it) => (
                    <tr key={it.line_id}>
                      <td>{it.entry_date}</td><td>{it.document_ref}</td><td>{it.account}</td><td>{it.third_party}</td><td>{it.side}</td>
                      <td>{it.currency}</td><td className="num">{fm(it.foreign_amount)}</td><td className="num">{fm(it.historical_mad)}</td>
                      <td className="num">{it.closing_rate}</td><td className="num">{fm(it.revalued_mad)}</td>
                      <td className="num">{apiToCents(it.latent_loss) ? fm(it.latent_loss) : ""}</td>
                      <td className="num">{apiToCents(it.latent_gain) ? fm(it.latent_gain) : ""}</td>
                    </tr>
                  ))}
                  {!reval.data.items.length && <tr><td colSpan={12} className="muted">Aucune créance ou dette ouverte en devise.</td></tr>}
                </tbody>
              </table>
            </>
          )}
        </div>
      )}

      {tab === "balances" && (
        <ReportView path="fx-balances" params={{ currency: balCcy }}>
          <label>Devise<select value={balCcy} onChange={(e) => setBalCcy(e.target.value)}>
            <option value="">Toutes</option>
            {currencies.data?.map((c) => <option key={c.id} value={c.code}>{c.code}</option>)}
          </select></label>
        </ReportView>
      )}
    </div>
  );
}
