import { Fragment, useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api, qs } from "../api";
import { useApp } from "../AppContext";
import { apiToCents, formatCents } from "../lib/money";
import { useFetch } from "../lib/useFetch";
import type { EntryDto, EntryPage, Journal } from "../types";

const fm = (v: string) => formatCents(apiToCents(v));
const fd = (iso: string) => iso.split("-").reverse().join("/");

export default function Entries() {
  const { company, fiscalYear, can, t } = useApp();
  const nav = useNavigate();
  const [sp] = useSearchParams();
  const [journal, setJournal] = useState("");
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<string | null>(sp.get("open"));
  const [detail, setDetail] = useState<EntryDto | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [msg, setMsg] = useState("");
  const base = `/companies/${company?.id}`;

  const journals = useFetch(() => (company ? api<Journal[]>(`${base}/journals/`) : Promise.resolve([])), [company?.id]);
  const list = useFetch(
    () => (company && fiscalYear
      ? api<EntryPage>(`${base}/entries/` + qs({ fiscal_year: fiscalYear.id, journal, status, q, date_from: from, date_to: to, page }))
      : Promise.resolve(null)),
    [company?.id, fiscalYear?.id, journal, status, q, from, to, page]);

  const filt = (fn: (v: string) => void) => (e: { target: { value: string } }) => { fn(e.target.value); setPage(1); setSelected(new Set()); };

  async function toggle(e: EntryDto) {
    if (open === e.id) { setOpen(null); return; }
    setOpen(e.id); setDetail(null);
    try { setDetail(await api<EntryDto>(`${base}/entries/${e.id}/`)); } catch (err) { setMsg((err as Error).message); }
  }
  async function validateSelected() {
    setMsg("");
    const r = await api<{ results: { id: string; ok: boolean; number?: number; error?: string }[] }>(
      `${base}/entries/validate/`, { method: "POST", body: { ids: [...selected] } });
    const bad = r.results.filter((x) => !x.ok);
    setMsg(`${r.results.length - bad.length} validée(s)` + (bad.length ? `, ${bad.length} refusée(s) : ${bad[0].error}` : "."));
    setSelected(new Set()); list.reload();
  }
  async function remove(e: EntryDto) {
    if (!window.confirm("Supprimer ce brouillon ?")) return;
    try { await api(`${base}/entries/${e.id}/`, { method: "DELETE" }); list.reload(); } catch (err) { setMsg((err as Error).message); }
  }
  async function validateOne(e: EntryDto) {
    try { await api(`${base}/entries/${e.id}/validate/`, { method: "POST" }); setMsg("Écriture validée."); list.reload(); } catch (err) { setMsg((err as Error).message); }
  }

  // drill-down from the reports: ?open=<entry id> expands that entry (read-only for validated ones)
  const openId = sp.get("open");
  useEffect(() => {
    if (!openId || !company) return;
    setOpen(openId); setDetail(null);
    api<EntryDto>(`${base}/entries/${openId}/`).then(setDetail).catch((err) => setMsg((err as Error).message));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openId, company?.id]);

  const data = list.data;
  return (
    <div>
      <h2>{t("Écritures")}</h2>
      <div className="toolbar">
        <label>{t("Journal")}<select value={journal} onChange={filt(setJournal)}><option value="">{t("Toutes")}</option>{journals.data?.map((j) => <option key={j.id} value={j.id}>{j.code}</option>)}</select></label>
        <label>{t("Statut")}<select value={status} onChange={filt(setStatus)}><option value="">{t("Toutes")}</option><option value="DRAFT">{t("Brouillon")}</option><option value="VALIDATED">{t("Validée")}</option></select></label>
        <label>Du<input type="date" value={from} onChange={filt(setFrom)} /></label>
        <label>Au<input type="date" value={to} onChange={filt(setTo)} /></label>
        <label>Recherche<input value={q} onChange={filt(setQ)} placeholder="libellé, n° pièce" /></label>
        {can("validate") && <button disabled={!selected.size} onClick={validateSelected}>Valider la sélection ({selected.size})</button>}
      </div>
      {msg && <div className="info" role="status" aria-live="polite">{msg}</div>}
      {list.error && <div className="error" role="alert">{list.error}</div>}
      {data && (
        <>
          <table className="grid" data-testid="entries">
            <thead><tr><th></th><th>N°</th><th>{t("Date")}</th><th>Jrnl</th><th>{t("Libellé")}</th><th>{t("N° pièce")}</th><th className="num">{t("Débit")}</th><th className="num">{t("Crédit")}</th><th>{t("Statut")}</th><th></th></tr></thead>
            <tbody>
              {data.results.map((e) => (
                <Fragment key={e.id}>
                  <tr className={e.status === "DRAFT" ? "draft" : ""}>
                    <td>{e.status === "DRAFT" && can("validate") && <input type="checkbox" aria-label="Sélectionner" checked={selected.has(e.id)}
                      onChange={(ev) => { const s = new Set(selected); if (ev.target.checked) s.add(e.id); else s.delete(e.id); setSelected(s); }} />}</td>
                    <td>{e.number ?? "—"}</td><td>{fd(e.entry_date)}</td><td>{e.journal_code}</td>
                    <td><button className="link" onClick={() => toggle(e)}>{e.description || "(sans libellé)"}</button>{" "}
                      {e.has_analytic && <span className="badge" data-testid="flag-analytic">Analytique</span>}{" "}
                      {e.has_fx && <span className="badge" data-testid="flag-fx">Devise</span>}</td>
                    <td>{e.document_ref}</td><td className="num">{fm(e.total_debit)}</td><td className="num">{fm(e.total_credit)}</td>
                    <td>{e.status === "DRAFT" ? "Brouillon" : "Validée"}</td>
                    <td className="actions">
                      {e.status === "DRAFT" && can("write") && <><button onClick={() => nav(`/compta/saisie?edit=${e.id}`)}>Modifier</button><button onClick={() => remove(e)}>Supprimer</button></>}
                      {e.status === "DRAFT" && can("validate") && <button onClick={() => validateOne(e)}>Valider</button>}
                    </td>
                  </tr>
                  {open === e.id && (
                    <tr className="detail"><td></td><td colSpan={9}>
                      {!detail ? "Chargement…" : (
                        <table className="sub"><tbody>
                          {detail.lines?.map((l, i) => <tr key={i}><td>{l.account}</td><td>{l.account_label}</td>
                            <td>{l.label}
                              {l.currency_code && l.currency_code !== "MAD" && l.foreign_amount && (
                                <span className="muted small"> ({fm(l.foreign_amount)} {l.currency_code} @ {l.exchange_rate})</span>
                              )}
                              {(l.analytic_splits?.length ?? 0) > 0 && (
                                <div className="muted small">Analytique : {l.analytic_splits!.map((sp) => `${sp.axis_code}/${sp.section_code} ${fm(sp.amount)}`).join(" · ")}</div>
                              )}
                            </td>
                            <td className="num">{apiToCents(l.debit) ? fm(l.debit) : ""}</td><td className="num">{apiToCents(l.credit) ? fm(l.credit) : ""}</td>
                            <td>{e.status === "VALIDATED" && l.id && l.account.startsWith("2") && apiToCents(l.debit) > 0 && can("write") &&
                              <button className="link" data-testid="make-asset" onClick={() => nav(`/compta/immobilisations?from_line=${l.id}&account=${l.account}&value=${l.debit}&date=${e.entry_date}&label=${encodeURIComponent(l.label || e.description)}`)}>Créer une fiche immobilisation</button>}</td></tr>)}
                        </tbody></table>
                      )}
                    </td></tr>
                  )}
                </Fragment>
              ))}
              {!data.results.length && <tr><td colSpan={10} className="muted">Aucune écriture.</td></tr>}
            </tbody>
          </table>
          <div className="pager">
            <button disabled={page <= 1} onClick={() => setPage(page - 1)}>‹ Précédent</button>
            <span>Page {data.page} / {data.pages} — {data.count} écriture(s)</span>
            <button disabled={page >= data.pages} onClick={() => setPage(page + 1)}>Suivant ›</button>
          </div>
        </>
      )}
    </div>
  );
}
