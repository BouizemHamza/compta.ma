import { ChangeEvent, useState } from "react";
import { Link } from "react-router-dom";
import { api, qs, uploadFiles } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field } from "../components/common";
import { DOC_KINDS, DOC_STATUSES, formatBytes } from "../lib/ineo";
import { useFetch } from "../lib/useFetch";

interface DocRow {
  id: string; kind: string; original_filename: string; size: number; status: string;
  rejection_reason: string; uploaded_by: string; assigned_to: string; entry_id: string; entry_status: string; created_at: string;
}

export default function IneoInbox() {
  const { company, can } = useApp();
  const base = `/companies/${company?.id}/ineo`;
  const [status, setStatus] = useState("");
  const [kind, setKind] = useState("");
  const [uploader, setUploader] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [upKind, setUpKind] = useState("PURCHASE_INVOICE");
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  const list = useFetch(
    () => (company ? api<DocRow[]>(`${base}/documents/` + qs({ status, kind, uploader, date_from: from, date_to: to })) : Promise.resolve([])),
    [company?.id, status, kind, uploader, from, to]);

  async function onUpload(e: ChangeEvent<HTMLInputElement>) {
    const fs = e.target.files ? Array.from(e.target.files) : [];
    e.target.value = "";
    if (!fs.length || !company) return;
    setMsg(null);
    try { await uploadFiles(`${base}/documents/`, fs, { kind: upKind }); setMsg({ kind: "ok", text: `${fs.length} pièce(s) ajoutée(s).` }); list.reload(); }
    catch (err) { setMsg({ kind: "error", text: (err as Error).message }); }
  }

  return (
    <div>
      <h2>INEO — Boîte de réception</h2>
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
      <div className="toolbar">
        <label>Statut<select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">Tous</option>
          {Object.entries(DOC_STATUSES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select></label>
        <label>Type<select value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">Tous</option>
          {Object.entries(DOC_KINDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select></label>
        <label>Déposant<input value={uploader} onChange={(e) => setUploader(e.target.value)} placeholder="email" /></label>
        <label>Du<input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
        <label>Au<input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>
      </div>
      {can("upload") && (
        <div className="card toolbar">
          <Field label="Type"><select value={upKind} onChange={(e) => setUpKind(e.target.value)}>
            {Object.entries(DOC_KINDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select></Field>
          <Field label="Déposer une pièce (PDF, JPG, PNG, XLSX, CSV)"><input type="file" multiple accept=".pdf,.jpg,.jpeg,.png,.xlsx,.csv" onChange={onUpload} data-testid="inbox-upload" /></Field>
        </div>
      )}
      <table className="grid" data-testid="ineo-inbox">
        <thead><tr><th>Date</th><th>Fichier</th><th>Type</th><th>Déposant</th><th className="num">Taille</th><th>Statut</th><th>Assigné</th><th>Écriture</th><th></th></tr></thead>
        <tbody>
          {(list.data ?? []).map((d) => (
            <tr key={d.id}>
              <td>{d.created_at.slice(0, 10)}</td>
              <td><b>{d.original_filename}</b></td>
              <td>{DOC_KINDS[d.kind] ?? d.kind}</td>
              <td className="small">{d.uploaded_by}</td>
              <td className="num">{formatBytes(d.size)}</td>
              <td><span className={`badge ${d.status === "REJECTED" ? "PLACEHOLDER" : ""}`}>{DOC_STATUSES[d.status] ?? d.status}</span></td>
              <td className="small">{d.assigned_to || "—"}</td>
              <td>{d.entry_id ? <Link to={`/compta/ecritures?open=${d.entry_id}`}>{d.entry_status === "VALIDATED" ? "Validée" : "Brouillon"}</Link> : "—"}</td>
              <td><Link className="btn" to={`/ineo/traitement/${d.id}`} data-testid={`treat-${d.original_filename}`}>Traiter</Link></td>
            </tr>
          ))}
          {!list.data?.length && <tr><td colSpan={9} className="muted">Aucune pièce dans la boîte de réception.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}
