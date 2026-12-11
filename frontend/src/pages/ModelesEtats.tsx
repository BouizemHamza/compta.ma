import { ChangeEvent, FormEvent, useEffect, useState } from "react";
import { api, uploadFile } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field } from "../components/common";
import { emptyLine, lineProblems, toPayload, type EditLine } from "../lib/statements";
import { useFetch } from "../lib/useFetch";

interface TplSummary { id: string; kind: string; accounting_model: string; name: string; version: string; valid_from: string; valid_to: string | null; is_placeholder: boolean; source_note: string; lines_count: number }
interface TplDetail extends TplSummary { lines: { code: string; label: string; order: number; parent: string; side: string; role: string; formula: string }[] }

const KINDS = ["BILAN", "CPC", "ESG", "TFR", "FINANCEMENT", "ETIC"];

export default function ModelesEtats() {
  const { company, can } = useApp();
  const manage = can("manage_master_data");
  const base = `/companies/${company?.id}/statements`;
  const list = useFetch(() => (company ? api<TplSummary[]>(`${base}/templates/`) : Promise.resolve([])), [company?.id]);
  const [sel, setSel] = useState("");
  const detail = useFetch(() => (company && sel ? api<TplDetail>(`${base}/templates/${sel}/`) : Promise.resolve(null)), [company?.id, sel]);
  const [lines, setLines] = useState<EditLine[]>([]);
  const [meta, setMeta] = useState({ name: "", version: "", valid_from: "", valid_to: "", source_note: "" });
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [nw, setNw] = useState({ kind: "BILAN", name: "", version: "", valid_from: "" });
  const [importMeta, setImportMeta] = useState({ kind: "BILAN", name: "", valid_from: "" });

  useEffect(() => {
    const d = detail.data;
    if (!d) return;
    setLines(d.lines.map((l) => ({ code: l.code, label: l.label, order: String(l.order), parent: l.parent, side: l.side, role: l.role, formula: l.formula })));
    setMeta({ name: d.name, version: d.version, valid_from: d.valid_from, valid_to: d.valid_to ?? "", source_note: d.source_note });
  }, [detail.data]);

  const problems = lineProblems(lines);
  const bad = Object.keys(problems).length > 0;
  const fail = (e: unknown) => setMsg({ kind: "error", text: (e as Error).message });
  const setLine = (i: number, patch: Partial<EditLine>) => setLines((ls) => ls.map((l, j) => (j === i ? { ...l, ...patch } : l)));

  async function saveAll(e: FormEvent) {
    e.preventDefault();
    try {
      await api(`${base}/templates/${sel}/`, { method: "PATCH", body: { name: meta.name, version: meta.version, valid_from: meta.valid_from, valid_to: meta.valid_to || null, source_note: meta.source_note } });
      await api(`${base}/templates/${sel}/lines/`, { method: "PUT", body: { lines: toPayload(lines) } });
      setMsg({ kind: "ok", text: "Modèle enregistré." });
      list.reload(); detail.reload();
    } catch (err) { fail(err); }
  }
  async function create(e: FormEvent) {
    e.preventDefault();
    try {
      const t = await api<TplDetail>(`${base}/templates/`, { method: "POST", body: { ...nw, valid_to: null, lines: [] } });
      setMsg({ kind: "ok", text: "Modèle créé." }); list.reload(); setSel(t.id);
    } catch (err) { fail(err); }
  }
  async function remove() {
    if (!window.confirm("Supprimer ce modèle et toutes ses lignes ?")) return;
    try { await api(`${base}/templates/${sel}/`, { method: "DELETE" }); setSel(""); setLines([]); setMsg({ kind: "ok", text: "Modèle supprimé." }); list.reload(); }
    catch (err) { fail(err); }
  }
  async function importFile(e: ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    try {
      const t = await uploadFile<TplDetail>(`${base}/templates/import/`, f, f.name.toLowerCase().endsWith(".csv") ? importMeta : {});
      setMsg({ kind: "ok", text: `Modèle importé : ${t.name}.` }); list.reload(); setSel(t.id);
    } catch (err) { fail(err); }
  }

  return (
    <div>
      <h2>Modèles d'états financiers</h2>
      <p className="muted small">
        Les modèles officiels (CGNC, liasse fiscale) n'ont pas été fournis : les tables sont vides tant que l'expert n'a pas importé le modèle officiel.
        Une formule combine des fonctions de compte — SOLDE_D(211-219), SOLDE_C(28), SOLDE(6, 7), MVT_D(61), MVT_C(7) —, des codes d'autres lignes, + - * / et des parenthèses.
      </p>
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
      {list.error && <div className="error">{list.error}</div>}
      <table className="grid" data-testid="tpl-list">
        <thead><tr><th>État</th><th>Modèle comptable</th><th>Nom</th><th>Version</th><th>Valide du</th><th>au</th><th>Lignes</th><th></th></tr></thead>
        <tbody>
          {(list.data ?? []).map((t) => (
            <tr key={t.id} className={t.id === sel ? "selected" : undefined}>
              <td>{t.kind}</td><td>{t.accounting_model}</td>
              <td>{t.name} {t.is_placeholder && <span className="badge PLACEHOLDER">FICTIF</span>}</td>
              <td>{t.version}</td><td>{t.valid_from}</td><td>{t.valid_to ?? "—"}</td><td className="num">{t.lines_count}</td>
              <td><button onClick={() => { setSel(t.id); setMsg(null); }} data-testid={`tpl-open-${t.kind}`}>Ouvrir</button></td>
            </tr>
          ))}
          {!list.data?.length && <tr><td colSpan={8} className="muted">Aucun modèle. Créez-en un ou importez un fichier fourni par l'expert.</td></tr>}
        </tbody>
      </table>

      {manage && (
        <div className="toolbar card">
          <form className="toolbar" onSubmit={create}>
            <Field label="État"><select value={nw.kind} onChange={(e) => setNw({ ...nw, kind: e.target.value })}>{KINDS.map((k) => <option key={k}>{k}</option>)}</select></Field>
            <Field label="Nom"><input value={nw.name} onChange={(e) => setNw({ ...nw, name: e.target.value })} required /></Field>
            <Field label="Version"><input value={nw.version} onChange={(e) => setNw({ ...nw, version: e.target.value })} size={8} /></Field>
            <Field label="Valide à partir du"><input type="date" value={nw.valid_from} onChange={(e) => setNw({ ...nw, valid_from: e.target.value })} required /></Field>
            <button className="primary" data-testid="tpl-create">Créer un modèle vide</button>
          </form>
          <div className="toolbar">
            <Field label="Importer (JSON, ou CSV + les 3 champs)">
              <input type="file" accept=".json,.csv" onChange={importFile} data-testid="tpl-import" />
            </Field>
            <Field label="CSV : état"><select value={importMeta.kind} onChange={(e) => setImportMeta({ ...importMeta, kind: e.target.value })}>{KINDS.map((k) => <option key={k}>{k}</option>)}</select></Field>
            <Field label="CSV : nom"><input value={importMeta.name} onChange={(e) => setImportMeta({ ...importMeta, name: e.target.value })} /></Field>
            <Field label="CSV : valide dès le"><input type="date" value={importMeta.valid_from} onChange={(e) => setImportMeta({ ...importMeta, valid_from: e.target.value })} /></Field>
          </div>
        </div>
      )}

      {sel && detail.data && (
        <form className="card" onSubmit={saveAll} data-testid="tpl-editor">
          <div className="card-title">
            <h3>{detail.data.kind} — {detail.data.name}</h3>
            <span>
              <a className="btn" href={`/api${base}/templates/${sel}/export/?format=json`} data-testid="tpl-export-json">Exporter JSON</a>{" "}
              <a className="btn" href={`/api${base}/templates/${sel}/export/?format=csv`}>Exporter CSV</a>
            </span>
          </div>
          <fieldset disabled={!manage} className="form-grid contents">
            <div className="toolbar">
              <Field label="Nom"><input value={meta.name} onChange={(e) => setMeta({ ...meta, name: e.target.value })} /></Field>
              <Field label="Version"><input value={meta.version} onChange={(e) => setMeta({ ...meta, version: e.target.value })} size={8} /></Field>
              <Field label="Valide du"><input type="date" value={meta.valid_from} onChange={(e) => setMeta({ ...meta, valid_from: e.target.value })} /></Field>
              <Field label="au (vide = sans fin)"><input type="date" value={meta.valid_to} onChange={(e) => setMeta({ ...meta, valid_to: e.target.value })} /></Field>
              <Field label="Source"><input value={meta.source_note} onChange={(e) => setMeta({ ...meta, source_note: e.target.value })} size={30} /></Field>
            </div>
            <table className="grid">
              <thead><tr><th>Code</th><th>Libellé</th><th>Ordre</th><th>Parent</th><th>Côté</th><th>Rôle</th><th>Formule</th><th></th></tr></thead>
              <tbody>
                {lines.map((l, i) => (
                  <tr key={i}>
                    <td><input value={l.code} size={10} onChange={(e) => setLine(i, { code: e.target.value.toUpperCase() })} data-testid={`ln-code-${i}`} /></td>
                    <td><input value={l.label} size={26} onChange={(e) => setLine(i, { label: e.target.value })} /></td>
                    <td><input value={l.order} size={4} onChange={(e) => setLine(i, { order: e.target.value })} /></td>
                    <td><input value={l.parent} size={8} onChange={(e) => setLine(i, { parent: e.target.value.toUpperCase() })} /></td>
                    <td><select value={l.side} onChange={(e) => setLine(i, { side: e.target.value })}><option value="">-</option><option value="ACTIF">Actif</option><option value="PASSIF">Passif</option></select></td>
                    <td><select value={l.role} onChange={(e) => setLine(i, { role: e.target.value })}>
                      <option value="">-</option><option value="TOTAL_ACTIF">Total actif</option><option value="TOTAL_PASSIF">Total passif</option><option value="RESULT">Résultat</option></select></td>
                    <td><input value={l.formula} size={44} onChange={(e) => setLine(i, { formula: e.target.value })} data-testid={`ln-formula-${i}`} />
                      {problems[i] && <div className="error-inline">{problems[i]}</div>}</td>
                    <td><button type="button" onClick={() => setLines((ls) => ls.filter((_, j) => j !== i))} title="Supprimer la ligne">✕</button></td>
                  </tr>
                ))}
                {!lines.length && <tr><td colSpan={8} className="muted">Aucune ligne.</td></tr>}
              </tbody>
            </table>
            {manage && (
              <div className="toolbar">
                <button type="button" onClick={() => setLines((ls) => [...ls, emptyLine((ls.length + 1) * 10)])} data-testid="ln-add">Ajouter une ligne</button>
                <button className="primary" disabled={bad} data-testid="tpl-save">Enregistrer</button>
                <button type="button" onClick={remove}>Supprimer le modèle</button>
              </div>
            )}
          </fieldset>
        </form>
      )}
      <p className="muted small">Pour voir le résultat : menu États financiers.</p>
    </div>
  );
}
