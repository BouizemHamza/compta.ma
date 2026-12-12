import { FormEvent, useState } from "react";
import { api, qs } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field, ImportWizard } from "../components/common";
import { useFetch } from "../lib/useFetch";
import type { AccountRow, AnalyticSectionDto, Page } from "../types";

const TYPES: Record<string, string> = { GENERAL: "Général", TIERS_CLIENT: "Client", TIERS_FOURNISSEUR: "Fournisseur", BANQUE: "Banque", CAISSE: "Caisse" };
interface Form { id?: string; code: string; label: string; type: string; is_reconcilable: boolean; default_analytic_section?: string; used?: boolean }
const blank: Form = { code: "", label: "", type: "GENERAL", is_reconcilable: false, default_analytic_section: "" };

export default function PlanComptable() {
  const { company, can } = useApp();
  const manage = can("manage_master_data");
  const [q, setQ] = useState("");
  const [cls, setCls] = useState("");
  const [type, setType] = useState("");
  const [active, setActive] = useState("1");
  const [form, setForm] = useState<Form | null>(null);
  const [importing, setImporting] = useState(false);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const base = `/companies/${company?.id}/accounts`;
  const list = useFetch(() => (company ? api<Page<AccountRow>>(`${base}/manage/` + qs({ q, class: cls, type, active, page_size: "all" })) : Promise.resolve(null)),
    [company?.id, q, cls, type, active]);
  const sections = useFetch(() => (company ? api<AnalyticSectionDto[]>(`/companies/${company.id}/analytic/sections/?active=1`) : Promise.resolve([])), [company?.id]);
  const filt = (fn: (v: string) => void) => (e: { target: { value: string } }) => { fn(e.target.value); };

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!form) return;
    setMsg(null);
    try {
      if (form.id) await api(`${base}/${form.id}/`, { method: "PUT", body: { code: form.code, label: form.label, type: form.type, is_reconcilable: form.is_reconcilable, default_analytic_section: form.default_analytic_section ?? "" } });
      else await api(`${base}/manage/`, { method: "POST", body: form });
      setMsg({ kind: "ok", text: form.id ? "Compte modifié." : `Compte ${form.code} créé.` });
      setForm(null); list.reload();
    } catch (err) { setMsg({ kind: "error", text: (err as Error).message }); }
  }
  async function toggle(a: AccountRow) {
    setMsg(null);
    try { await api(`${base}/${a.id}/`, { method: "PUT", body: { is_active: !a.is_active } }); list.reload(); } catch (err) { setMsg({ kind: "error", text: (err as Error).message }); }
  }

  const d = list.data;
  return (
    <div>
      <h2>Plan comptable</h2>
      <div className="toolbar">
        <label>Recherche<input value={q} onChange={filt(setQ)} placeholder="code ou intitulé" /></label>
        <label>Classe<select value={cls} onChange={filt(setCls)}><option value="">Toutes</option>{[1, 2, 3, 4, 5, 6, 7, 8, 9].map((c) => <option key={c} value={c}>Classe {c}</option>)}</select></label>
        <label>Type<select value={type} onChange={filt(setType)}><option value="">Tous</option>{Object.entries(TYPES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        <label>Statut<select value={active} onChange={filt(setActive)}><option value="1">Actifs</option><option value="0">Inactifs</option><option value="">Tous</option></select></label>
        {manage && <button className="primary" onClick={() => { setForm({ ...blank }); setMsg(null); }}>Nouveau compte</button>}
        {manage && <button onClick={() => setImporting(true)}>Importer un plan…</button>}
      </div>
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
      {importing && (
        <ImportWizard title="Importer un plan comptable" basePath={`${base}/import`} onClose={() => setImporting(false)} onDone={() => list.reload()}
          hint="Fichier .csv ou .xlsx avec les colonnes : code, intitulé (label), type (general, client, fournisseur, banque, caisse), lettrable (0/1). Codes de 4 à 10 chiffres. L'import est répétable : les comptes existants sont mis à jour, jamais dupliqués."
          describe={(r) => `${r.code} — ${r.label}`} />
      )}
      {form && (
        <form className="card form-grid" onSubmit={save}>
          <Field label="Code" hint={form.used ? "Compte utilisé : numéro verrouillé" : "4 à 10 chiffres"}><input aria-label="Code" value={form.code} disabled={form.used} onChange={(e) => setForm({ ...form, code: e.target.value })} required /></Field>
          <Field label="Intitulé"><input aria-label="Intitulé" value={form.label} onChange={(e) => setForm({ ...form, label: e.target.value })} required /></Field>
          <Field label="Type"><select aria-label="Type" value={form.type} disabled={form.used} onChange={(e) => setForm({ ...form, type: e.target.value })}>{Object.entries(TYPES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
          <div className="form-checks">
            <label className="check"><input type="checkbox" checked={form.is_reconcilable} onChange={(e) => setForm({ ...form, is_reconcilable: e.target.checked })} /> <span>Lettrable</span></label>
          </div>
          {form.id && (form.code.startsWith("6") || form.code.startsWith("7")) && (
            <Field label="Section analytique par défaut">
              <select aria-label="Section analytique par défaut" value={form.default_analytic_section ?? ""} onChange={(e) => setForm({ ...form, default_analytic_section: e.target.value })}>
                <option value="">— Aucune —</option>
                {sections.data?.map((s) => <option key={s.id} value={s.id}>{s.axis_code} / {s.code} — {s.label}</option>)}
              </select>
            </Field>
          )}
          <div className="toolbar"><button className="primary">Enregistrer</button><button type="button" onClick={() => setForm(null)}>Annuler</button></div>
        </form>
      )}
      {list.error && <Banner kind="error">{list.error}</Banner>}
      {d && (
        <>
          <table className="grid" data-testid="accounts">
            <thead><tr><th>Code</th><th>Intitulé</th><th>Classe</th><th>Type</th><th>Lettrable</th><th>Analytique</th><th>Statut</th><th></th></tr></thead>
            <tbody>
              {d.results.map((a) => (
                <tr key={a.id} className={a.is_active ? "" : "inactive"}>
                  <td><b>{a.code}</b></td><td>{a.label}</td><td>{a.class}</td><td>{TYPES[a.type] ?? a.type}</td><td>{a.is_reconcilable ? "Oui" : ""}</td><td>{a.default_analytic_section_code ?? ""}</td><td>{a.is_active ? "Actif" : "Inactif"}</td>
                  <td className="actions">{manage && <>
                    <button onClick={() => { setForm({ id: a.id, code: a.code, label: a.label, type: a.type, is_reconcilable: a.is_reconcilable, default_analytic_section: a.default_analytic_section ?? "", used: a.used }); setMsg(null); }}>Modifier</button>
                    <button onClick={() => toggle(a)}>{a.is_active ? "Désactiver" : "Réactiver"}</button></>}</td>
                </tr>
              ))}
              {!d.results.length && <tr><td colSpan={8} className="muted">Aucun compte.</td></tr>}
            </tbody>
          </table>
          <p className="muted small" style={{ marginTop: 8 }}>{d.count} compte(s)</p>
        </>
      )}
    </div>
  );
}
