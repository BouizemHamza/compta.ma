import { FormEvent, useState } from "react";
import { api } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field } from "../components/common";
import { useFetch } from "../lib/useFetch";
import type { JournalRow } from "../types";

const TYPES: Record<string, string> = { ACHATS: "Achats", VENTES: "Ventes", BANQUE: "Banque", CAISSE: "Caisse", OD: "Opérations diverses", PAIE: "Paie", AN: "À-nouveaux" };
interface Form { id?: string; code: string; name: string; type: string; counterpart: string; used?: boolean }

export default function Journaux() {
  const { company, can } = useApp();
  const manage = can("manage_master_data");
  const [form, setForm] = useState<Form | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const base = `/companies/${company?.id}/journals`;
  const list = useFetch(() => (company ? api<JournalRow[]>(`${base}/`) : Promise.resolve([])), [company?.id]);

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!form) return;
    setMsg(null);
    try {
      if (form.id) await api(`${base}/${form.id}/`, { method: "PUT", body: { code: form.code, name: form.name, type: form.type, counterpart: form.counterpart } });
      else await api(`${base}/create/`, { method: "POST", body: form });
      setMsg({ kind: "ok", text: "Journal enregistré." }); setForm(null); list.reload();
    } catch (err) { setMsg({ kind: "error", text: (err as Error).message }); }
  }
  async function remove(j: JournalRow) {
    if (!window.confirm(`Supprimer le journal ${j.code} ?`)) return;
    try { await api(`${base}/${j.id}/`, { method: "DELETE" }); setMsg({ kind: "ok", text: "Journal supprimé." }); list.reload(); } catch (err) { setMsg({ kind: "error", text: (err as Error).message }); }
  }
  return (
    <div>
      <h2>Journaux</h2>
      <div className="toolbar">{manage && <button className="primary" onClick={() => { setForm({ code: "", name: "", type: "BANQUE", counterpart: "" }); setMsg(null); }}>Nouveau journal</button>}</div>
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
      {form && (
        <form className="card form-grid" onSubmit={save}>
          <Field label="Code" hint={form.used ? "Journal utilisé : code verrouillé" : "1 à 10 lettres/chiffres"}><input aria-label="Code journal" value={form.code} disabled={form.used} onChange={(e) => setForm({ ...form, code: e.target.value })} required /></Field>
          <Field label="Nom"><input aria-label="Nom du journal" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required /></Field>
          <Field label="Type"><select aria-label="Type de journal" value={form.type} disabled={form.used} onChange={(e) => setForm({ ...form, type: e.target.value })}>{Object.entries(TYPES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
          <Field label="Compte de contrepartie" hint="ex. 5141 pour une banque"><input aria-label="Contrepartie" value={form.counterpart} onChange={(e) => setForm({ ...form, counterpart: e.target.value })} /></Field>
          <div className="toolbar"><button className="primary">Enregistrer</button><button type="button" onClick={() => setForm(null)}>Annuler</button></div>
        </form>
      )}
      {list.error && <Banner kind="error">{list.error}</Banner>}
      <table className="grid"><thead><tr><th>Code</th><th>Nom</th><th>Type</th><th>Contrepartie</th><th></th></tr></thead>
        <tbody>
          {list.data?.map((j) => (
            <tr key={j.id}><td><b>{j.code}</b></td><td>{j.name}</td><td>{TYPES[j.type] ?? j.type}</td><td>{j.counterpart}</td>
              <td className="actions">{manage && <><button onClick={() => { setForm({ ...j, used: j.used }); setMsg(null); }}>Modifier</button>
                {!j.used && !["OD", "AN"].includes(j.type) && <button onClick={() => remove(j)}>Supprimer</button>}</>}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
