import { FormEvent, useState } from "react";
import { api } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field } from "../components/common";
import { useFetch } from "../lib/useFetch";

interface IneoCfg { ocr_engine: string; external_ocr_provider: string; amount_tolerance: string; notify_on_reject: boolean; notify_on_post: boolean }

export default function IneoParametres() {
  const { company, can } = useApp();
  const manage = can("manage_master_data");
  const url = `/companies/${company?.id}/ineo/settings/`;
  const st = useFetch(() => (company ? api<IneoCfg>(url) : Promise.resolve(null)), [company?.id]);
  const [patch, setPatch] = useState<Partial<IneoCfg>>({});
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const cur = st.data ? { ...st.data, ...patch } : null;

  async function save(e: FormEvent) {
    e.preventDefault(); setMsg(null);
    try { await api(url, { method: "PUT", body: cur }); setPatch({}); st.reload(); setMsg({ kind: "ok", text: "Paramètres INEO enregistrés." }); }
    catch (err) { setMsg({ kind: "error", text: (err as Error).message }); }
  }

  return (
    <div>
      <h2>INEO — Paramètres</h2>
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
      {cur && (
        <form className="card form-grid" onSubmit={save}>
          <fieldset disabled={!manage} className="form-grid contents">
            <Field label="Moteur OCR">
              <select value={cur.ocr_engine} onChange={(e) => setPatch({ ...patch, ocr_engine: e.target.value })}>
                <option value="MANUAL">Saisie manuelle (par défaut)</option>
                <option value="TESSERACT">Tesseract local (si installé)</option>
                <option value="EXTERNAL">API externe (désactivée)</option>
              </select>
            </Field>
            <Field label="Fournisseur OCR externe (réservé)" hint="Aucun appel externe payant sans choix explicite.">
              <input value={cur.external_ocr_provider} onChange={(e) => setPatch({ ...patch, external_ocr_provider: e.target.value })} />
            </Field>
            <Field label="Tolérance HT + TVA = TTC (MAD)">
              <input value={cur.amount_tolerance} onChange={(e) => setPatch({ ...patch, amount_tolerance: e.target.value })} />
            </Field>
            <div className="form-checks">
              <label className="check">
                <input type="checkbox" checked={cur.notify_on_reject} onChange={(e) => setPatch({ ...patch, notify_on_reject: e.target.checked })} />
                <span>Notifier par email en cas de rejet</span>
              </label>
              <label className="check">
                <input type="checkbox" checked={cur.notify_on_post} onChange={(e) => setPatch({ ...patch, notify_on_post: e.target.checked })} />
                <span>Notifier par email lors de la comptabilisation</span>
              </label>
            </div>
          </fieldset>
          {manage && <div className="toolbar"><button className="primary">Enregistrer</button></div>}
        </form>
      )}
    </div>
  );
}
