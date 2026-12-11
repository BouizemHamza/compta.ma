import { ChangeEvent, FormEvent, useState } from "react";
import { api, uploadFile } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field } from "../components/common";
import ReportView from "../components/ReportView";
import { sumCents } from "../lib/lettering";
import { apiToCents, formatCents } from "../lib/money";
import { useFetch } from "../lib/useFetch";
import type { BankConfig, BankLedgerLine, BankProposal, StmtLine, StmtPreview } from "../types";

const fd = (iso: string) => iso.split("-").reverse().join("/");
const today = () => new Date().toISOString().slice(0, 10);
const MAP_FIELDS: [string, string][] = [["date", "Colonne date"], ["label", "Colonne libellé"], ["reference", "Colonne référence"],
  ["debit", "Colonne débit (sorties)"], ["credit", "Colonne crédit (entrées)"], ["amount", "OU colonne montant signé"], ["date_format", "Format de date"]];

export default function Rapprochement() {
  const { company, can } = useApp();
  const base = `/companies/${company?.id}/bank`;
  const [cid, setCid] = useState("");
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const configs = useFetch(() => (company ? api<BankConfig[]>(`${base}/configs/`) : Promise.resolve([])), [company?.id]);
  const cfg = configs.data?.find((c) => c.id === cid) ?? configs.data?.[0] ?? null;
  const say = (kind: "ok" | "error", text: string) => setMsg({ kind, text });

  return (
    <div>
      <h2>Rapprochement bancaire</h2>
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
      <div className="toolbar">
        {(configs.data?.length ?? 0) > 0 && (
          <label>Compte bancaire
            <select value={cfg?.id ?? ""} onChange={(e) => setCid(e.target.value)} data-testid="bk-config">
              {configs.data!.map((c) => <option key={c.id} value={c.id}>{c.bank_name} — {c.account}</option>)}
            </select>
          </label>
        )}
      </div>
      {configs.error && <Banner kind="error">{configs.error}</Banner>}
      {can("manage_master_data") && <ConfigForm base={base} cfg={cfg} onSaved={(c) => { setCid(c.id); configs.reload(); say("ok", "Configuration enregistrée."); }} onError={(t) => say("error", t)} />}
      {!cfg && !configs.loading && <p className="muted">Aucun compte bancaire configuré.</p>}
      {cfg && <Workspace key={cfg.id} base={base} cfg={cfg} say={say} />}
    </div>
  );
}

function ConfigForm({ base, cfg, onSaved, onError }: { base: string; cfg: BankConfig | null; onSaved: (c: BankConfig) => void; onError: (t: string) => void }) {
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ bank_name: "", account: "5141", journal: "BQ1", mapping: {} as Record<string, string> });
  const edit = !!cfg;
  function start() {
    setF(cfg ? { bank_name: cfg.bank_name, account: cfg.account, journal: cfg.journal, mapping: { ...cfg.column_mapping } }
              : { bank_name: "", account: "5141", journal: "BQ1", mapping: { date_format: "%d/%m/%Y" } });
    setOpen(true);
  }
  async function save(e: FormEvent) {
    e.preventDefault();
    try {
      const body = { bank_name: f.bank_name, journal: f.journal, column_mapping: f.mapping, ...(edit ? {} : { account: f.account }) };
      onSaved(await api<BankConfig>(edit ? `${base}/configs/${cfg!.id}/` : `${base}/configs/`, { method: edit ? "PUT" : "POST", body }));
      setOpen(false);
    } catch (err) { onError((err as Error).message); }
  }
  if (!open) return <div className="toolbar"><button onClick={start} data-testid="bk-config-edit">{edit ? "Modifier la configuration" : "Configurer un compte bancaire"}</button></div>;
  return (
    <form className="card form-grid" onSubmit={save}>
      <Field label="Banque"><input aria-label="Nom de la banque" value={f.bank_name} onChange={(e) => setF({ ...f, bank_name: e.target.value })} /></Field>
      <Field label="Compte (classe 5)"><input aria-label="Compte bancaire" value={f.account} disabled={edit} onChange={(e) => setF({ ...f, account: e.target.value })} /></Field>
      <Field label="Journal de banque"><input aria-label="Journal de banque" value={f.journal} onChange={(e) => setF({ ...f, journal: e.target.value })} /></Field>
      <p className="muted small" style={{ gridColumn: "1/-1" }}>Les banques n'utilisent pas toutes les mêmes colonnes : indiquez le nom exact des en-têtes de votre relevé (débit + crédit, ou un montant signé).</p>
      {MAP_FIELDS.map(([k, label]) => (
        <Field key={k} label={label}><input aria-label={label} value={f.mapping[k] ?? ""} onChange={(e) => setF({ ...f, mapping: { ...f.mapping, [k]: e.target.value } })} /></Field>
      ))}
      <div className="toolbar"><button className="primary">Enregistrer</button><button type="button" onClick={() => setOpen(false)}>Annuler</button></div>
    </form>
  );
}

