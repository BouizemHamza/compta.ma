import { FormEvent, useState } from "react";
import { api, qs } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field } from "../components/common";
import { formatCents, parseAmount, centsToApi } from "../lib/money";
import { cents } from "../lib/statements";
import { useFetch } from "../lib/useFetch";

interface Item { id: string; kind: "REINTEGRATION" | "DEDUCTION"; label: string; amount: string; note: string }
interface Summary { accounting_result: string; reintegrations: string; deductions: string; fiscal_result: string; is_deficit: boolean; locked: boolean; items: Item[] }

const fm = (v: string) => formatCents(cents(v) ?? 0);

export default function ResultatFiscal() {
  const { company, fiscalYear, can } = useApp();
  const write = can("write");
  const base = `/companies/${company?.id}/statements`;
  const q = qs({ fiscal_year: fiscalYear?.id });
  const { data, error, reload } = useFetch(() => (company && fiscalYear ? api<Summary>(`${base}/fiscal-result/${q}`) : Promise.resolve(null)), [company?.id, fiscalYear?.id]);
  const [f, setF] = useState({ kind: "REINTEGRATION", label: "", amount: "", note: "" });
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  async function add(e: FormEvent) {
    e.preventDefault();
    const c = parseAmount(f.amount);
    if (c === null || c <= 0) { setMsg({ kind: "error", text: "Montant invalide (strictement positif)." }); return; }
    try {
      await api(`${base}/fiscal-result/${q}`, { method: "POST", body: { ...f, amount: centsToApi(c) } });
      setF({ ...f, label: "", amount: "", note: "" }); setMsg({ kind: "ok", text: "Ligne enregistrée." }); reload();
    } catch (err) { setMsg({ kind: "error", text: (err as Error).message }); }
  }
  async function del(id: string) {
    try { await api(`${base}/fiscal-result/items/${id}/`, { method: "DELETE" }); reload(); }
    catch (err) { setMsg({ kind: "error", text: (err as Error).message }); }
  }
  async function simplIs() {
    try { await api(`${base}/simpl-is/export/${q}`, { method: "POST", body: {} }); }
    catch (err) { setMsg({ kind: "error", text: (err as Error).message }); }
  }

  return (
    <div>
      <h2>Résultat fiscal</h2>
      <p className="muted small">Passage du résultat comptable au résultat fiscal : réintégrations et déductions saisies par l'expert. Le traitement fiscal de chaque ligne et le report déficitaire restent de sa décision.</p>
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
      {error && <div className="error">{error}</div>}
      {data && (
        <>
          {data.locked && <div className="info">Exercice verrouillé : consultation seule.</div>}
          <div className="toolbar">
            <a className="btn" href={`/api${base}/fiscal-result/report/${qs({ fiscal_year: fiscalYear?.id, format: "pdf" })}`}>PDF</a>
            <a className="btn" href={`/api${base}/fiscal-result/report/${qs({ fiscal_year: fiscalYear?.id, format: "xlsx" })}`}>Excel</a>
            <a className="btn" href={`/api${base}/fiscal-result/report/${qs({ fiscal_year: fiscalYear?.id, format: "csv" })}`}>CSV</a>
            {can("validate") && <button onClick={simplIs} data-testid="simplis">Export Simpl-IS</button>}
          </div>
          <table className="grid" data-testid="fr-table">
            <thead><tr><th>Nature</th><th>Libellé</th><th>Note</th><th className="num">Montant</th><th></th></tr></thead>
            <tbody>
              <tr><td>Résultat comptable</td><td>Résultat du grand livre (avant écritures de clôture)</td><td></td><td className="num" data-testid="fr-acc">{fm(data.accounting_result)}</td><td></td></tr>
              {data.items.map((i) => (
                <tr key={i.id}>
                  <td>{i.kind === "REINTEGRATION" ? "Réintégration (+)" : "Déduction (−)"}</td><td>{i.label}</td><td className="muted small">{i.note}</td>
                  <td className="num">{fm(i.amount)}</td>
                  <td>{write && !data.locked && <button onClick={() => del(i.id)} title="Supprimer">✕</button>}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr><th colSpan={3}>Total réintégrations / déductions</th><th className="num">{fm(data.reintegrations)} / {fm(data.deductions)}</th><th></th></tr>
              <tr><th colSpan={3}>{data.is_deficit ? "Déficit fiscal" : "Bénéfice fiscal"}</th><th className="num" data-testid="fr-result">{fm(data.fiscal_result)}</th><th></th></tr>
            </tfoot>
          </table>
          {write && !data.locked && (
            <form className="toolbar card" onSubmit={add}>
              <Field label="Nature"><select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })} data-testid="fr-kind">
                <option value="REINTEGRATION">Réintégration</option><option value="DEDUCTION">Déduction</option></select></Field>
              <Field label="Libellé"><input value={f.label} onChange={(e) => setF({ ...f, label: e.target.value })} required data-testid="fr-label" /></Field>
              <Field label="Montant"><input value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} size={12} required data-testid="fr-amount" /></Field>
              <Field label="Note"><input value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} size={24} /></Field>
              <button className="primary" data-testid="fr-add">Ajouter</button>
            </form>
          )}
        </>
      )}
    </div>
  );
}
