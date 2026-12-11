import { FormEvent, useState } from "react";
import { api } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field } from "../components/common";
import { hasUnconfirmedParams, PARAM_STATUS_LABEL } from "../lib/payroll";
import { useFetch } from "../lib/useFetch";

interface ParamSet {
  id: string; name: string; valid_from: string; valid_to: string | null; status: string; source_note: string;
  cnss_employee_rate: string; cnss_employer_rate: string; cnss_ceiling: string; af_employer_rate: string;
  amo_employee_rate: string; amo_employer_rate: string; tfp_employer_rate: string; smig_monthly: string;
  frais_pro_rate_low: string; frais_pro_threshold_annual: string; frais_pro_rate_high: string; frais_pro_cap_annual: string;
  family_deduction_monthly: string; family_deduction_max_persons: number;
  ir_method: string; ir_brackets: { up_to: string | null; rate: string; deduction: string }[];
  anciennete_scale: { min_years: number; rate: string }[];
}
interface MappingResp {
  rubrics: { value: string; label: string }[];
  items: { id: string; rubric: string; rubric_label: string; account: string; account_label: string; side: string; status: string; source_note: string }[];
}

export default function PaieParametres() {
  const { company, can } = useApp();
  const base = `/companies/${company?.id}/payroll`;
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const params = useFetch(() => (company && can("payroll") ? api<ParamSet[]>(`${base}/parameters/`) : Promise.resolve([])), [company?.id]);
  const maps = useFetch(() => (company && can("payroll") ? api<MappingResp>(`${base}/mappings/`) : Promise.resolve(null)), [company?.id]);
  const [mapForm, setMapForm] = useState({ rubric: "SALAIRE_BRUT", account: "", side: "DEBIT", status: "CHECK" });

  if (!can("payroll")) return <Banner kind="error">Accès refusé : le droit « payroll » (paie) est requis.</Banner>;
  const fail = (e: unknown) => setMsg({ kind: "error", text: (e as Error).message });
  const unconfirmed = hasUnconfirmedParams(params.data ?? []) || hasUnconfirmedParams(maps.data?.items ?? []);

  async function seedParams() {
    setMsg(null);
    try { await api(`${base}/parameters/seed/`, { method: "POST", body: {} }); setMsg({ kind: "ok", text: "Barème 2026 initialisé au statut CHECK (à confirmer)." }); params.reload(); }
    catch (err) { fail(err); }
  }
  async function confirmParam(p: ParamSet) {
    setMsg(null);
    try { await api(`${base}/parameters/${p.id}/`, { method: "PUT", body: { status: "CONFIRMED" } }); setMsg({ kind: "ok", text: `Paramètres « ${p.name} » marqués confirmés.` }); params.reload(); }
    catch (err) { fail(err); }
  }
  async function seedMaps() {
    setMsg(null);
    try { await api(`${base}/mappings/seed/`, { method: "POST", body: {} }); setMsg({ kind: "ok", text: "Mapping comptable paie initialisé au statut CHECK." }); maps.reload(); }
    catch (err) { fail(err); }
  }
  async function saveMap(e: FormEvent) {
    e.preventDefault(); setMsg(null);
    try { await api(`${base}/mappings/`, { method: "POST", body: mapForm }); setMsg({ kind: "ok", text: "Mapping enregistré." }); maps.reload(); }
    catch (err) { fail(err); }
  }

  return (
    <div>
      <h2>Paie — Paramètres légaux datés & mapping comptable</h2>
      {unconfirmed && (
        <div className="error" role="alert" data-testid="check-warning">
          <b>Paramètres au statut CHECK (non confirmés) :</b> les taux sociaux, barèmes IR, frais professionnels,
          déductions familiales et comptes comptables doivent être validés par l'expert-comptable face aux textes officiels (Loi de Finances / CNSS) avant toute utilisation en production.
        </div>
      )}
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}

      <div className="toolbar">
        <h3 style={{ margin: 0 }}>1. Jeux de paramètres légaux (datés)</h3>
        <button onClick={seedParams} data-testid="seed-params">Initialiser barème 2026 (CHECK)</button>
      </div>
      {(params.data ?? []).map((p) => (
        <div className="card" key={p.id} style={{ marginBottom: 12 }} data-testid="param-card">
          <div className="card-title">
            <h3>{p.name} <span className={`badge ${p.status === "CHECK" ? "PLACEHOLDER" : ""}`}>{PARAM_STATUS_LABEL[p.status] ?? p.status}</span></h3>
            <span>Valide du {p.valid_from} au {p.valid_to ?? "sans fin"} {p.status === "CHECK" && <button onClick={() => confirmParam(p)}>Marquer confirmé</button>}</span>
          </div>
          {p.source_note && <p className="muted small">{p.source_note}</p>}
          <p className="small">
            CNSS : {p.cnss_employee_rate}% sal. / {p.cnss_employer_rate}% pat. (plafond {p.cnss_ceiling} MAD) · AF : {p.af_employer_rate}% ·
            AMO : {p.amo_employee_rate}% sal. / {p.amo_employer_rate}% pat. · TFP : {p.tfp_employer_rate}% · SMIG : {p.smig_monthly} MAD
          </p>
          <p className="small">
            Frais professionnels : {p.frais_pro_rate_low}% jusqu'à {p.frais_pro_threshold_annual} MAD/an, puis {p.frais_pro_rate_high}% (plafond {p.frais_pro_cap_annual} MAD/an) ·
            Déduction famille : {p.family_deduction_monthly} MAD/mois/pers. (max {p.family_deduction_max_persons}) · Méthode IR : {p.ir_method}
          </p>
          <table className="grid">
            <thead><tr><th>Tranche IR (jusqu'à)</th><th className="num">Taux %</th><th className="num">Somme à déduire</th></tr></thead>
            <tbody>
              {p.ir_brackets.map((b, i) => (
                <tr key={i}><td>{b.up_to ?? "Au-delà"}</td><td className="num">{b.rate}%</td><td className="num">{b.deduction}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      {!params.data?.length && <p className="muted">Aucun jeu de paramètres. Cliquez sur « Initialiser barème 2026 (CHECK) ».</p>}

      <div className="toolbar" style={{ marginTop: 16 }}>
        <h3 style={{ margin: 0 }}>2. Mapping comptable (rubrique → compte CGNC)</h3>
        <button onClick={seedMaps} data-testid="seed-maps">Initialiser mapping CHECK</button>
      </div>
      <table className="grid" data-testid="map-table">
        <thead><tr><th>Rubrique</th><th>Compte</th><th>Intitulé</th><th>Sens</th><th>Statut</th></tr></thead>
        <tbody>
          {(maps.data?.items ?? []).map((m) => (
            <tr key={m.id}>
              <td>{m.rubric_label}</td><td><b>{m.account}</b></td><td>{m.account_label}</td><td>{m.side}</td>
              <td><span className={`badge ${m.status === "CHECK" ? "PLACEHOLDER" : ""}`}>{m.status}</span></td>
            </tr>
          ))}
          {!maps.data?.items.length && <tr><td colSpan={5} className="muted">Aucun mapping configuré.</td></tr>}
        </tbody>
      </table>
      <form className="card toolbar" style={{ marginTop: 10 }} onSubmit={saveMap}>
        <Field label="Rubrique"><select value={mapForm.rubric} onChange={(e) => setMapForm({ ...mapForm, rubric: e.target.value })}>
          {maps.data?.rubrics.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
        </select></Field>
        <Field label="Compte"><input value={mapForm.account} size={10} placeholder="6171" onChange={(e) => setMapForm({ ...mapForm, account: e.target.value })} required /></Field>
        <Field label="Sens"><select value={mapForm.side} onChange={(e) => setMapForm({ ...mapForm, side: e.target.value })}><option value="DEBIT">Débit</option><option value="CREDIT">Crédit</option></select></Field>
        <Field label="Statut"><select value={mapForm.status} onChange={(e) => setMapForm({ ...mapForm, status: e.target.value })}><option value="CHECK">CHECK</option><option value="CONFIRMED">CONFIRMED</option></select></Field>
        <button className="primary">Enregistrer</button>
      </form>
    </div>
  );
}
