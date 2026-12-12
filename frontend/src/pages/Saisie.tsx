import { KeyboardEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api, ApiError, qs } from "../api";
import { useApp } from "../AppContext";
import {
  ADVANCED_COLUMNS, BASIC_COLUMNS, Column, GridLine, GridSplit, balancingSuggestion, canSaveDraft, canValidate, emptyLine,
  filledLines, isBlank, lineErrors, nextPosition, setAmount, toPayloadLines, totals,
} from "../lib/entryGrid";
import { convertForeignToMadCents, parseRateScaled, splitCentsByPercentages } from "../lib/analyticCurrency";
import { apiToCents, formatCents, parseAmount } from "../lib/money";
import { useFetch } from "../lib/useFetch";
import type { Account, AnalyticSectionDto, CurrencyDto, EntryDto, Journal, TaxCode, ThirdParty, VentilationKeyDto } from "../types";

const TITLES: Record<Column, string> = {
  account: "Compte", label: "Libellé", debit: "Débit", credit: "Crédit", due_date: "Échéance", tax_code: "Code TVA", third_party: "Tiers",
};

function todayIn(start: string, end: string): string {
  const t = new Date();
  const iso = `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-${String(t.getDate()).padStart(2, "0")}`;
  return iso >= start && iso <= end ? iso : start;
}

const TYPE_LABEL: Record<string, string> = { TIERS_CLIENT: "Client", TIERS_FOURNISSEUR: "Fournisseur", BANQUE: "Banque", CAISSE: "Caisse" };

const blankRows = () => [emptyLine(), emptyLine()];

