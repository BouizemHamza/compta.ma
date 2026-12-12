import { FormEvent, useEffect, useState } from "react";
import { api } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field } from "../components/common";
import type { CompanyDto } from "../types";

export default function Societe() {
  const { company, can } = useApp();
  const manage = can("manage_master_data");
  const [f, setF] = useState<CompanyDto | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const url = `/companies/${company?.id}/settings/company/`;
  useEffect(() => { if (company) api<CompanyDto>(url).then(setF).catch((e: Error) => setMsg({ kind: "error", text: e.message })); }, [company, url]);
  if (!f) return <p className="muted">Chargement…</p>;
  const set = (k: keyof CompanyDto) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  async function save(e: FormEvent) {
    e.preventDefault();
    setMsg(null);
    try { setF(await api<CompanyDto>(url, { method: "PUT", body: f })); setMsg({ kind: "ok", text: "Société enregistrée." }); } catch (err) { setMsg({ kind: "error", text: (err as Error).message }); }
  }
  return (
    <div>
      <h2>Société</h2>
      {!manage && <p className="muted">Lecture seule : seul un expert-comptable peut modifier ces informations.</p>}
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
      <form className="card form-grid" onSubmit={save}>
        <fieldset disabled={!manage} className="form-grid contents">
          <Field label="Raison sociale"><input aria-label="Raison sociale" value={f.name} onChange={set("name")} required /></Field>
          <Field label="Forme juridique"><select value={f.legal_form} onChange={set("legal_form")}>{["SARL", "SARL-AU", "SA", "SAS", "PP", "AUTRE"].map((x) => <option key={x} value={x}>{x}</option>)}</select></Field>
          <Field label="ICE" hint="15 chiffres"><input aria-label="ICE" value={f.ice} onChange={set("ice")} required /></Field>
          <Field label="Identifiant fiscal"><input value={f.identifiant_fiscal} onChange={set("identifiant_fiscal")} required /></Field>
          <Field label="Registre de commerce"><input value={f.registre_commerce} onChange={set("registre_commerce")} required /></Field>
          <Field label="N° CNSS"><input value={f.numero_cnss} onChange={set("numero_cnss")} /></Field>
          <Field label="Patente"><input value={f.patente} onChange={set("patente")} /></Field>
          <Field label="Adresse"><input value={f.address} onChange={set("address")} required /></Field>
          <Field label="Ville"><input aria-label="Ville" value={f.city} onChange={set("city")} required /></Field>
          <Field label="Régime de TVA"><select value={f.tva_regime} onChange={set("tva_regime")}><option value="ENCAISSEMENT">Encaissements</option><option value="DEBIT">Débits</option></select></Field>
          <Field label="Périodicité TVA"><select value={f.tva_periodicity} onChange={set("tva_periodicity")}><option value="MENSUEL">Mensuelle</option><option value="TRIMESTRIEL">Trimestrielle</option></select></Field>
          <Field label="Modèle comptable" hint="Normal ou simplifié (CGNC)"><select aria-label="Modèle comptable" value={f.accounting_model} onChange={set("accounting_model")}><option value="NORMAL">Modèle normal</option><option value="SIMPLIFIE">Modèle simplifié</option></select></Field>
          <Field label="Devise de référence"><input value={f.base_currency} onChange={set("base_currency")} maxLength={3} /></Field>
          <div className="form-checks">
            <label className="check">
              <input type="checkbox" checked={f.tva_only} onChange={(e) => setF({ ...f, tva_only: e.target.checked })} />
              <span>Client TVA seule (sans comptabilité complète)</span>
            </label>
          </div>
        </fieldset>
        {manage && <div className="toolbar"><button className="primary">Enregistrer</button></div>}
      </form>
    </div>
  );
}
