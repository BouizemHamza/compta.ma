import { useState } from "react";
import { api, qs } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field } from "../components/common";
import { apiToCents, formatCents } from "../lib/money";
import { useFetch } from "../lib/useFetch";
import type { TaxCodeRow, TvaInvoiceDto } from "../types";

const fd = (iso: string | null) => (iso ? iso.split("-").reverse().join("/") : "");
const fm = (v: string) => formatCents(apiToCents(v));
type Msg = { kind: "ok" | "error"; text: string } | null;
const blank = { kind: "VENTE", third_party_name: "", third_party_ice: "", third_party_if: "", number: "",
  invoice_date: "", ht: "", tax_code: "", payment_date: "", payment_mode: "" };

export default function TvaFactures() {
  const { company } = useApp();
  const [kind, setKind] = useState("");
  const [q, setQ] = useState("");
  const [form, setForm] = useState<typeof blank | null>(null);
  const [msg, setMsg] = useState<Msg>(null);
  const base = `/companies/${company?.id}/tva`;
  const codes = useFetch(() => (company ? api<TaxCodeRow[]>(`/companies/${company.id}/tax-codes/`) : Promise.resolve([])), [company?.id]);
  const list = useFetch(() => (company ? api<TvaInvoiceDto[]>(`${base}/invoices/` + qs({ kind, q })) : Promise.resolve([])), [company?.id, kind, q]);
  const set = (k: keyof typeof blank) => (e: { target: { value: string } }) => setForm((f) => (f ? { ...f, [k]: e.target.value } : f));

  async function save() {
    if (!form) return;
    setMsg(null);
    try {
      await api(`${base}/invoices/`, { method: "POST", body: { ...form, payment_date: form.payment_date || null } });
      setForm(null); list.reload(); setMsg({ kind: "ok", text: "Facture enregistrée." });
    } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); }
  }
  async function markPaid(inv: TvaInvoiceDto) {
    const d = window.prompt("Date de paiement (AAAA-MM-JJ) :", new Date().toISOString().slice(0, 10));
    if (!d) return;
    try { await api(`${base}/invoices/${inv.id}/`, { method: "PUT", body: { payment_date: d } }); list.reload(); }
    catch (e) { setMsg({ kind: "error", text: (e as Error).message }); }
  }
  async function remove(inv: TvaInvoiceDto) {
    if (!window.confirm(`Supprimer la facture ${inv.number} ?`)) return;
    try { await api(`${base}/invoices/${inv.id}/`, { method: "DELETE" }); list.reload(); }
    catch (e) { setMsg({ kind: "error", text: (e as Error).message }); }
  }
  return (
    <div>
      <h2>Factures (mode TVA seule)</h2>
      <p className="muted small">Ce module sert les sociétés sans comptabilité complète : ces factures alimentent la déclaration mais ne créent aucune écriture.</p>
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
      <div className="toolbar">
        <label>Type<select value={kind} onChange={(e) => setKind(e.target.value)}><option value="">Tous</option><option value="VENTE">Ventes</option><option value="ACHAT">Achats</option></select></label>
        <label>Recherche<input value={q} onChange={(e) => setQ(e.target.value)} placeholder="numéro, tiers" /></label>
        <span className="spacer" />
        <button className="primary" data-testid="inv-new" onClick={() => setForm(blank)}>Nouvelle facture</button>
      </div>
      {form && (
        <div className="card" data-testid="inv-form">
          <div className="toolbar">
            <Field label="Type"><select value={form.kind} onChange={set("kind")} data-testid="inv-kind"><option value="VENTE">Vente</option><option value="ACHAT">Achat</option></select></Field>
            <Field label="Tiers"><input value={form.third_party_name} onChange={set("third_party_name")} data-testid="inv-tiers" /></Field>
            <Field label="ICE"><input value={form.third_party_ice} onChange={set("third_party_ice")} size={16} /></Field>
            <Field label="IF"><input value={form.third_party_if} onChange={set("third_party_if")} size={10} /></Field>
            <Field label="N° pièce"><input value={form.number} onChange={set("number")} data-testid="inv-number" /></Field>
            <Field label="Date facture"><input type="date" value={form.invoice_date} onChange={set("invoice_date")} data-testid="inv-date" /></Field>
            <Field label="HT (MAD)"><input value={form.ht} onChange={set("ht")} inputMode="decimal" data-testid="inv-ht" /></Field>
            <Field label="Code TVA"><select value={form.tax_code} onChange={set("tax_code")} data-testid="inv-taxcode">
              <option value="">— choisir —</option>{(codes.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.code} ({c.rate}%)</option>)}</select></Field>
            <Field label="Date de paiement" hint="vide = non réglée"><input type="date" value={form.payment_date} onChange={set("payment_date")} data-testid="inv-payment" /></Field>
            <Field label="Mode de paiement"><input value={form.payment_mode} onChange={set("payment_mode")} /></Field>
          </div>
          <button className="primary" onClick={save} data-testid="inv-save">Enregistrer</button> <button onClick={() => setForm(null)}>Annuler</button>
        </div>
      )}
      <table className="grid" data-testid="inv-list">
        <thead><tr><th>Type</th><th>N°</th><th>Date</th><th>Tiers</th><th>ICE</th><th className="num">HT</th><th>Taux</th><th className="num">TVA</th><th>Réglée le</th><th></th></tr></thead>
        <tbody>
          {(list.data ?? []).map((i) => (
            <tr key={i.id}>
              <td>{i.kind === "VENTE" ? "Vente" : "Achat"}</td><td>{i.number}</td><td>{fd(i.invoice_date)}</td>
              <td>{i.third_party_name}</td><td>{i.third_party_ice || <span className="neg">manquant</span>}</td>
              <td className="num">{fm(i.ht)}</td><td>{i.rate}%</td><td className="num">{fm(i.tva_amount)}</td>
              <td>{i.payment_date ? fd(i.payment_date) : <button className="link" onClick={() => markPaid(i)}>Marquer réglée</button>}</td>
              <td><button className="link" onClick={() => remove(i)}>Supprimer</button></td>
            </tr>
          ))}
          {list.data && !list.data.length && <tr><td colSpan={10} className="muted">Aucune facture.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}