export default function Saisie() {
  const { company, fiscalYear, can, t: tr } = useApp();
  const nav = useNavigate();
  const [params] = useSearchParams();
  const editId = params.get("edit");
  const base = `/companies/${company?.id}`;

  const journals = useFetch(() => (company ? api<Journal[]>(`${base}/journals/`) : Promise.resolve([])), [company?.id]);
  const [date, setDate] = useState("");
  // only TVA codes that are active and valid at the entry date are offered
  const taxCodes = useFetch(() => (company ? api<TaxCode[]>(`${base}/tax-codes/` + qs({ active: 1, date })) : Promise.resolve([])), [company?.id, date]);
  const thirds = useFetch(() => (company ? api<ThirdParty[]>(`${base}/third-parties/`) : Promise.resolve([])), [company?.id]);
  const sections = useFetch(() => (company ? api<AnalyticSectionDto[]>(`${base}/analytic/sections/?active=1`) : Promise.resolve([])), [company?.id]);
  const vkeys = useFetch(() => (company ? api<VentilationKeyDto[]>(`${base}/analytic/keys/?active=1`) : Promise.resolve([])), [company?.id]);
  const currencies = useFetch(() => (company ? api<CurrencyDto[]>(`${base}/currencies/?active=1`) : Promise.resolve([])), [company?.id]);

  const [journal, setJournal] = useState("");
  const [docRef, setDocRef] = useState("");
  const [description, setDescription] = useState("");
  const [lines, setLines] = useState<GridLine[]>(blankRows());
  const [advanced, setAdvanced] = useState(false);
  const [showAnalytic, setShowAnalytic] = useState(false);
  const [showFx, setShowFx] = useState(false);
  const [analyticRow, setAnalyticRow] = useState<number | null>(null);
  const [draftSplits, setDraftSplits] = useState<GridSplit[]>([]);
  const [rowErrors, setRowErrors] = useState<Record<number, string>>({});
  const [message, setMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [suggest, setSuggest] = useState<{ row: number; q: string; items: Account[]; idx: number } | null>(null);

  const cols = advanced ? ADVANCED_COLUMNS : BASIC_COLUMNS;
  const cells = useRef<Record<string, HTMLInputElement | HTMLSelectElement | null>>({});
  const [focusReq, setFocusReq] = useState<{ row: number; col: number } | null>(null);
  const accountCache = useRef<Map<string, string>>(new Map());
  const defaultSecCache = useRef<Map<string, string>>(new Map());
  const searchTimer = useRef<number | undefined>(undefined);

  // defaults
  useEffect(() => { if (!journal && journals.data?.length) setJournal(journals.data[0].id); }, [journals.data, journal]);
  useEffect(() => { if (!date && fiscalYear) setDate(todayIn(fiscalYear.start_date, fiscalYear.end_date)); }, [fiscalYear, date]);

  // load a draft for editing
  useEffect(() => {
    if (!editId || !company) return;
    api<EntryDto>(`${base}/entries/${editId}/`).then((e) => {
      if (e.status !== "DRAFT") { setMessage({ kind: "error", text: "Seul un brouillon peut être modifié." }); return; }
      setJournal(e.journal_id); setDate(e.entry_date); setDocRef(e.document_ref); setDescription(e.description);
      const ls: GridLine[] = (e.lines ?? []).map((l) => {
        accountCache.current.set(l.account, l.account_label);
        const d = apiToCents(l.debit), c = apiToCents(l.credit);
        return {
          ...emptyLine(), account: l.account, label: l.label, debit: d ? formatCents(d) : "", credit: c ? formatCents(c) : "",
          due_date: l.due_date ?? "", tax_code: l.tax_code ?? "", third_party: l.third_party ?? "",
          currency_code: l.currency_code ?? "MAD", exchange_rate: l.currency_code && l.currency_code !== "MAD" ? (l.exchange_rate ?? "") : "",
          foreign_amount: l.foreign_amount ? formatCents(apiToCents(l.foreign_amount)) : "",
          analytic_splits: (l.analytic_splits ?? []).map((sp) => ({
            section: sp.section, amount: formatCents(apiToCents(sp.amount)), percentage: sp.percentage ?? "",
          })),
        };
      });
      if (ls.some((l) => l.due_date || l.tax_code || l.third_party)) setAdvanced(true);
      if (ls.some((l) => (l.analytic_splits?.length ?? 0) > 0)) setShowAnalytic(true);
      if (ls.some((l) => l.currency_code && l.currency_code !== "MAD")) setShowFx(true);
      setLines([...ls, emptyLine()]);
    }).catch((err: Error) => setMessage({ kind: "error", text: err.message }));
  }, [editId, company, base]);

  // focus management after state updates
  useEffect(() => {
    if (!focusReq) return;
    const el = cells.current[`${focusReq.row}-${cols[focusReq.col]}`];
    if (el) { el.focus(); if (el instanceof HTMLInputElement) el.select(); }
    setFocusReq(null);
  }, [focusReq, cols, lines.length]);

  useEffect(() => { setFocusReq({ row: 0, col: 0 }); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const t = useMemo(() => totals(filledLines(lines)), [lines]);
  // Always the latest grid, for async handlers (an account lookup may finish after the user kept typing).
  const linesRef = useRef(lines);
  linesRef.current = lines;

  const update = (row: number, patch: Partial<GridLine>) =>
    setLines((ls) => ls.map((l, i) => (i === row ? { ...l, ...patch } : l)));

  function onAccountInput(row: number, value: string) {
    update(row, { account: value });
    window.clearTimeout(searchTimer.current);
    const v = value.trim();
    if (!v || !company) { setSuggest(null); return; }
    searchTimer.current = window.setTimeout(() => {
      api<Account[]>(`${base}/accounts/` + qs({ q: v, limit: 8 })).then((items) => {
        items.forEach((a) => {
          accountCache.current.set(a.code, a.label);
          if (a.default_analytic_section) defaultSecCache.current.set(a.code, a.default_analytic_section.id);
        });
        setSuggest({ row, q: v, items, idx: Math.max(0, items.findIndex((a) => a.code === v)) });
      }).catch(() => setSuggest(null));
    }, 120);
  }

  /** Accept the account of this row: highlighted suggestion, or an exact known code. Returns the code or null. */
  async function resolveAccount(row: number): Promise<string | null> {
    const typed = lines[row].account.trim();
    if (!typed) return "";
    // only trust suggestions computed for the text currently typed (a lookup may still be pending)
    if (suggest && suggest.row === row && suggest.q === typed && suggest.items.length) {
      const exact = suggest.items.find((a) => a.code === typed);
      const pick = exact ?? suggest.items[suggest.idx] ?? suggest.items[0];
      update(row, { account: pick.code });
      setSuggest(null);
      return pick.code;
    }
    if (accountCache.current.has(typed)) return typed;
    try {
      const items = await api<Account[]>(`${base}/accounts/` + qs({ q: typed, limit: 8 }));
      items.forEach((a) => {
        accountCache.current.set(a.code, a.label);
        if (a.default_analytic_section) defaultSecCache.current.set(a.code, a.default_analytic_section.id);
      });
      const exact = items.find((a) => a.code === typed);
      if (exact) return exact.code;
    } catch { /* fallthrough */ }
    return null;
  }

  function goNext(row: number, col: number, patch: Partial<GridLine> = {}) {
    const live = linesRef.current;
    const current = { ...live[row], ...patch };
    const pos = nextPosition(cols, row, col, live.length, current);
    setLines((ls) => {
      const copy = ls.map((l, i) => (i === row ? { ...l, ...patch } : l));
      const sug = balancingSuggestion(filledLines(copy));
      const prefill = (): GridLine => (sug ? { ...emptyLine(), [sug.side]: formatCents(sug.cents) } : emptyLine());
      if (pos.addRow) return [...copy, prefill()];
      if (pos.row !== row && isBlank(copy[pos.row])) copy[pos.row] = prefill();
      return copy;
    });
    setFocusReq({ row: pos.row, col: pos.col });
  }

  async function onKey(e: KeyboardEvent, row: number, col: number) {
    const name = cols[col];
    if (e.key === "Escape") { setSuggest(null); return; }
    if (name === "account" && suggest && suggest.row === row && suggest.items.length) {
      if (e.key === "ArrowDown") { e.preventDefault(); setSuggest({ ...suggest, idx: (suggest.idx + 1) % suggest.items.length }); return; }
      if (e.key === "ArrowUp") { e.preventDefault(); setSuggest({ ...suggest, idx: (suggest.idx - 1 + suggest.items.length) % suggest.items.length }); return; }
    }
    if (e.key === "ArrowDown" && !(name === "account" && suggest)) { e.preventDefault(); if (row + 1 < lines.length) setFocusReq({ row: row + 1, col }); return; }
    if (e.key === "ArrowUp" && !(name === "account" && suggest)) { e.preventDefault(); if (row > 0) setFocusReq({ row: row - 1, col }); return; }
    if (e.key !== "Enter" || e.ctrlKey || e.metaKey) return;
    e.preventDefault();
    let patch: Partial<GridLine> = {};
    if (name === "account") {
      const code = await resolveAccount(row);
      if (code === null) { setRowErrors((r) => ({ ...r, [row]: `Compte inconnu « ${lines[row].account.trim()} ».` })); return; }
      setRowErrors((r) => { const n = { ...r }; delete n[row]; return n; });
      patch = { account: code };
    }
    goNext(row, col, patch);
  }

  /** Choosing a tiers fills its auxiliary account when the account cell is still empty. */
  function pickThird(row: number, id: string) {
    const t = thirds.data?.find((x) => x.id === id);
    if (t && !lines[row].account.trim()) {
      accountCache.current.set(t.account_code, t.name);
      update(row, { third_party: id, account: t.account_code });
    } else update(row, { third_party: id });
  }

  function normalizeAmount(row: number, side: "debit" | "credit") {
    const c = parseAmount(lines[row][side]);
    if (c !== null && c > 0) update(row, { [side]: formatCents(c) } as Partial<GridLine>);
  }

  function applyFxConversion(row: number, foreignStr: string, rateStr: string) {
    const live = linesRef.current[row];
    const fc = parseAmount(foreignStr);
    const rs = parseRateScaled(rateStr);
    if (fc !== null && fc > 0 && rs !== null) {
      const mad = convertForeignToMadCents(fc, rs);
      const side: "debit" | "credit" = live.credit.trim() && !live.debit.trim() ? "credit" : "debit";
      const other: "debit" | "credit" = side === "debit" ? "credit" : "debit";
      update(row, { foreign_amount: foreignStr, exchange_rate: rateStr, [side]: formatCents(mad), [other]: "" });
    } else {
      update(row, { foreign_amount: foreignStr, exchange_rate: rateStr });
    }
  }

  async function pickCurrency(row: number, ccy: string) {
    if (ccy === "MAD") {
      update(row, { currency_code: "MAD", exchange_rate: "", foreign_amount: "" });
      return;
    }
    update(row, { currency_code: ccy });
    if (!company) return;
    try {
      const r = await api<{ rate: string | null }>(`${base}/exchange-rates/lookup/` + qs({ currency: ccy, date }));
      const live = linesRef.current[row];
      if ((live.currency_code || "MAD") !== ccy) return;
      const rate = r.rate ?? "";
      applyFxConversion(row, live.foreign_amount ?? "", rate);
    } catch { /* user can type rate manually */ }
  }

  function openAnalytic(row: number) {
    const l = lines[row];
    const existing = l.analytic_splits ?? [];
    if (existing.length > 0) {
      setDraftSplits(existing.map((s) => ({ ...s })));
    } else {
      const defSec = defaultSecCache.current.get(l.account.trim()) ?? sections.data?.[0]?.id ?? "";
      const amtCents = (parseAmount(l.debit) || 0) || (parseAmount(l.credit) || 0);
      setDraftSplits(defSec ? [{ section: defSec, amount: amtCents > 0 ? formatCents(amtCents) : "", percentage: "100" }] : []);
    }
    setAnalyticRow(row);
  }

  function applyVentilationKey(keyId: string) {
    if (analyticRow === null) return;
    const vk = vkeys.data?.find((k) => k.id === keyId);
    if (!vk) return;
    const l = lines[analyticRow];
    const amtCents = (parseAmount(l.debit) || 0) || (parseAmount(l.credit) || 0);
    const computed = amtCents > 0 ? splitCentsByPercentages(amtCents, vk.lines.map((x) => x.percentage)) : null;
    setDraftSplits(vk.lines.map((x, idx) => ({
      section: x.section, percentage: x.percentage,
      amount: computed ? formatCents(computed[idx]) : "",
    })));
  }

  function commitAnalytic() {
    if (analyticRow === null) return;
    update(analyticRow, { analytic_splits: draftSplits.filter((s) => s.section) });
    setAnalyticRow(null);
  }

  // after a save: keep journal and date (fast repeated entry), clear the rest
  const reset = useCallback(() => {
    setLines(blankRows()); setRowErrors({}); setSuggest(null); setAnalyticRow(null);
    setDescription(""); setDocRef("");
    setFocusReq({ row: 0, col: 0 });
  }, []);

  async function save(validate: boolean) {
    if (busy || !company) return;
    setMessage(null);
    const errs = lineErrors(lines);
    setRowErrors(errs);
    if (!date || !journal) { setMessage({ kind: "error", text: "Journal et date obligatoires." }); return; }
    if (Object.keys(errs).length) { setMessage({ kind: "error", text: "Corrigez les lignes en erreur." }); return; }
    if (!canSaveDraft(lines)) { setMessage({ kind: "error", text: "Une écriture comporte au moins deux lignes." }); return; }
    if (validate && !canValidate(lines)) {
      setMessage({ kind: "error", text: `Écriture déséquilibrée : écart de ${formatCents(Math.abs(t.diff))}.` }); return;
    }
    const index = lines.map((l, i) => (isBlank(l) ? -1 : i)).filter((i) => i >= 0); // API line n -> grid row
    const body = { journal, entry_date: date, description, document_ref: docRef, lines: toPayloadLines(lines), validate: validate && !editId };
    setBusy(true);
    try {
      let e: EntryDto;
      if (editId) {
        e = await api<EntryDto>(`${base}/entries/${editId}/`, { method: "PUT", body });
        if (validate) e = await api<EntryDto>(`${base}/entries/${editId}/validate/`, { method: "POST" });
        nav("/compta/ecritures");
        return;
      }
      e = await api<EntryDto>(`${base}/entries/`, { method: "POST", body });
      setMessage({ kind: "ok", text: e.status === "VALIDATED" ? `Écriture n°${e.number} validée (${e.journal_code}).` : "Brouillon enregistré." });
      reset();
    } catch (err) {
      const ae = err as ApiError;
      const m = ae.field ? /^lines\.(\d+)/.exec(ae.field) : null;
      if (m) setRowErrors({ [index[Number(m[1]) - 1]]: ae.message });
      setMessage({ kind: "error", text: ae.message });
    } finally { setBusy(false); }
  }

  function onFormKey(e: KeyboardEvent) {
    if (e.key === "Escape" && analyticRow !== null) { setAnalyticRow(null); return; }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); save(false); }
    else if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); save(true); }
  }

  if (!fiscalYear) return <p className="muted">Aucun exercice ouvert pour cette société.</p>;
  if (!can("write")) return <p className="muted">Vous n'avez pas le droit de saisir des écritures sur cette société.</p>;
  const closed = fiscalYear.status !== "OPEN";

  const ref = (row: number, name: Column) => (el: HTMLInputElement | HTMLSelectElement | null) => { cells.current[`${row}-${name}`] = el; };

  return (
    <div onKeyDown={onFormKey}>
      <h2>{editId ? "Modifier un brouillon" : tr("Saisie des écritures")}</h2>
      {closed && <div className="error" role="alert">L'exercice sélectionné n'est pas ouvert : saisie impossible.</div>}
      <div className="header-form">
        <label>{tr("Journal")}
          <select aria-label={tr("Journal")} value={journal} onChange={(e) => setJournal(e.target.value)}>
            {journals.data?.map((j) => <option key={j.id} value={j.id}>{j.code} — {j.name}</option>)}
          </select>
        </label>
        <label>{tr("Date")}<input aria-label={tr("Date")} type="date" value={date} min={fiscalYear.start_date} max={fiscalYear.end_date} onChange={(e) => setDate(e.target.value)} /></label>
        <label>{tr("N° pièce")}<input aria-label={tr("N° pièce")} value={docRef} onChange={(e) => setDocRef(e.target.value)} /></label>
        <label className="grow">{tr("Libellé")}<input aria-label="Libellé de l'écriture" value={description} onChange={(e) => setDescription(e.target.value)} /></label>
        <label className="check"><input type="checkbox" checked={advanced} onChange={(e) => setAdvanced(e.target.checked)} /> Colonnes avancées</label>
        <label className="check"><input type="checkbox" checked={showAnalytic} onChange={(e) => setShowAnalytic(e.target.checked)} data-testid="toggle-analytic" /> {tr("Analytique")}</label>
        <label className="check"><input type="checkbox" checked={showFx} onChange={(e) => setShowFx(e.target.checked)} data-testid="toggle-fx" /> Devises</label>
      </div>

      <table className="grid entry-grid" data-testid="entry-grid">
        <thead><tr><th>#</th>{cols.map((c) => <th key={c} className={`c-${c}` + (c === "debit" || c === "credit" ? " num" : "")}>{tr(TITLES[c])}</th>)}
          {showFx && <><th>Devise</th><th className="num">Montant devise</th><th className="num">Taux</th></>}
          {showAnalytic && <th>Analytique</th>}
          <th>Intitulé du compte</th></tr></thead>
        <tbody>
          {lines.map((l, row) => (
            <tr key={row} className={rowErrors[row] ? "row-error" : ""}>
              <td className="muted">{row + 1}</td>
              {cols.map((c, col) => {
                const common = { ref: ref(row, c), onKeyDown: (e: KeyboardEvent) => onKey(e, row, col), "aria-label": `${TITLES[c]} ligne ${row + 1}` };
                if (c === "account") return (
                  <td key={c} className="rel">
                    <input {...common} value={l.account} autoComplete="off" onChange={(e) => onAccountInput(row, e.target.value)} onBlur={() => window.setTimeout(() => setSuggest((s) => (s && s.row === row ? null : s)), 150)} />
                    {suggest && suggest.row === row && suggest.items.length > 0 && (
                      <ul className="suggest" role="listbox">
                        {suggest.items.map((a, i) => (
                          <li key={a.id} role="option" aria-selected={i === suggest.idx} className={i === suggest.idx ? "on" : ""}
                            onMouseDown={(e) => { e.preventDefault(); update(row, { account: a.code }); setSuggest(null); setFocusReq({ row, col: col + 1 }); }}>
                            <b>{a.code}</b> {a.label}{a.type !== "GENERAL" && <span className="muted small"> · {TYPE_LABEL[a.type] ?? a.type}</span>}
                          </li>
                        ))}
                      </ul>
                    )}
                  </td>
                );
                if (c === "label") return <td key={c}><input {...common} value={l.label} onChange={(e) => update(row, { label: e.target.value })} /></td>;
                if (c === "debit" || c === "credit") return (
                  <td key={c}><input {...common} className="num" inputMode="decimal" value={l[c]} onChange={(e) => setLines((ls) => ls.map((x, i) => (i === row ? setAmount(x, c, e.target.value) : x)))} onBlur={() => normalizeAmount(row, c)} /></td>
                );
                if (c === "due_date") return <td key={c}><input {...common} type="date" value={l.due_date} onChange={(e) => update(row, { due_date: e.target.value })} /></td>;
                if (c === "tax_code") return (
                  <td key={c}><select {...common} value={l.tax_code} onChange={(e) => update(row, { tax_code: e.target.value })}>
                    <option value="">—</option>{taxCodes.data?.map((x) => <option key={x.id} value={x.id}>{x.code}</option>)}
                  </select></td>
                );
                return (
                  <td key={c}><select {...common} value={l.third_party} onChange={(e) => pickThird(row, e.target.value)}>
                    <option value="">—</option>{thirds.data?.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
                  </select></td>
                );
              })}
              {showFx && (
                <>
                  <td>
                    <select aria-label={`Devise ligne ${row + 1}`} value={l.currency_code ?? "MAD"} onChange={(e) => pickCurrency(row, e.target.value)} data-testid={`fx-ccy-${row}`}>
                      <option value="MAD">MAD</option>
                      {currencies.data?.map((c) => <option key={c.id} value={c.code}>{c.code}</option>)}
                    </select>
                  </td>
                  <td>
                    {(l.currency_code ?? "MAD") !== "MAD" && (
                      <input aria-label={`Montant devise ligne ${row + 1}`} className="num" value={l.foreign_amount ?? ""} data-testid={`fx-amt-${row}`}
                        onChange={(e) => applyFxConversion(row, e.target.value, l.exchange_rate ?? "")} />
                    )}
                  </td>
                  <td>
                    {(l.currency_code ?? "MAD") !== "MAD" && (
                      <input aria-label={`Taux ligne ${row + 1}`} className="num" value={l.exchange_rate ?? ""} data-testid={`fx-rate-${row}`}
                        onChange={(e) => applyFxConversion(row, l.foreign_amount ?? "", e.target.value)} />
                    )}
                  </td>
                </>
              )}
              {showAnalytic && (
                <td>
                  {(l.account.trim().startsWith("6") || l.account.trim().startsWith("7")) && (
                    <button type="button" onClick={() => openAnalytic(row)} data-testid={`analytic-btn-${row}`}>
                      {(l.analytic_splits?.length ?? 0) > 0 ? `Ventilé (${l.analytic_splits!.length})` : "Ventiler"}
                    </button>
                  )}
                </td>
              )}
              <td className="muted small">{accountCache.current.get(l.account.trim()) ?? ""}{rowErrors[row] && <div className="error-inline" role="alert">{rowErrors[row]}</div>}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th colSpan={1 + cols.indexOf("debit")}>{tr("Totaux")}</th>
            <th className="num" data-testid="total-debit">{formatCents(t.debit)}</th>
            <th className="num" data-testid="total-credit">{formatCents(t.credit)}</th>
            <th colSpan={cols.length - cols.indexOf("credit") + (showFx ? 3 : 0) + (showAnalytic ? 1 : 0)} className={t.diff === 0 ? "ok" : "neg"} data-testid="diff">
              Écart : {formatCents(Math.abs(t.diff))}{t.diff === 0 && filledLines(lines).length > 0 ? " ✓" : ""}
            </th>
          </tr>
        </tfoot>
      </table>

      {analyticRow !== null && lines[analyticRow] && (
        <div className="card" data-testid="analytic-dialog">
          <div className="card-title">
            <h3>Ventilation analytique — ligne {analyticRow + 1} ({lines[analyticRow].account})</h3>
            <button type="button" onClick={() => setAnalyticRow(null)}>Fermer</button>
          </div>
          <div className="toolbar">
            <label>Appliquer une clé de ventilation
              <select defaultValue="" onChange={(e) => { if (e.target.value) applyVentilationKey(e.target.value); }} data-testid="analytic-key-pick">
                <option value="">— Choisir une clé —</option>
                {vkeys.data?.map((k) => <option key={k.id} value={k.id}>{k.code} — {k.label}</option>)}
              </select>
            </label>
            <span className="muted small">
              Montant ligne : {formatCents((parseAmount(lines[analyticRow].debit) || 0) || (parseAmount(lines[analyticRow].credit) || 0))} MAD
            </span>
          </div>
          <table className="grid">
            <thead><tr><th>Section</th><th className="num">Montant (MAD)</th><th className="num">% (si montants vides)</th><th></th></tr></thead>
            <tbody>
              {draftSplits.map((sp, i) => (
                <tr key={i}>
                  <td>
                    <select value={sp.section} onChange={(e) => setDraftSplits((ds) => ds.map((x, j) => (j === i ? { ...x, section: e.target.value } : x)))} data-testid={`split-sec-${i}`}>
                      <option value="">—</option>
                      {sections.data?.map((s) => <option key={s.id} value={s.id}>{s.axis_code} / {s.code} — {s.label}</option>)}
                    </select>
                  </td>
                  <td><input className="num" value={sp.amount} onChange={(e) => setDraftSplits((ds) => ds.map((x, j) => (j === i ? { ...x, amount: e.target.value } : x)))} data-testid={`split-amt-${i}`} /></td>
                  <td><input className="num" value={sp.percentage} onChange={(e) => setDraftSplits((ds) => ds.map((x, j) => (j === i ? { ...x, percentage: e.target.value, amount: "" } : x)))} data-testid={`split-pct-${i}`} /></td>
                  <td><button type="button" onClick={() => setDraftSplits((ds) => ds.filter((_, j) => j !== i))}>✕</button></td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="toolbar">
            <button type="button" onClick={() => setDraftSplits((ds) => [...ds, { section: sections.data?.[0]?.id ?? "", amount: "", percentage: "" }])} data-testid="split-add">Ajouter une section</button>
            <button type="button" className="primary" onClick={commitAnalytic} data-testid="split-apply">Appliquer</button>
            <button type="button" onClick={() => { update(analyticRow, { analytic_splits: [] }); setAnalyticRow(null); }}>Effacer la ventilation</button>
          </div>
        </div>
      )}

      {message && <div className={message.kind === "ok" ? "info" : "error"} role="status" aria-live="polite">{message.text}</div>}
      <div className="toolbar">
        <button disabled={busy || closed} onClick={() => save(false)}>{tr("Enregistrer le brouillon (Ctrl+S)")}</button>
        {can("validate") && <button className="primary" disabled={busy || closed} onClick={() => save(true)}>{tr("Valider (Ctrl+Entrée)")}</button>}
        <button onClick={() => reset()} disabled={busy}>{tr("Vider")}</button>
        <span className="muted small">Entrée : cellule suivante · ↑↓ : changer de ligne · Échap : fermer la liste</span>
      </div>
    </div>
  );
}
