import { FormEvent, useState } from "react";
import { api, qs } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field, ImportWizard, Pager } from "../components/common";
import { useFetch } from "../lib/useFetch";
import type { Page, TierRow } from "../types";

interface Form { id?: string; kind: string; name: string; ice: string; identifiant_fiscal: string; payment_term_days: string; account_code: string; account?: string }
const blank: Form = { kind: "CLIENT", name: "", ice: "", identifiant_fiscal: "", payment_term_days: "60", account_code: "" };

export default function Tiers() {
  const { company, can } = useApp();
  const write = can("write");
  const [kind, setKind] = useState("");
  const [q, setQ] = useState("");
  const [active, setActive] = useState("1");
  const [page, setPage] = useState(1);
  const [form, setForm] = useState<Form | null>(null);
  const [importing, setImporting] = useState(false);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const base = `/companies/${company?.id}/third-parties`;
  const list = useFetch(() => (company ? api<Page<TierRow>>(`${base}/manage/` + qs({ kind, q, active, page })) : Promise.resolve(null)), [company?.id, kind, q, active, page]);
  const filt = (fn: (v: string) => void) => (e: { target: { value: string } }) => { fn(e.target.value); setPage(1); };

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!form) return;
    setMsg(null);
    const body = { ...form, payment_term_days: Number(form.payment_term_days) };
    try {
      if (form.id) await api(`${base}/${form.id}/`, { method: "PUT", body });
      else { const t = await api<TierRow>(`${base}/manage/`, { method: "POST", body }); setMsg({ kind: "ok", text: `Tiers créé — compte ${t.account_code}.` }); }
      if (form.id) setMsg({ kind: "ok", text: "Tiers modifié." });
      setForm(null); list.reload();
    } catch (err) { setMsg({ kind: "error", text: (err as Error).message }); }
  }
  async function toggle(t: TierRow) {
    try { await api(`${base}/${t.id}/`, { method: "PUT", body: { is_active: !t.is_active } }); list.reload(); } catch (err) { setMsg({ kind: "error", text: (err as Error).message }); }
  }
  const d = list.data;
  return (
    <div>
      <h2>Tiers (clients et fournisseurs)</h2>
      <div className="toolbar">
        <label>Recherche<input value={q} onChange={filt(setQ)} placeholder="nom, ICE ou compte" /></label>
        <label>Type<select value={kind} onChange={filt(setKind)}><option value="">Tous</option><option value="CLIENT">Clients</option><option value="FOURNISSEUR">Fournisseurs</option></select></label>
        <label>Statut<select value={active} onChange={filt(setActive)}><option value="1">Actifs</option><option value="0">Inactifs</option><option value="">Tous</option></select></label>
        {write && <button className="primary" onClick={() => { setForm({ ...blank }); setMsg(null); }}>Nouveau tiers</button>}
        {write && <button onClick={() => setImporting(true)}>Importer…</button>}
      </div>
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
      {importing && (
        <ImportWizard title="Importer des tiers" basePath={`${base}/import`} onClose={() => setImporting(false)} onDone={() => list.reload()}
          hint="Fichier .csv ou .xlsx avec les colonnes : type (client / fournisseur), nom, ice (15 chiffres, facultatif), delai (jours, facultatif). Le compte auxiliaire est créé automatiquement. Les tiers déjà présents sont ignorés."
          describe={(r) => `${r.kind ?? "?"} — ${r.name}`} />
      )}
      {form && (
        <form className="card form-grid" onSubmit={save}>
          <Field label="Type"><select aria-label="Type de tiers" value={form.kind} disabled={!!form.id} onChange={(e) => setForm({ ...form, kind: e.target.value })}><option value="CLIENT">Client</option><option value="FOURNISSEUR">Fournisseur</option></select></Field>
          <Field label="Nom / raison sociale"><input aria-label="Nom du tiers" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required /></Field>
          <Field label="ICE" hint="15 chiffres"><input aria-label="ICE du tiers" value={form.ice} onChange={(e) => setForm({ ...form, ice: e.target.value })} /></Field>
          <Field label="Identifiant fiscal"><input value={form.identifiant_fiscal} onChange={(e) => setForm({ ...form, identifiant_fiscal: e.target.value })} /></Field>
          <Field label="Délai de paiement (jours)"><input type="number" min={0} max={999} value={form.payment_term_days} onChange={(e) => setForm({ ...form, payment_term_days: e.target.value })} /></Field>
          {!form.id && <Field label="Compte auxiliaire" hint="Vide = créé automatiquement"><input aria-label="Compte auxiliaire" value={form.account_code} onChange={(e) => setForm({ ...form, account_code: e.target.value })} /></Field>}
          <div className="toolbar"><button className="primary">Enregistrer</button><button type="button" onClick={() => setForm(null)}>Annuler</button></div>
        </form>
      )}
      {list.error && <Banner kind="error">{list.error}</Banner>}
      {d && (
        <>
          <table className="grid" data-testid="tiers">
            <thead><tr><th>Compte</th><th>Nom</th><th>Type</th><th>ICE</th><th>IF</th><th className="num">Délai (j)</th><th>Statut</th><th></th></tr></thead>
            <tbody>
              {d.results.map((t) => (
                <tr key={t.id} className={t.is_active ? "" : "inactive"}>
                  <td><b>{t.account_code}</b></td><td>{t.name}</td><td>{t.kind === "CLIENT" ? "Client" : "Fournisseur"}</td><td>{t.ice}</td><td>{t.identifiant_fiscal}</td><td className="num">{t.payment_term_days}</td><td>{t.is_active ? "Actif" : "Inactif"}</td>
                  <td className="actions">{write && <>
                    <button onClick={() => { setForm({ id: t.id, kind: t.kind, name: t.name, ice: t.ice, identifiant_fiscal: t.identifiant_fiscal, payment_term_days: String(t.payment_term_days), account_code: t.account_code }); setMsg(null); }}>Modifier</button>
                    <button onClick={() => toggle(t)}>{t.is_active ? "Désactiver" : "Réactiver"}</button></>}</td>
                </tr>
              ))}
              {!d.results.length && <tr><td colSpan={8} className="muted">Aucun tiers.</td></tr>}
            </tbody>
          </table>
          <Pager page={d.page} pages={d.pages} count={d.count} onPage={setPage} />
        </>
      )}
    </div>
  );
}
