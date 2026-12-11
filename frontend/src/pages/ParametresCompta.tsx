import { FormEvent, useEffect, useState } from "react";
import { api } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field } from "../components/common";
import type { LedgerSettingsDto } from "../types";

export default function ParametresCompta() {
  const { company, can } = useApp();
  const manage = can("manage_master_data");
  const [f, setF] = useState<LedgerSettingsDto | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const url = `/companies/${company?.id}/settings/ledger/`;
  useEffect(() => { if (company) api<LedgerSettingsDto>(url).then(setF).catch((e: Error) => setMsg({ kind: "error", text: e.message })); }, [company, url]);
  if (!f) return <p className="muted">Chargement…</p>;
  const set = (k: keyof LedgerSettingsDto) => (e: { target: { value: string } }) => setF({ ...f, [k]: k === "tiers_suffix_width" ? Number(e.target.value) : e.target.value });
  async function save(e: FormEvent) {
    e.preventDefault();
    setMsg(null);
    try { setF(await api<LedgerSettingsDto>(url, { method: "PUT", body: f })); setMsg({ kind: "ok", text: "Paramètres enregistrés." }); } catch (err) { setMsg({ kind: "error", text: (err as Error).message }); }
  }
  const example = `${f.client_account_prefix}${"1".padStart(f.tiers_suffix_width, "0")}`;
  return (
    <div>
      <h2>Paramètres comptables</h2>
      {!manage && <p className="muted">Lecture seule : seul un expert-comptable peut modifier ces paramètres.</p>}
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
      <form className="card form-grid" onSubmit={save}>
        <fieldset disabled={!manage} className="form-grid contents">
          <Field label="Compte de résultat — bénéfice" hint="Utilisé à la clôture (ex. 1191)"><input aria-label="Compte résultat bénéfice" value={f.result_profit_account} onChange={set("result_profit_account")} /></Field>
          <Field label="Compte de résultat — perte" hint="ex. 1199"><input aria-label="Compte résultat perte" value={f.result_loss_account} onChange={set("result_loss_account")} /></Field>
          <Field label="Préfixe des comptes clients" hint="3 à 8 chiffres"><input aria-label="Préfixe clients" value={f.client_account_prefix} onChange={set("client_account_prefix")} /></Field>
          <Field label="Préfixe des comptes fournisseurs"><input aria-label="Préfixe fournisseurs" value={f.supplier_account_prefix} onChange={set("supplier_account_prefix")} /></Field>
          <Field label="Chiffres du numéro de tiers" hint={`Premier client : ${example} (10 chiffres au total maximum)`}><input aria-label="Chiffres du numéro de tiers" type="number" min={1} max={6} value={f.tiers_suffix_width} onChange={set("tiers_suffix_width")} /></Field>
          <h3 style={{ gridColumn: "1/-1" }}>Lettrage</h3>
          <Field label="Tolérance de lettrage (MAD)" hint="0 = désactivée. Un écart ≤ tolérance est passé en gain/perte (droit de validation requis)."><input aria-label="Tolérance de lettrage" value={f.lettering_tolerance} onChange={set("lettering_tolerance")} /></Field>
          <Field label="Compte d'écart — gain" hint="À choisir avec l'expert (documents contradictoires)"><input aria-label="Compte écart gain" value={f.lettering_gain_account} onChange={set("lettering_gain_account")} /></Field>
          <Field label="Compte d'écart — perte"><input aria-label="Compte écart perte" value={f.lettering_loss_account} onChange={set("lettering_loss_account")} /></Field>
          <h3 style={{ gridColumn: "1/-1" }}>Devises (réévaluation de clôture)</h3>
          <Field label="Écart de conversion — Actif (perte latente)" hint="À confirmer par l'expert (Q26, ex. 3701/3702)"><input aria-label="Compte écart conversion actif" value={f.fx_conversion_asset_account} onChange={set("fx_conversion_asset_account")} /></Field>
          <Field label="Écart de conversion — Passif (gain latent)" hint="À confirmer par l'expert (Q26, ex. 4701/4702)"><input aria-label="Compte écart conversion passif" value={f.fx_conversion_liability_account} onChange={set("fx_conversion_liability_account")} /></Field>
        </fieldset>
        {manage && <div className="toolbar"><button className="primary">Enregistrer</button></div>}
      </form>
    </div>
  );
}
