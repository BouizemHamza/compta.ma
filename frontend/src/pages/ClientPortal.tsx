import { ChangeEvent, DragEvent, FormEvent, useState } from "react";
import { api, uploadFiles } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field } from "../components/common";
import { DOC_KINDS, DOC_STATUSES, formatBytes } from "../lib/ineo";
import { useFetch } from "../lib/useFetch";

interface DocRow { id: string; kind: string; original_filename: string; size: number; status: string; rejection_reason: string; created_at: string }
interface DocDetail extends DocRow { comments: { id: string; author: string; body: string; created_at: string }[] }

/** Simplified portal layout for CLIENT_USER: ONLY upload & their company's document inbox (no ledger navigation). */
export default function ClientPortal() {
  const { user, company, companies, setCompanyId, logout, lang, setLang, t } = useApp();
  const base = `/companies/${company?.id}/ineo`;
  const [kind, setKind] = useState("PURCHASE_INVOICE");
  const [drag, setDrag] = useState(false);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [openId, setOpenId] = useState("");
  const [comment, setComment] = useState("");
  const list = useFetch(() => (company ? api<DocRow[]>(`${base}/documents/`) : Promise.resolve([])), [company?.id]);
  const detail = useFetch(() => (company && openId ? api<DocDetail>(`${base}/documents/${openId}/`) : Promise.resolve(null)), [company?.id, openId]);

  async function sendFiles(fileList: File[]) {
    if (!fileList.length || !company) return;
    setMsg(null);
    try {
      await uploadFiles(`${base}/documents/`, fileList, { kind });
      setMsg({ kind: "ok", text: `${fileList.length} pièce(s) déposée(s).` });
      list.reload();
    } catch (err) { setMsg({ kind: "error", text: (err as Error).message }); }
  }
  function onPick(e: ChangeEvent<HTMLInputElement>) {
    const fs = e.target.files ? Array.from(e.target.files) : [];
    e.target.value = "";
    sendFiles(fs);
  }
  function onDrop(e: DragEvent) {
    e.preventDefault(); setDrag(false);
    sendFiles(Array.from(e.dataTransfer.files));
  }
  async function sendComment(e: FormEvent) {
    e.preventDefault();
    if (!comment.trim() || !openId) return;
    try {
      await api(`${base}/documents/${openId}/comments/`, { method: "POST", body: { body: comment } });
      setComment(""); detail.reload();
    } catch (err) { setMsg({ kind: "error", text: (err as Error).message }); }
  }

  return (
    <div data-testid="client-portal">
      <a href="#portal-main" className="skip-link" data-testid="skip-link">{t("Aller au contenu principal")}</a>
      <header className="topbar">
        <strong style={{ color: "var(--brand)", fontSize: 18 }}>{t("Compta MA — Portail client")}</strong>
        {companies.length > 1 ? (
          <label>{t("Société")}<select value={company?.id ?? ""} onChange={(e) => setCompanyId(e.target.value)}>
            {companies.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select></label>
        ) : <span className="muted">{company?.name}</span>}
        <div className="spacer" />
        <button
          type="button"
          onClick={() => setLang(lang === "fr" ? "ar" : "fr")}
          data-testid="lang-toggle"
          aria-label={lang === "fr" ? "Passer en arabe (RTL)" : "Passer en français (LTR)"}
        >
          {lang === "fr" ? "العربية" : "FR"}
        </button>
        <span className="muted small">{user?.email}</span>
        <button type="button" onClick={() => logout()}>{t("Déconnexion")}</button>
      </header>
      <main id="portal-main" tabIndex={-1} className="content" style={{ maxWidth: 1000, margin: "0 auto" }}>
        <h2>{t("Déposer vos pièces comptables")}</h2>
        {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
        <div className="card" onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)} onDrop={onDrop}
          style={{ border: drag ? "2px dashed var(--brand)" : "2px dashed var(--line)", textAlign: "center", marginBottom: 16 }}>
          <div className="toolbar" style={{ justifyContent: "center" }}>
            <Field label="Type de pièce">
              <select value={kind} onChange={(e) => setKind(e.target.value)} data-testid="portal-kind">
                {Object.entries(DOC_KINDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </Field>
            <Field label="Déposer un ou plusieurs fichiers (PDF, JPG, PNG, XLSX, CSV)">
              <input type="file" multiple accept=".pdf,.jpg,.jpeg,.png,.xlsx,.csv" onChange={onPick} data-testid="portal-upload" />
            </Field>
          </div>
          <p className="muted small">Glissez-déposez vos pièces ici ou utilisez le sélecteur ci-dessus.</p>
        </div>

        <h3>Mes pièces déposées</h3>
        <table className="grid" data-testid="portal-docs">
          <thead><tr><th>Date</th><th>Fichier</th><th>Type</th><th className="num">Taille</th><th>Statut</th><th>Motif / Actions</th></tr></thead>
          <tbody>
            {(list.data ?? []).map((d) => (
              <tr key={d.id}>
                <td>{d.created_at.slice(0, 10)}</td>
                <td><b>{d.original_filename}</b></td>
                <td>{DOC_KINDS[d.kind] ?? d.kind}</td>
                <td className="num">{formatBytes(d.size)}</td>
                <td><span className={`badge ${d.status === "REJECTED" ? "PLACEHOLDER" : ""}`}>{DOC_STATUSES[d.status] ?? d.status}</span></td>
                <td>
                  {d.rejection_reason && <div className="error-inline">Motif : {d.rejection_reason}</div>}
                  <button onClick={() => setOpenId(openId === d.id ? "" : d.id)} data-testid={`portal-open-${d.original_filename}`}>Commentaires</button>{" "}
                  <a className="btn" href={`/api${base}/documents/${d.id}/download/`}>Télécharger</a>
                </td>
              </tr>
            ))}
            {!list.data?.length && <tr><td colSpan={6} className="muted">Aucune pièce déposée pour le moment.</td></tr>}
          </tbody>
        </table>

        {openId && detail.data && (
          <div className="card" style={{ marginTop: 12 }} data-testid="portal-comments">
            <h3>Commentaires — {detail.data.original_filename}</h3>
            {detail.data.comments.map((c) => <p key={c.id} className="small"><b>{c.author}</b> ({c.created_at.slice(0, 16).replace("T", " ")}) : {c.body}</p>)}
            {!detail.data.comments.length && <p className="muted small">Aucun commentaire.</p>}
            <form className="toolbar" onSubmit={sendComment}>
              <input value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Écrire un commentaire au cabinet…" style={{ flex: 1 }} data-testid="portal-comment-input" />
              <button className="primary" data-testid="portal-comment-send">Envoyer</button>
            </form>
          </div>
        )}
      </main>
    </div>
  );
}
