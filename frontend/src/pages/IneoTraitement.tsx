import { FormEvent, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field } from "../components/common";
import { DOC_KINDS, DOC_STATUSES, invoiceGapCents } from "../lib/ineo";
import { formatCents } from "../lib/money";
import { useFetch } from "../lib/useFetch";
import type { BankConfig, TaxCode, ThirdParty } from "../types";

interface DocDetail {
  id: string; kind: string; original_filename: string; content_type: string; size: number;
  status: string; rejection_reason: string; uploaded_by: string; assigned_to: string;
  entry_id: string; entry_status: string;
  comments: { id: string; author: string; body: string; created_at: string }[];
  extracted_data: Record<string, unknown>;
  validation: { valid: boolean; errors: string[]; warnings: string[] };
  suggestion: {
    known_tiers: boolean; propose_create_tiers: boolean; suggested_kind?: string;
    third_party: { id: string; name: string; ice: string; account: string; payment_term_days: number } | null;
    suggested_account: { code: string; label: string } | null;
    suggested_tax_code: { id: string; code: string; rate: string } | null;
    explanation: string;
  };
}

export default function IneoTraitement() {
  const { docId = "" } = useParams();
  const { company, can } = useApp();
  const write = can("write");
  const base = `/companies/${company?.id}`;
  const docUrl = `${base}/ineo/documents/${docId}`;
  const doc = useFetch(() => (company && docId ? api<DocDetail>(`${docUrl}/`) : Promise.resolve(null)), [company?.id, docId]);
  const thirds = useFetch(() => (company ? api<ThirdParty[]>(`${base}/third-parties/`) : Promise.resolve([])), [company?.id]);
  const taxCodes = useFetch(() => (company ? api<TaxCode[]>(`${base}/tax-codes/?active=1`) : Promise.resolve([])), [company?.id]);
  const bankCfgs = useFetch(() => (company ? api<BankConfig[]>(`${base}/bank/configs/`) : Promise.resolve([])), [company?.id]);

  const [f, setF] = useState({
    third_party: "", supplier_name: "", ice: "", identifiant_fiscal: "", invoice_number: "",
    invoice_date: new Date().toISOString().slice(0, 10), due_date: "",
    ht: "", tva_rate: "20.00", tva_amount: "", ttc: "", account: "",
  });
  const [rejectReason, setRejectReason] = useState("");
  const [comment, setComment] = useState("");
  const [bankCfg, setBankCfg] = useState("");
  const [bankPrev, setBankPrev] = useState<{ summary: { new: number; duplicate: number; error: number; total: number } } | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  useEffect(() => {
    const d = doc.data;
    if (!d) return;
    const ex = d.extracted_data || {};
    const tlines = (ex.tva_lines as { rate?: string; tva?: string }[] | undefined) ?? [];
    setF((cur) => ({
      third_party: String(ex.third_party ?? d.suggestion.third_party?.id ?? cur.third_party ?? ""),
      supplier_name: String(ex.supplier_name ?? d.suggestion.third_party?.name ?? cur.supplier_name ?? ""),
      ice: String(ex.ice ?? d.suggestion.third_party?.ice ?? cur.ice ?? ""),
      identifiant_fiscal: String(ex.identifiant_fiscal ?? cur.identifiant_fiscal ?? ""),
      invoice_number: String(ex.invoice_number ?? cur.invoice_number ?? ""),
      invoice_date: String(ex.invoice_date || cur.invoice_date || new Date().toISOString().slice(0, 10)),
      due_date: String(ex.due_date ?? ""),
      ht: String(ex.ht ?? cur.ht ?? ""),
      tva_rate: String(tlines[0]?.rate ?? d.suggestion.suggested_tax_code?.rate ?? cur.tva_rate ?? "20.00"),
      tva_amount: String(tlines[0]?.tva ?? cur.tva_amount ?? ""),
      ttc: String(ex.ttc ?? cur.ttc ?? ""),
      account: String(ex.account ?? d.suggestion.suggested_account?.code ?? cur.account ?? (d.kind === "SALES_INVOICE" ? "7111" : "6111")),
    }));
  }, [doc.data]);

  const d = doc.data;
  const fail = (e: unknown) => setMsg({ kind: "error", text: (e as Error).message });
  const payload = () => ({
    third_party: f.third_party || null, supplier_name: f.supplier_name, ice: f.ice, identifiant_fiscal: f.identifiant_fiscal,
    invoice_number: f.invoice_number, invoice_date: f.invoice_date, due_date: f.due_date,
    ht: f.ht, ttc: f.ttc, account: f.account,
    tva_lines: f.tva_amount ? [{ rate: f.tva_rate, base: f.ht, tva: f.tva_amount }] : [],
  });

  async function saveExtract(e: FormEvent) {
    e.preventDefault(); setMsg(null);
    try { await api(`${docUrl}/extract/`, { method: "PUT", body: payload() }); setMsg({ kind: "ok", text: "Extraction enregistrée et contrôlée." }); doc.reload(); }
    catch (err) { fail(err); }
  }
  async function proposeEntry() {
    setMsg(null);
    try {
      const r = await api<{ entry_id: string }>(`${docUrl}/propose-entry/`, { method: "POST", body: payload() });
      setMsg({ kind: "ok", text: `Écriture proposée en brouillon (${r.entry_id.slice(0, 8)}).` }); doc.reload();
    } catch (err) { fail(err); }
  }
  async function createTiers() {
    setMsg(null);
    try {
      await api(`${docUrl}/create-tiers/`, { method: "POST", body: { name: f.supplier_name, ice: f.ice, identifiant_fiscal: f.identifiant_fiscal } });
      setMsg({ kind: "ok", text: "Tiers créé avec son compte auxiliaire." }); thirds.reload(); doc.reload();
    } catch (err) { fail(err); }
  }
  async function assignMe() {
    try { await api(`${docUrl}/assign/`, { method: "POST", body: {} }); setMsg({ kind: "ok", text: "Pièce assignée." }); doc.reload(); }
    catch (err) { fail(err); }
  }
  async function rejectDoc(e: FormEvent) {
    e.preventDefault(); setMsg(null);
    try { await api(`${docUrl}/reject/`, { method: "POST", body: { reason: rejectReason } }); setMsg({ kind: "ok", text: "Pièce rejetée (notification envoyée)." }); doc.reload(); }
    catch (err) { fail(err); }
  }
  async function sendComment(e: FormEvent) {
    e.preventDefault();
    if (!comment.trim()) return;
    try { await api(`${docUrl}/comments/`, { method: "POST", body: { body: comment } }); setComment(""); doc.reload(); }
    catch (err) { fail(err); }
  }
  async function runOcr() {
    setMsg(null);
    try { await api(`${docUrl}/ocr/`, { method: "POST", body: {} }); setMsg({ kind: "ok", text: "Extraction OCR exécutée." }); doc.reload(); }
    catch (err) { fail(err); }
  }
  async function runBankPreview() {
    if (!bankCfg) return;
    setMsg(null);
    try { setBankPrev(await api(`${docUrl}/bank-preview/`, { method: "POST", body: { config_id: bankCfg } })); }
    catch (err) { fail(err); }
  }

  if (!d) return <p className="muted">Chargement de la pièce…</p>;
  const previewSrc = `/api${docUrl}/download/?inline=1`;
  const gap = invoiceGapCents(f.ht, f.tva_amount, f.ttc);

  return (
    <div>
      <div className="toolbar">
        <Link to="/ineo/boite">← Boîte de réception</Link>
        <h2 style={{ margin: 0 }}>{d.original_filename}</h2>
        <span className={`badge ${d.status === "REJECTED" ? "PLACEHOLDER" : ""}`} data-testid="doc-status">{DOC_STATUSES[d.status] ?? d.status}</span>
        <span className="muted small">{DOC_KINDS[d.kind] ?? d.kind}</span>
        <div className="spacer" />
        {write && !d.assigned_to && <button onClick={assignMe}>M'assigner</button>}
        <a className="btn" href={`/api${docUrl}/download/`}>Télécharger</a>
      </div>
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}

      <div className="two-cols">
        {/* Left: live file preview + comments + reject */}
        <div>
          <div className="card" style={{ marginBottom: 12 }}>
            <h3>Aperçu de la pièce</h3>
            {d.content_type === "application/pdf" ? (
              <iframe title={d.original_filename} src={previewSrc} style={{ width: "100%", height: 480, border: "1px solid var(--line)" }} />
            ) : d.content_type.startsWith("image/") ? (
              <img src={previewSrc} alt={d.original_filename} style={{ maxWidth: "100%", maxHeight: 480 }} />
            ) : (
              <p className="muted">Aperçu non disponible pour ce type ({d.content_type}). Utilisez Télécharger.</p>
            )}
          </div>
          <div className="card" style={{ marginBottom: 12 }}>
            <h3>Commentaires</h3>
            {d.comments.map((c) => <p key={c.id} className="small"><b>{c.author}</b> : {c.body}</p>)}
            {!d.comments.length && <p className="muted small">Aucun commentaire.</p>}
            <form className="toolbar" onSubmit={sendComment}>
              <input value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Commentaire…" style={{ flex: 1 }} />
              <button>Envoyer</button>
            </form>
          </div>
          {write && d.status !== "POSTED" && (
            <form className="card toolbar" onSubmit={rejectDoc}>
              <Field label="Rejeter la pièce (motif obligatoire)"><input value={rejectReason} onChange={(e) => setRejectReason(e.target.value)} required data-testid="reject-reason" /></Field>
              <button data-testid="reject-btn">Rejeter</button>
            </form>
          )}
        </div>

        {/* Right: extraction form, validation, suggestion, entry proposal */}
        <div>
          {d.kind === "BANK_STATEMENT" ? (
            <div className="card">
              <h3>Relevé bancaire → Aperçu d'import (étape 4)</h3>
              <div className="toolbar">
                <Field label="Compte bancaire configuré">
                  <select value={bankCfg} onChange={(e) => setBankCfg(e.target.value)}>
                    <option value="">—</option>
                    {bankCfgs.data?.map((b) => <option key={b.id} value={b.id}>{b.bank_name} ({b.account})</option>)}
                  </select>
                </Field>
                <button className="primary" onClick={runBankPreview} disabled={!bankCfg}>Prévisualiser l'import</button>
              </div>
              {bankPrev && <p className="small">Aperçu : {bankPrev.summary.new} nouvelle(s), {bankPrev.summary.duplicate} doublon(s), {bankPrev.summary.error} erreur(s).</p>}
            </div>
          ) : (
            <form className="card" onSubmit={saveExtract}>
              <div className="card-title">
                <h3>Saisie / extraction de facture</h3>
                {write && <button type="button" onClick={runOcr}>Lancer OCR</button>}
              </div>

              <div className="info small" data-testid="suggestion-box">
                <b>Suggestion :</b> {d.suggestion.explanation}
                {d.suggestion.propose_create_tiers && write && f.supplier_name && (
                  <> <button type="button" onClick={createTiers} data-testid="create-tiers-btn">Créer le tiers « {f.supplier_name} »</button></>
                )}
              </div>

              {d.validation.errors.length > 0 && (
                <div className="error small" data-testid="extract-errors">
                  {d.validation.errors.map((er, i) => <div key={i}>• {er}</div>)}
                </div>
              )}

              <div className="form-grid">
                <Field label="Tiers existant">
                  <select value={f.third_party} onChange={(e) => {
                    const tp = thirds.data?.find((t) => t.id === e.target.value);
                    setF({ ...f, third_party: e.target.value, supplier_name: tp?.name ?? f.supplier_name });
                  }} data-testid="ex-tiers">
                    <option value="">— Choisir ou saisir ci-dessous —</option>
                    {thirds.data?.map((t) => <option key={t.id} value={t.id}>{t.name} ({t.account_code})</option>)}
                  </select>
                </Field>
                <Field label="Nom fournisseur / client"><input value={f.supplier_name} onChange={(e) => setF({ ...f, supplier_name: e.target.value })} data-testid="ex-name" /></Field>
                <Field label="ICE (15 chiffres)"><input value={f.ice} onChange={(e) => setF({ ...f, ice: e.target.value })} data-testid="ex-ice" /></Field>
                <Field label="N° facture"><input value={f.invoice_number} onChange={(e) => setF({ ...f, invoice_number: e.target.value })} data-testid="ex-num" /></Field>
                <Field label="Date facture"><input type="date" value={f.invoice_date} onChange={(e) => setF({ ...f, invoice_date: e.target.value })} data-testid="ex-date" /></Field>
                <Field label="Échéance (optionnel)"><input type="date" value={f.due_date} onChange={(e) => setF({ ...f, due_date: e.target.value })} /></Field>
                <Field label="Montant HT"><input value={f.ht} onChange={(e) => setF({ ...f, ht: e.target.value })} data-testid="ex-ht" /></Field>
                <Field label="Taux TVA %"><select value={f.tva_rate} onChange={(e) => setF({ ...f, tva_rate: e.target.value })}>
                  {Array.from(new Set(["20.00", "14.00", "10.00", "7.00", "0.00", ...(taxCodes.data?.map((t) => t.rate) ?? [])])).map((r) => <option key={r} value={r}>{r}%</option>)}
                </select></Field>
                <Field label="Montant TVA"><input value={f.tva_amount} onChange={(e) => setF({ ...f, tva_amount: e.target.value })} data-testid="ex-tva" /></Field>
                <Field label="Montant TTC" hint={gap !== null && gap !== 0 ? `Écart HT+TVA-TTC : ${formatCents(gap)}` : "Équilibré"}>
                  <input value={f.ttc} onChange={(e) => setF({ ...f, ttc: e.target.value })} data-testid="ex-ttc" />
                </Field>
                <Field label="Compte charge / produit (classe 6/7)"><input value={f.account} onChange={(e) => setF({ ...f, account: e.target.value })} data-testid="ex-account" /></Field>
              </div>

              <div className="toolbar">
                {write && d.status !== "POSTED" && <button type="submit" data-testid="ex-save">Enregistrer l'extraction</button>}
                {write && !d.entry_id && d.status !== "REJECTED" && (
                  <button type="button" className="primary" onClick={proposeEntry} data-testid="ex-propose">Proposer l'écriture (brouillon)</button>
                )}
                {d.entry_id && (
                  <Link className="btn primary" to={`/compta/ecritures?open=${d.entry_id}`} data-testid="ex-entry-link">
                    Ouvrir l'écriture ({d.entry_status === "VALIDATED" ? "Validée" : "Brouillon"})
                  </Link>
                )}
              </div>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
