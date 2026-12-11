import { useMemo, useState } from "react";
import { api, qs } from "../api";
import { useApp } from "../AppContext";
import { Banner, Pager } from "../components/common";
import { letterVerdict, selectionTotals } from "../lib/lettering";
import { apiToCents, formatCents } from "../lib/money";
import { useFetch } from "../lib/useFetch";
import type { LedgerSettingsDto, LetterAccount, LetterLines, LetterProposal } from "../types";

const fd = (iso: string) => iso.split("-").reverse().join("/");
const fm = (v: string) => (apiToCents(v) === 0 ? "" : formatCents(apiToCents(v)));
const KIND: Record<string, string> = { REFERENCE: "Même référence", AMOUNT: "Même montant", TOLERANCE: "Dans la tolérance" };

export default function Lettrage() {
  const { company, can } = useApp();
  const base = `/companies/${company?.id}/lettering`;
  const [account, setAccount] = useState("");
  const [status, setStatus] = useState("unlettered");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [sel, setSel] = useState<Set<string>>(new Set());
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [props, setProps] = useState<LetterProposal[] | null>(null);
  const [busy, setBusy] = useState(false);

  const accounts = useFetch(() => (company ? api<LetterAccount[]>(`${base}/accounts/`) : Promise.resolve([])), [company?.id]);
  const settings = useFetch(() => (company ? api<LedgerSettingsDto>(`/companies/${company.id}/settings/ledger/`) : Promise.resolve(null)), [company?.id]);
  const list = useFetch(
    () => (company && account ? api<LetterLines>(`${base}/lines/` + qs({ account, status, q, page })) : Promise.resolve(null)),
    [company?.id, account, status, q, page]);

  const tolCents = settings.data ? apiToCents(settings.data.lettering_tolerance) : 0;
  const rows = list.data?.results ?? [];
  const chosen = useMemo(() => rows.filter((r) => sel.has(r.id)), [rows, sel]);
  const tot = selectionTotals(chosen);
  const verdict = letterVerdict(chosen.length, tot.diff, tolCents);
  const crossYear = new Set(chosen.map((l) => l.fiscal_year_id)).size > 1;

  function reset() { setSel(new Set()); setProps(null); }
  const toggle = (id: string) => setSel((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  async function doLetter(ids: string[], cross: boolean, withEntry: boolean) {
    if (cross && !window.confirm("Ce lettrage couvre plusieurs exercices. Les à-nouveaux porteront les lignes non lettrées de chaque exercice. Confirmer ?")) return;
    if (withEntry && !window.confirm("L'écart sera comptabilisé automatiquement en gain/perte de lettrage. Confirmer ?")) return;
    setBusy(true); setMsg(null);
    try {
      const r = await api<{ code: string; lines: number; tolerance_entry: boolean }>(`${base}/letter/`, { method: "POST", body: { line_ids: ids, allow_cross_year: cross, use_tolerance: true } });
      setMsg({ kind: "ok", text: `Lettrage ${r.code} : ${r.lines} lignes${r.tolerance_entry ? " (écriture d'écart créée)" : ""}.` });
      reset(); list.reload(); accounts.reload(); if (props) loadProposals(true);
    } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); } finally { setBusy(false); }
  }
  async function unletter(lineId: string) {
    if (!window.confirm("Délettrer ce groupe ?")) return;
    setMsg(null);
    try {
      const r = await api<{ lines: number; tolerance_entries: string[] }>(`${base}/unletter/`, { method: "POST", body: { line_id: lineId } });
      setMsg({ kind: "ok", text: `Délettrage effectué (${r.lines} lignes).` + (r.tolerance_entries.length ? ` L'écriture d'écart n° ${r.tolerance_entries.join(", ")} reste en comptabilité : contre-passez-la si besoin.` : "") });
      reset(); list.reload(); accounts.reload();
    } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); }
  }
  async function loadProposals(keepMessage = false) {
    if (!keepMessage) setMsg(null);
    try { setProps((await api<{ proposals: LetterProposal[] }>(`${base}/proposals/` + qs({ account }))).proposals); }
    catch (e) { setMsg({ kind: "error", text: (e as Error).message }); }
  }

  return (
    <div>
      <h2>Lettrage</h2>
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
      <div className="toolbar">
        <label>Compte
          <select value={account} onChange={(e) => { setAccount(e.target.value); setPage(1); reset(); }} data-testid="lt-account">
            <option value="">— choisir —</option>
            {(accounts.data ?? []).map((a) => <option key={a.code} value={a.code}>{a.code} {a.label} ({a.open} ouvertes)</option>)}
          </select>
        </label>
        <label>Lignes
          <select value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); reset(); }} data-testid="lt-status">
            <option value="unlettered">Non lettrées</option><option value="lettered">Lettrées</option><option value="all">Toutes</option>
          </select>
        </label>
        <label>Recherche<input value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} placeholder="pièce, libellé, tiers" /></label>
        {account && can("write") && <button onClick={() => loadProposals()} data-testid="lt-propose">Proposer des lettrages</button>}
      </div>
      {tolCents > 0 && <p className="muted small">Tolérance active : {formatCents(tolCents)} MAD (l'écart est passé en gain/perte de lettrage ; droit de validation requis).</p>}
      {!account && <p className="muted">Choisissez un compte lettrable (clients, fournisseurs…).</p>}

      {props && (
        <div className="card" data-testid="lt-proposals">
          <h3>Propositions ({props.length})</h3>
          <p className="muted small">Rien n'est lettré automatiquement : vérifiez puis appliquez.</p>
          {!props.length && <p className="muted">Aucune proposition.</p>}
          {props.map((p, i) => (
            <div key={i} className="toolbar proposal">
              <b>{KIND[p.kind]}</b>
              <span>{p.third_party || p.account}</span>
              <span className="small muted">{p.lines.map((l) => `${fd(l.date)} ${l.piece || l.label}`).join(" ↔ ")}</span>
              <span>Débit {formatCents(apiToCents(p.debit))} / Crédit {formatCents(apiToCents(p.credit))}{apiToCents(p.diff) !== 0 && <b> · écart {formatCents(apiToCents(p.diff))}</b>}</span>
              {p.cross_year && <span className="neg small">plusieurs exercices</span>}
              <button disabled={busy} onClick={() => doLetter(p.line_ids, p.cross_year, apiToCents(p.diff) !== 0)}>Appliquer</button>
            </div>
          ))}
        </div>
      )}

      {list.error && <Banner kind="error">{list.error}</Banner>}
      {list.data && (
        <>
          <table className="grid" data-testid="lt-lines">
            <thead><tr><th></th><th>Date</th><th>Jnl</th><th>N°</th><th>Pièce</th><th>Tiers</th><th>Libellé</th><th>Échéance</th><th className="num">Débit</th><th className="num">Crédit</th><th>Lettre</th></tr></thead>
            <tbody>
              {rows.map((l) => (
                <tr key={l.id} className={sel.has(l.id) ? "selected" : ""}>
                  <td><input type="checkbox" aria-label={`Sélectionner ${l.piece || l.label}`} checked={sel.has(l.id)} disabled={!!l.lettering_id || !can("write")} onChange={() => toggle(l.id)} /></td>
                  <td>{fd(l.date)}</td><td>{l.journal}</td><td>{l.number ?? "—"}</td><td>{l.piece}</td><td>{l.third_party}</td><td>{l.label}</td>
                  <td>{l.due_date ? fd(l.due_date) : ""}</td><td className="num">{fm(l.debit)}</td><td className="num">{fm(l.credit)}</td>
                  <td>{l.lettering ? <>{l.lettering} {can("validate") && <button className="link" onClick={() => unletter(l.id)}>Délettrer</button>}</> : ""}</td>
                </tr>
              ))}
              {!rows.length && <tr><td colSpan={11} className="muted">Aucune ligne.</td></tr>}
            </tbody>
          </table>
          {list.data.pages > 1 && <Pager page={list.data.page} pages={list.data.pages} count={list.data.count} onPage={setPage} />}
          <div className="card" data-testid="lt-summary">
            <b>Solde des lignes non lettrées : {formatCents(apiToCents(list.data.open_balance))}</b>
            <div>Sélection : {chosen.length} ligne(s) · Débit {formatCents(tot.debit)} · Crédit {formatCents(tot.credit)} · <b data-testid="lt-diff" className={tot.diff === 0 ? "" : "neg"}>Écart {formatCents(tot.diff)}</b></div>
            {chosen.length > 0 && !verdict.ok && <div className="muted small">{verdict.reason}</div>}
            {verdict.withEntry && <div className="small">Écart dans la tolérance : une écriture d'écart sera créée.</div>}
            <button className="primary" data-testid="lt-letter" disabled={!verdict.ok || busy || !can("write")} onClick={() => doLetter(chosen.map((l) => l.id), crossYear, verdict.withEntry)}>Lettrer la sélection</button>
          </div>
        </>
      )}
    </div>
  );
}