function Workspace({ base, cfg, say }: { base: string; cfg: BankConfig; say: (k: "ok" | "error", t: string) => void }) {
  const { company, can } = useApp();
  const cb = `${base}/configs/${cfg.id}`;
  const [tab, setTab] = useState<"pointage" | "import" | "etat">("pointage");
  const stmt = useFetch(() => api<{ results: StmtLine[] }>(`${cb}/statement-lines/?status=unmatched`), [cfg.id]);
  const book = useFetch(() => api<{ results: BankLedgerLine[] }>(`${cb}/ledger-lines/`), [cfg.id]);
  const props = useFetch(() => api<BankProposal[]>(`${cb}/proposals/`), [cfg.id]);
  const reload = () => { stmt.reload(); book.reload(); props.reload(); };
  return (
    <div>
      <div className="tabs">
        {([["pointage", "Pointage"], ["import", "Importer un relevé"], ["etat", "État de rapprochement"]] as const).map(([k, l]) => (
          <button key={k} className={tab === k ? "active" : ""} onClick={() => setTab(k)} data-testid={`bk-tab-${k}`}>{l}</button>
        ))}
      </div>
      {tab === "import" && <ImportStatement cb={cb} say={say} onDone={() => { reload(); setTab("pointage"); }} canWrite={can("write")} />}
      {tab === "pointage" && <Matching cb={cb} base={base} stmt={stmt.data?.results ?? []} book={book.data?.results ?? []} props={props.data ?? []} say={say} reload={reload} canWrite={can("write")} />}
      {tab === "etat" && <StateReport cb={cb} companyId={company?.id ?? ""} />}
    </div>
  );
}

