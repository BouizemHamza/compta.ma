import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, qs } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field } from "../components/common";
import ReportView from "../components/ReportView";
import { apiToCents, formatCents } from "../lib/money";
import { useFetch } from "../lib/useFetch";
import type { AssetDto, AssetFamilyDto, AssetSettingsDto, DotationsDto } from "../types";

const fd = (iso: string) => iso.split("-").reverse().join("/");
const fm = (v: string) => formatCents(apiToCents(v));
const STATUS: Record<string, string> = { ACTIF: "En service", CEDE: "Cédée", REFORME: "Mise au rebut" };
const PSTATUS: Record<string, string> = { TODO: "À comptabiliser", DRAFT: "Brouillon", VALIDATED: "Validée" };
type Msg = { kind: "ok" | "error"; text: string } | null;
type Tab = "fiches" | "dotations" | "familles" | "etats";

export default function Immobilisations() {
  const { company, fiscalYear, can } = useApp();
  const [sp] = useSearchParams();
  const [tab, setTab] = useState<Tab>("fiches");
  const [msg, setMsg] = useState<Msg>(null);
  const base = `/companies/${company?.id}/assets`;
  const fams = useFetch(() => (company ? api<AssetFamilyDto[]>(`${base}/families/`) : Promise.resolve([])), [company?.id]);
  const fail = (e: unknown) => setMsg({ kind: "error", text: (e as Error).message });
  return (
    <div>
      <h2>Immobilisations</h2>
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
      <div className="tabs" role="tablist">
        {([["fiches", "Fiches"], ["dotations", "Dotations de l'exercice"], ["familles", "Familles et paramètres"], ["etats", "États"]] as [Tab, string][]).map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "primary" : ""} onClick={() => { setTab(k); setMsg(null); }} data-testid={`tab-${k}`}>{l}</button>
        ))}
      </div>
      {tab === "fiches" && <Fiches base={base} fams={fams.data ?? []} sp={sp} setMsg={setMsg} fail={fail} />}
      {tab === "dotations" && <Dotations base={base} setMsg={setMsg} fail={fail} />}
      {tab === "familles" && <Familles base={base} fams={fams.data ?? []} reload={fams.reload} setMsg={setMsg} fail={fail} canEdit={can("manage_master_data")} />}
      {tab === "etats" && (
        <div>
          <ReportView path="assets-register" params={{}} ready={!!fiscalYear} />
          <ReportView path="depreciation-table" params={{ years: 5 }} ready={!!fiscalYear} />
        </div>
      )}
    </div>
  );
}

