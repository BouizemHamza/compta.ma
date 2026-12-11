import { FormEvent, useState } from "react";
import { api } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field } from "../components/common";
import { useFetch } from "../lib/useFetch";
import type { TaxCodeRow } from "../types";

const KINDS: Record<string, string> = { COLLECTEE: "TVA collectée", DEDUCTIBLE_CHARGES: "Déductible sur charges", DEDUCTIBLE_IMMOS: "Déductible sur immobilisations", EXONERE: "Exonéré / hors champ" };
interface Form { id?: string; code: string; label: string; rate: string; kind: string; account: string; valid_from: string; valid_to: string; is_active: boolean; used?: boolean }
const fd = (iso: string | null) => (iso ? iso.split("-").reverse().join("/") : "");

export default function CodesTva() {
  const { company, can } = useApp();
  const manage = can("manage_master_data");
  const [form, setForm] = useState<Form | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const base = `/companies/${company?.id}/tax-codes`;
  const list = useFetch(() => (company ? api<TaxCodeRow[]>(`${base}/`) : Promise.resolve([])), [company?.id]);

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!form) return;
    setMsg(null);
    const body = { code: form.code, label: form.label, rate: form.rate, kind: form.kind, account: form.account, valid_from: form.valid_from || null, valid_to: form.valid_to || null, is_active: form.is_active };
    try {
      if (form.id) await api(`${base}/${form.id}/`, { method: "PUT", body }); else await api(`${base}/create/`, { method: "POST", body });
      setMsg({ kind: "ok", text: "Code TVA enregistré." }); setForm(null); list.reload();
    } catch (err) { setMsg({ kind: "error", text: (err as Error).message }); }
  }
  async function remove(t: TaxCodeRow) {
    if (!window.confirm(`Supprimer le code ${t.code} ?`)) return;
    try { await api(`${base}/${t.id}/`, { method: "DELETE" }); list.reload(); } catch (err) { setMsg({ kind: "error", text: (err as Error).message }); }
  }
  return (
    <div>
      <h2>Codes TVA</h2>
      <p className="muted small">Un code utilisé par des écritures ne peut plus changer de taux : fermez sa validité (date de fin) et créez un nouveau code avec une date de début.</p>
      <div className="toolbar">{manage && <button className="primary" onClick={() => { setForm({ code: "", label: "", rate: "20", kind: "COLLECTEE", account: "", valid_from: "", valid_to: "", is_active: true }); setMsg(null); }}>Nouveau code</button>}</div>
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
      {form && (
        <form className="card form-grid" onSubmit={save}>
          <Field label="Code"><input aria-label="Code TVA" value={form.code} disabled={!!form.id} onChange={(e) => setForm({ ...form, code: e.target.value })} required /></Field>
          <Field label="Libellé"><input aria-label="Libellé TVA" value={form.label} onChange={(e) => setForm({ ...form, label: e.target.value })} required /></Field>
          <Field label="Taux (%)"><input aria-label="Taux" inputMode="decimal" value={form.rate} disabled={form.used} onChange={(e) => setForm({ ...form, rate: e.target.value })} required /></Field>
          <Field label="Nature"><select aria-label="Nature" value={form.kind} disabled={form.used} onChange={(e) => setForm({ ...form, kind: e.target.value })}>{Object.entries(KINDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
          <Field label="Compte de TVA"><input aria-label="Compte de TVA" value={form.account} onChange={(e) => setForm({ ...form, account: e.target.value })} /></Field>
          <Field label="Valide du"><input type="date" value={form.valid_from} onChange={(e) => setForm({ ...form, valid_from: e.target.value })} /></Field>
          <Field label="Valide jusqu'au"><input type="date" value={form.valid_to} onChange={(e) => setForm({ ...form, valid_to: e.target.value })} /></Field>
          <label className="check"><input type="checkbox" checked={form.is_active} onChange={(e) => setForm({ ...form, is_active: e.target.checked })} /> Actif</label>
          <div className="toolbar"><button className="primary">Enregistrer</button><button type="button" onClick={() => setForm(null)}>Annuler</button></div>
        </form>
      )}
      {list.error && <Banner kind="error">{list.error}</Banner>}
      <table className="grid"><thead><tr><th>Code</th><th>Libellé</th><th className="num">Taux</th><th>Nature</th><th>Compte</th><th>Validité</th><th>Statut</th><th></th></tr></thead>
        <tbody>
          {list.data?.map((t) => (
            <tr key={t.id} className={t.is_active ? "" : "inactive"}><td><b>{t.code}</b></td><td>{t.label}</td><td className="num">{t.rate} %</td><td>{KINDS[t.kind] ?? t.kind}</td><td>{t.account}</td>
              <td>{t.valid_from || t.valid_to ? `${fd(t.valid_from) || "…"} → ${fd(t.valid_to) || "…"}` : "toujours"}</td><td>{t.is_active ? "Actif" : "Inactif"}</td>
              <td className="actions">{manage && <><button onClick={() => { setForm({ id: t.id, code: t.code, label: t.label, rate: t.rate, kind: t.kind, account: t.account, valid_from: t.valid_from ?? "", valid_to: t.valid_to ?? "", is_active: t.is_active, used: t.used }); setMsg(null); }}>Modifier</button>
                {!t.used && <button onClick={() => remove(t)}>Supprimer</button>}</>}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