function ImportStatement({ cb, say, onDone, canWrite }: { cb: string; say: (k: "ok" | "error", t: string) => void; onDone: () => void; canWrite: boolean }) {
  const [file, setFile] = useState<File | null>(null);
  const [prev, setPrev] = useState<StmtPreview | null>(null);
  const [opening, setOpening] = useState("");
  const [closing, setClosing] = useState("");
  const [key, setKey] = useState(0);
  const [busy, setBusy] = useState(false);
  async function choose(e: ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0] ?? null;
    setFile(f); setPrev(null);
    if (!f) return;
    setBusy(true);
    try { setPrev(await uploadFile<StmtPreview>(`${cb}/import/preview/`, f)); } catch (err) { say("error", (err as Error).message); } finally { setBusy(false); }
  }
  async function apply() {
    if (!file) return;
    setBusy(true);
    try {
      const r = await uploadFile<{ summary: { new: number; duplicate: number }; statement_id: string | null }>(`${cb}/import/`, file, { opening_balance: opening, closing_balance: closing });
      say("ok", r.statement_id ? `${r.summary.new} ligne(s) importée(s), ${r.summary.duplicate} doublon(s) ignoré(s).` : "Rien de nouveau : toutes les lignes étaient déjà importées.");
      setFile(null); setPrev(null); setKey((k) => k + 1); onDone();
    } catch (err) { say("error", (err as Error).message); } finally { setBusy(false); }
  }
  const s = prev?.summary;
  return (
    <div className="card wizard">
      <p className="muted small">Fichier .csv ou .xlsx du relevé. Les lignes déjà importées sont reconnues (date + montant + libellé + référence) et ignorées.</p>
      <div className="toolbar">
        <input key={key} type="file" aria-label="Relevé bancaire" accept=".csv,.txt,.xlsx" onChange={choose} disabled={!canWrite} />
        <label>Solde initial du relevé<input aria-label="Solde initial" value={opening} onChange={(e) => setOpening(e.target.value)} size={12} /></label>
        <label>Solde final du relevé<input aria-label="Solde final" value={closing} onChange={(e) => setClosing(e.target.value)} size={12} /></label>
      </div>
      {busy && <p className="muted">Traitement…</p>}
      {prev && s && (
        <>
          <p data-testid="bk-import-summary"><b>{s.new}</b> nouvelle(s) · <b>{s.duplicate}</b> doublon(s) · <b className={s.error ? "neg" : ""}>{s.error}</b> erreur(s)</p>
          <div className="scroll"><table className="grid"><thead><tr><th>Ligne</th><th>Date</th><th>Libellé</th><th>Réf.</th><th className="num">Montant</th><th>Action</th><th>Détail</th></tr></thead>
            <tbody>{prev.rows.filter((r) => r.action !== "duplicate").slice(0, 200).map((r) => (
              <tr key={r.line} className={r.action === "error" ? "row-error" : ""}><td>{r.line}</td><td>{r.date ? fd(r.date) : ""}</td><td>{r.label}</td><td>{r.reference}</td>
                <td className="num">{r.amount ? formatCents(apiToCents(r.amount)) : ""}</td><td>{r.action === "new" ? "Nouvelle" : "Erreur"}</td><td>{r.message}</td></tr>))}</tbody></table></div>
          <button className="primary" disabled={busy || s.error > 0 || s.new === 0} onClick={apply} data-testid="bk-import-apply">Importer</button>
          {s.error > 0 && <span className="neg small"> Corrigez le fichier : rien n'est importé tant qu'il reste des erreurs.</span>}
        </>
      )}
    </div>
  );
}