function Fiches({ base, fams, sp, setMsg, fail }: { base: string; fams: AssetFamilyDto[]; sp: URLSearchParams; setMsg: (m: Msg) => void; fail: (e: unknown) => void }) {
  const { can } = useApp();
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [family, setFamily] = useState("");
  const [sel, setSel] = useState<AssetDto | null>(null);
  const [creating, setCreating] = useState(!!sp.get("from_line"));
  const [disposing, setDisposing] = useState(false);
  const list = useFetch(() => api<AssetDto[]>(`${base}/` + qs({ status, q, family })), [base, status, q, family]);
  async function open(a: AssetDto) { try { setSel(await api<AssetDto>(`${base}/${a.id}/`)); setDisposing(false); } catch (e) { fail(e); } }
  async function regenerate() {
    if (!sel || !window.confirm("Régénérer le plan d'amortissement ? Les brouillons de dotation de cette fiche seront supprimés.")) return;
    try { setSel(await api<AssetDto>(`${base}/${sel.id}/regenerate/`, { method: "POST", body: {} })); setMsg({ kind: "ok", text: "Plan régénéré." }); list.reload(); } catch (e) { fail(e); }
  }
  async function remove() {
    if (!sel || !window.confirm(`Supprimer la fiche ${sel.code} ?`)) return;
    try { await api(`${base}/${sel.id}/`, { method: "DELETE" }); setSel(null); list.reload(); setMsg({ kind: "ok", text: "Fiche supprimée." }); } catch (e) { fail(e); }
  }
  return (
    <div>
      <div className="toolbar">
        <label>Statut<select value={status} onChange={(e) => setStatus(e.target.value)} data-testid="as-status"><option value="">Tous</option>{Object.entries(STATUS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        <label>Famille<select value={family} onChange={(e) => setFamily(e.target.value)}><option value="">Toutes</option>{fams.map((f) => <option key={f.id} value={f.id}>{f.code} {f.label}</option>)}</select></label>
        <label>Recherche<input value={q} onChange={(e) => setQ(e.target.value)} placeholder="code, libellé" /></label>
        <span className="spacer" />
        {can("write") && <button className="primary" data-testid="as-new" onClick={() => { setCreating(true); setSel(null); }}>Nouvelle immobilisation</button>}
      </div>
      {creating && <AssetForm base={base} fams={fams} sp={sp} onClose={() => setCreating(false)}
        onSaved={(a) => { setCreating(false); setSel(a); list.reload(); setMsg({ kind: "ok", text: `Fiche ${a.code} créée, plan généré.` }); }} fail={fail} />}
      {list.error && <Banner kind="error">{list.error}</Banner>}
      <table className="grid" data-testid="as-list">
        <thead><tr><th>Code</th><th>Désignation</th><th>Famille</th><th>Mise en service</th><th className="num">Valeur</th><th>Durée</th><th className="num">Amort. validés</th><th>Statut</th></tr></thead>
        <tbody>
          {(list.data ?? []).map((a) => (
            <tr key={a.id} className={sel?.id === a.id ? "selected" : ""}>
              <td><button className="link" onClick={() => open(a)}>{a.code}</button></td><td>{a.label}</td><td>{a.family}</td>
              <td>{fd(a.in_service_date)}</td><td className="num">{fm(a.acquisition_value)}</td><td>{a.duration_years} ans</td>
              <td className="num">{fm(a.validated_depreciation)}</td><td>{STATUS[a.status]}</td>
            </tr>
          ))}
          {list.data && !list.data.length && <tr><td colSpan={8} className="muted">Aucune immobilisation.</td></tr>}
        </tbody>
      </table>
      {sel && (
        <div className="card" data-testid="as-detail">
          <div className="toolbar"><h3 style={{ margin: 0 }}>{sel.code} — {sel.label}</h3><span className="spacer" />
            {can("write") && sel.status === "ACTIF" && <>
              {!sel.locked && <button onClick={regenerate}>Régénérer le plan</button>}
              <button data-testid="as-dispose" onClick={() => setDisposing(true)}>Céder / mettre au rebut</button>
              {!sel.plan?.some((p) => p.entry_id) && <button onClick={remove}>Supprimer</button>}
            </>}
            <button onClick={() => setSel(null)}>Fermer</button></div>
          <p className="small muted">
            Acquisition {fd(sel.acquisition_date)} · mise en service {fd(sel.in_service_date)} · valeur {fm(sel.acquisition_value)} · résiduelle {fm(sel.residual_value)} ·
            comptes {sel.asset_account} / {sel.depreciation_account} / {sel.expense_account} · {STATUS[sel.status]}
            {sel.disposal_date && <> le {fd(sel.disposal_date)} (prix {fm(sel.disposal_price ?? "0")})</>}
            {sel.purchase_entry_id && <> · <Link to={`/compta/ecritures?open=${sel.purchase_entry_id}`}>écriture d'achat</Link></>}
          </p>
          {disposing && <DisposeForm base={base} asset={sel} onClose={() => setDisposing(false)} fail={fail}
            onDone={(a) => { setDisposing(false); setSel(a); list.reload(); setMsg({ kind: "ok", text: "Sortie comptabilisée (écriture en brouillon à valider)." }); }} />}
          <table className="grid" data-testid="as-plan">
            <thead><tr><th>Année</th><th>Du</th><th>Au</th><th className="num">Dotation</th><th className="num">Cumul</th><th>Écriture</th></tr></thead>
            <tbody>{(sel.plan ?? []).map((p) => (
              <tr key={p.id}><td>{p.index + 1}</td><td>{fd(p.start)}</td><td>{fd(p.end)}</td><td className="num">{fm(p.amount)}</td><td className="num">{fm(p.cumulative)}</td>
                <td>{p.entry_id ? <Link to={`/compta/ecritures?open=${p.entry_id}`}>{PSTATUS[p.status]}</Link> : PSTATUS[p.status]}</td></tr>))}</tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function AssetForm({ base, fams, sp, onClose, onSaved, fail }: { base: string; fams: AssetFamilyDto[]; sp: URLSearchParams; onClose: () => void; onSaved: (a: AssetDto) => void; fail: (e: unknown) => void }) {
  const fromLine = sp.get("from_line") ?? "";
  const active = fams.filter((f) => f.is_active);
  const [f, setF] = useState({
    code: "", label: sp.get("label") ?? "", family: "", acquisition_date: sp.get("date") ?? "", in_service_date: sp.get("date") ?? "",
    acquisition_value: sp.get("value") ?? "", residual_value: "0", duration_years: "", notes: "",
  });
  const [err, setErr] = useState("");
  const fam = active.find((x) => x.id === f.family);
  const set = (k: string) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  async function save() {
    setErr("");
    try { onSaved(await api<AssetDto>(`${base}/`, { method: "POST", body: { ...f, purchase_line: fromLine || undefined } })); } catch (e) { setErr((e as Error).message); fail(e); }
  }
  return (
    <div className="card" data-testid="as-form">
      <h3>Nouvelle immobilisation {fromLine && <span className="muted small">(depuis une ligne d'écriture, compte {sp.get("account")})</span>}</h3>
      {err && <Banner kind="error">{err}</Banner>}
      <div className="toolbar">
        <Field label="Code"><input value={f.code} onChange={set("code")} data-testid="af-code" /></Field>
        <Field label="Désignation"><input value={f.label} onChange={set("label")} size={30} data-testid="af-label" /></Field>
        <Field label="Famille"><select value={f.family} onChange={set("family")} data-testid="af-family"><option value="">— choisir —</option>{active.map((x) => <option key={x.id} value={x.id}>{x.code} {x.label}</option>)}</select></Field>
        <Field label="Date d'acquisition"><input type="date" value={f.acquisition_date} onChange={set("acquisition_date")} data-testid="af-acq" /></Field>
        <Field label="Mise en service"><input type="date" value={f.in_service_date} onChange={set("in_service_date")} data-testid="af-service" /></Field>
        <Field label="Valeur HT (MAD)"><input value={f.acquisition_value} onChange={set("acquisition_value")} data-testid="af-value" inputMode="decimal" /></Field>
        <Field label="Valeur résiduelle"><input value={f.residual_value} onChange={set("residual_value")} inputMode="decimal" /></Field>
        <Field label="Durée (ans)" hint={fam?.default_duration_years ? `défaut famille : ${fam.default_duration_years}` : undefined}><input value={f.duration_years} onChange={set("duration_years")} size={4} data-testid="af-duration" /></Field>
      </div>
      <p className="small muted">Les comptes (immobilisation, amortissement, dotation) viennent de la famille. Méthode : linéaire.</p>
      <button className="primary" onClick={save} data-testid="af-save">Créer et générer le plan</button> <button onClick={onClose}>Annuler</button>
    </div>
  );
}

function DisposeForm({ base, asset, onClose, onDone, fail }: { base: string; asset: AssetDto; onClose: () => void; onDone: (a: AssetDto) => void; fail: (e: unknown) => void }) {
  const [kind, setKind] = useState("CESSION");
  const [date, setDate] = useState("");
  const [price, setPrice] = useState("0");
  const [err, setErr] = useState("");
  async function go() {
    setErr("");
    try { onDone(await api<AssetDto>(`${base}/${asset.id}/dispose/`, { method: "POST", body: { kind, date, price: kind === "REBUT" ? "0" : price } })); } catch (e) { setErr((e as Error).message); fail(e); }
  }
  return (
    <div className="card" data-testid="dispose-form">
      <h4>Sortie de {asset.code}</h4>
      {err && <Banner kind="error">{err}</Banner>}
      <div className="toolbar">
        <Field label="Type"><select value={kind} onChange={(e) => setKind(e.target.value)} data-testid="ds-kind"><option value="CESSION">Cession</option><option value="REBUT">Mise au rebut</option></select></Field>
        <Field label="Date de sortie"><input type="date" value={date} onChange={(e) => setDate(e.target.value)} data-testid="ds-date" /></Field>
        {kind === "CESSION" && <Field label="Prix de cession (MAD)"><input value={price} onChange={(e) => setPrice(e.target.value)} data-testid="ds-price" inputMode="decimal" /></Field>}
      </div>
      <p className="small muted">Une dotation complémentaire au prorata des jours est calculée, puis la sortie, la valeur nette d'amortissement et le produit de cession sont comptabilisés dans une seule écriture en brouillon.</p>
      <button className="primary" onClick={go} data-testid="ds-go">Comptabiliser la sortie</button> <button onClick={onClose}>Annuler</button>
    </div>
  );
}

function Dotations({ base, setMsg, fail }: { base: string; setMsg: (m: Msg) => void; fail: (e: unknown) => void }) {
  const { fiscalYear, can } = useApp();
  const list = useFetch(() => (fiscalYear ? api<DotationsDto>(`${base}/dotations/` + qs({ fiscal_year: fiscalYear.id })) : Promise.resolve(null)), [base, fiscalYear?.id]);
  const todo = (list.data?.rows ?? []).filter((r) => r.status === "TODO").length;
  async function generate() {
    if (!fiscalYear) return;
    try {
      const r = await api<DotationsDto>(`${base}/dotations/`, { method: "POST", body: { fiscal_year: fiscalYear.id } });
      setMsg({ kind: "ok", text: `${r.created} écriture(s) de dotation créée(s) en brouillon, ${r.reused} déjà existante(s). Validez-les dans Écritures.` });
      list.reload();
    } catch (e) { fail(e); }
  }
  return (
    <div>
      <p className="muted">Aperçu des dotations de l'exercice. Rien n'est comptabilisé tant que vous ne cliquez pas ; les écritures sont créées en brouillon.</p>
      {list.error && <Banner kind="error">{list.error}</Banner>}
      <table className="grid" data-testid="dot-list">
        <thead><tr><th>Code</th><th>Désignation</th><th>Fin de période</th><th className="num">Dotation</th><th>État</th></tr></thead>
        <tbody>
          {(list.data?.rows ?? []).map((r) => (
            <tr key={r.line_id}><td>{r.code}</td><td>{r.label}</td><td>{fd(r.period_end)}</td><td className="num">{fm(r.amount)}</td>
              <td>{r.entry_id ? <Link to={`/compta/ecritures?open=${r.entry_id}`}>{PSTATUS[r.status]}</Link> : PSTATUS[r.status]}{r.earlier_unposted && <span className="neg small"> · période antérieure non validée</span>}</td></tr>))}
          {list.data && !list.data.rows.length && <tr><td colSpan={5} className="muted">Aucune dotation sur cet exercice.</td></tr>}
        </tbody>
        {list.data && list.data.rows.length > 0 && <tfoot><tr><th colSpan={3}>Total</th><th className="num">{fm(list.data.total)}</th><th></th></tr></tfoot>}
      </table>
      {can("write") && <button className="primary" data-testid="dot-generate" disabled={!todo} onClick={generate}>Générer les dotations de l'exercice ({todo})</button>}
    </div>
  );
}

function Familles({ base, fams, reload, setMsg, fail, canEdit }: { base: string; fams: AssetFamilyDto[]; reload: () => void; setMsg: (m: Msg) => void; fail: (e: unknown) => void; canEdit: boolean }) {
  const blank = { code: "", label: "", default_duration_years: "", asset_account: "", depreciation_account: "", expense_account: "", valid_from: "2020-01-01" };
  const [f, setF] = useState(blank);
  const set = (k: string) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const st = useFetch(() => api<AssetSettingsDto>(`${base}/settings/`), [base]);
  const [s, setS] = useState<Partial<AssetSettingsDto>>({});
  const cur = st.data ? ({ ...st.data, ...s } as AssetSettingsDto) : undefined;
  async function add() {
    try { await api(`${base}/families/`, { method: "POST", body: f }); setF(blank); reload(); setMsg({ kind: "ok", text: "Famille ajoutée." }); } catch (e) { fail(e); }
  }
  async function toggle(x: AssetFamilyDto) { try { await api(`${base}/families/${x.id}/`, { method: "PUT", body: { is_active: !x.is_active } }); reload(); } catch (e) { fail(e); } }
  async function saveSettings() {
    try { await api(`${base}/settings/`, { method: "PUT", body: cur }); setS({}); st.reload(); setMsg({ kind: "ok", text: "Paramètres enregistrés." }); } catch (e) { fail(e); }
  }
  return (
    <div>
      <p className="muted small">Ces paramètres sont des <b>données</b> à valider par l'expert-comptable : aucun taux ni compte n'est imposé par l'application (voir docs/OPEN_QUESTIONS.md).</p>
      <table className="grid" data-testid="fam-list">
        <thead><tr><th>Code</th><th>Intitulé</th><th>Durée par défaut</th><th>Immobilisation</th><th>Amortissement</th><th>Dotation</th><th>Valable depuis</th><th>Actif</th></tr></thead>
        <tbody>{fams.map((x) => (
          <tr key={x.id}><td>{x.code}</td><td>{x.label}</td><td>{x.default_duration_years ?? ""}</td><td>{x.asset_account}</td><td>{x.depreciation_account}</td><td>{x.expense_account}</td><td>{fd(x.valid_from)}</td>
            <td><input type="checkbox" checked={x.is_active} disabled={!canEdit} aria-label={`Actif ${x.code}`} onChange={() => toggle(x)} /></td></tr>))}
          {!fams.length && <tr><td colSpan={8} className="muted">Aucune famille : créez-en une avant la première fiche.</td></tr>}</tbody>
      </table>
      {canEdit && (
        <div className="card"><h3>Nouvelle famille</h3>
          <div className="toolbar">
            <Field label="Code"><input value={f.code} onChange={set("code")} size={8} data-testid="ff-code" /></Field>
            <Field label="Intitulé"><input value={f.label} onChange={set("label")} data-testid="ff-label" /></Field>
            <Field label="Durée (ans)"><input value={f.default_duration_years} onChange={set("default_duration_years")} size={4} data-testid="ff-duration" /></Field>
            <Field label="Cpt immobilisation"><input value={f.asset_account} onChange={set("asset_account")} size={8} data-testid="ff-asset" /></Field>
            <Field label="Cpt amortissement"><input value={f.depreciation_account} onChange={set("depreciation_account")} size={8} data-testid="ff-dep" /></Field>
            <Field label="Cpt dotation"><input value={f.expense_account} onChange={set("expense_account")} size={8} data-testid="ff-exp" /></Field>
            <Field label="Valable depuis"><input type="date" value={f.valid_from} onChange={set("valid_from")} /></Field>
            <button className="primary" onClick={add} data-testid="ff-add">Ajouter</button>
          </div></div>
      )}
      {cur && (
        <div className="card"><h3>Paramètres des immobilisations</h3>
          <div className="toolbar">
            <Field label="Prorata de la première année" hint="Convention provisoire à confirmer">
              <select value={cur.prorata_convention} disabled={!canEdit} onChange={(e) => setS({ ...s, prorata_convention: e.target.value })} data-testid="st-prorata">
                {cur.prorata_choices.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}</select></Field>
            <Field label="Cpt produit de cession"><input size={8} value={cur.disposal_proceeds_account} disabled={!canEdit} onChange={(e) => setS({ ...s, disposal_proceeds_account: e.target.value })} data-testid="st-proceeds" /></Field>
            <Field label="Cpt VNA cédées"><input size={8} value={cur.disposal_nbv_account} disabled={!canEdit} onChange={(e) => setS({ ...s, disposal_nbv_account: e.target.value })} data-testid="st-nbv" /></Field>
            <Field label="Cpt créances sur cessions"><input size={8} value={cur.disposal_receivable_account} disabled={!canEdit} onChange={(e) => setS({ ...s, disposal_receivable_account: e.target.value })} data-testid="st-recv" /></Field>
            {canEdit && <button className="primary" onClick={saveSettings} data-testid="st-save">Enregistrer</button>}
          </div></div>
      )}
    </div>
  );
}