function Matching({ cb, base, stmt, book, props, say, reload, canWrite }: {
  cb: string; base: string; stmt: StmtLine[]; book: BankLedgerLine[]; props: BankProposal[]; say: (k: "ok" | "error", t: string) => void; reload: () => void; canWrite: boolean;
}) {
  const [ss, setSs] = useState<Set<string>>(new Set());
  const [bs, setBs] = useState<Set<string>>(new Set());
  const tog = (set: Set<string>, id: string, fn: (s: Set<string>) => void) => { const n = new Set(set); if (n.has(id)) n.delete(id); else n.add(id); fn(n); };
  const a = sumCents(stmt.filter((s) => ss.has(s.id)).map((s) => s.amount));
  const b = sumCents(book.filter((l) => bs.has(l.id)).map((l) => l.net));
  const ok = ss.size > 0 && bs.size > 0 && a === b;

  async function pair(sIds: string[], lIds: string[]) {
    try { await api(`${cb}/reconcile/`, { method: "POST", body: { statement_line_ids: sIds, entry_line_ids: lIds } }); setSs(new Set()); setBs(new Set()); reload(); say("ok", "Pointage enregistré."); }
    catch (e) { say("error", (e as Error).message); }
  }
  async function createEntry(s: StmtLine) {
    const account = window.prompt("Compte de contrepartie (ex. 6147 frais bancaires) :");
    if (!account) return;
    try {
      await api(`${base}/statement-lines/${s.id}/create-entry/`, { method: "POST", body: { account: account.trim() } });
      say("ok", "Écriture créée en brouillon : validez-la dans « Écritures », elle sera ensuite proposée au pointage.");
      reload();
    } catch (e) { say("error", (e as Error).message); }
  }
  return (
    <div>
      {props.length > 0 && (
        <div className="card" data-testid="bk-proposals">
          <h3>Propositions ({props.length})</h3>
          {props.map((p) => (
            <div key={p.statement_line.id} className="toolbar proposal">
              <span>{fd(p.statement_line.date)} {p.statement_line.label}</span><b>{formatCents(apiToCents(p.statement_line.amount))}</b>
              <span>↔ {fd(p.lines[0].date)} {p.lines[0].piece || p.lines[0].label}</span><span className="small muted">{p.reasons.join(", ")}</span>
              {canWrite && <button onClick={() => pair([p.statement_line.id], p.lines.map((l) => l.id))}>Pointer</button>}
            </div>
          ))}
        </div>
      )}
      <div className="two-cols">
        <div>
          <h3>Relevé non pointé ({stmt.length})</h3>
          <table className="grid" data-testid="bk-stmt"><thead><tr><th></th><th>Date</th><th>Libellé</th><th>Réf.</th><th className="num">Montant</th><th></th></tr></thead>
            <tbody>{stmt.map((s) => (
              <tr key={s.id}><td><input type="checkbox" aria-label={`Relevé ${s.label}`} checked={ss.has(s.id)} disabled={!canWrite} onChange={() => tog(ss, s.id, setSs)} /></td>
                <td>{fd(s.date)}</td><td>{s.label}</td><td>{s.reference}</td><td className="num">{formatCents(apiToCents(s.amount))}</td>
                <td>{s.entry_id ? <span className="small muted">brouillon créé</span> : canWrite && <button className="link" onClick={() => createEntry(s)}>Créer l'écriture</button>}</td></tr>))}
              {!stmt.length && <tr><td colSpan={6} className="muted">Rien à pointer.</td></tr>}</tbody></table>
        </div>
        <div>
          <h3>Comptabilité non pointée ({book.length})</h3>
          <table className="grid" data-testid="bk-book"><thead><tr><th></th><th>Date</th><th>Pièce</th><th>Libellé</th><th className="num">Montant</th></tr></thead>
            <tbody>{book.map((l) => (
              <tr key={l.id}><td><input type="checkbox" aria-label={`Écriture ${l.piece || l.label}`} checked={bs.has(l.id)} disabled={!canWrite} onChange={() => tog(bs, l.id, setBs)} /></td>
                <td>{fd(l.date)}</td><td>{l.piece}</td><td>{l.label}</td><td className="num">{formatCents(apiToCents(l.net))}</td></tr>))}
              {!book.length && <tr><td colSpan={5} className="muted">Rien à pointer.</td></tr>}</tbody></table>
        </div>
      </div>
      <div className="card" data-testid="bk-summary">
        Relevé sélectionné : <b>{formatCents(a)}</b> · Comptabilité sélectionnée : <b>{formatCents(b)}</b> · <b className={a === b ? "" : "neg"}>Écart {formatCents(a - b)}</b>
        {" "}<button className="primary" disabled={!ok || !canWrite} onClick={() => pair([...ss], [...bs])} data-testid="bk-pair">Pointer la sélection</button>
      </div>
    </div>
  );
}

function StateReport({ cb, companyId }: { cb: string; companyId: string }) {
  const [asOf, setAsOf] = useState(today());
  const [bal, setBal] = useState("");
  const path = cb.replace(`/companies/${companyId}/`, "") + "/report";
  return (
    <div>
      <ReportView absolute path={path} params={{ as_of: asOf, statement_balance: bal }} ready={!!asOf}>
        <label>Arrêté au<input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} data-testid="bk-asof" /></label>
        <label>Solde du relevé (optionnel)<input value={bal} onChange={(e) => setBal(e.target.value)} size={14} placeholder="dernier relevé importé" /></label>
      </ReportView>
    </div>
  );
}
