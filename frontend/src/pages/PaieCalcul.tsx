import { FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field } from "../components/common";
import { apiToCents, formatCents } from "../lib/money";
import { PERIOD_STATUS_LABEL, sumPayslips, type PayslipSummary } from "../lib/payroll";
import { useFetch } from "../lib/useFetch";

interface Period { id: string; year: number; month: number; label: string; start_date: string; end_date: string; status: string; entry_id: string; payslips_count: number }
interface VarRow {
  employee_id: string; matricule: string; employee_name: string; worked_days: string; unpaid_absence_days: string;
  paid_leave_days: string; overtime_25_hours: string; overtime_50_hours: string; overtime_100_hours: string;
  bonus_taxable: string; bonus_exempt: string; advance_deduction: string; scheduled_advance: string;
  is_stc: boolean; stc_leave_indemnity: string; stc_severance_exempt: string; note: string;
}

const fm = (v: string) => formatCents(apiToCents(v));

export default function PaieCalcul() {
  const { company, can } = useApp();
  const base = `/companies/${company?.id}/payroll`;
  const now = new Date();
  const [year, setYear] = useState(now.getFullYear());
  const [month, setMonth] = useState(now.getMonth() + 1);
  const [selId, setSelId] = useState("");
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [explain, setExplain] = useState<PayslipSummary | null>(null);

  const periods = useFetch(() => (company && can("payroll") ? api<Period[]>(`${base}/periods/?year=${year}`) : Promise.resolve([])), [company?.id, year]);
  const vars = useFetch(() => (company && selId ? api<VarRow[]>(`${base}/periods/${selId}/variables/`) : Promise.resolve([])), [company?.id, selId]);
  const slips = useFetch(() => (company && selId ? api<PayslipSummary[]>(`${base}/periods/${selId}/payslips/`) : Promise.resolve([])), [company?.id, selId]);
  const [edits, setEdits] = useState<Record<string, Partial<VarRow>>>({});

  if (!can("payroll")) return <Banner kind="error">Accès refusé : le droit « payroll » (paie) est requis.</Banner>;
  const fail = (e: unknown) => setMsg({ kind: "error", text: (e as Error).message });
  const cur = periods.data?.find((p) => p.id === selId) ?? null;
  const locked = cur ? (cur.status === "VALIDATED" || cur.status === "POSTED") : false;
  const tots = sumPayslips(slips.data ?? []);

  async function openMonth(e: FormEvent) {
    e.preventDefault(); setMsg(null);
    try { const p = await api<Period>(`${base}/periods/`, { method: "POST", body: { year, month } }); periods.reload(); setSelId(p.id); }
    catch (err) { fail(err); }
  }
  async function saveVar(v: VarRow) {
    setMsg(null);
    try {
      await api(`${base}/periods/${selId}/variables/`, { method: "PUT", body: { ...v, ...(edits[v.employee_id] ?? {}) } });
      setMsg({ kind: "ok", text: `Variables enregistrées pour ${v.employee_name}.` }); vars.reload();
    } catch (err) { fail(err); }
  }
  async function calculate() {
    setMsg(null);
    try { await api(`${base}/periods/${selId}/calculate/`, { method: "POST", body: {} }); setMsg({ kind: "ok", text: "Paie calculée (brouillons)." }); periods.reload(); slips.reload(); }
    catch (err) { fail(err); }
  }
  async function validate() {
    if (!window.confirm("Valider la période de paie ? Les bulletins deviendront immuables et les échéances d'avances seront décomptées.")) return;
    setMsg(null);
    try { await api(`${base}/periods/${selId}/validate/`, { method: "POST", body: {} }); setMsg({ kind: "ok", text: "Période de paie validée." }); periods.reload(); slips.reload(); }
    catch (err) { fail(err); }
  }
  async function postEntry() {
    setMsg(null);
    try {
      const r = await api<{ entry_id: string }>(`${base}/periods/${selId}/post/`, { method: "POST", body: {} });
      setMsg({ kind: "ok", text: `Écriture comptable de paie générée en brouillon (${r.entry_id.slice(0, 8)}).` }); periods.reload();
    } catch (err) { fail(err); }
  }
  async function stubExport(kind: "cnss" | "ir") {
    setMsg(null);
    try {
      if (kind === "cnss") await api(`${base}/periods/${selId}/export/cnss/`, { method: "POST", body: {} });
      else await api(`${base}/export/simpl-ir/`, { method: "POST", body: { year } });
    } catch (err) { fail(err); }
  }

  const rowVal = (v: VarRow, k: keyof VarRow) => (edits[v.employee_id]?.[k] ?? v[k]) as string;
  const setVal = (empId: string, k: keyof VarRow, val: string | boolean) =>
    setEdits((e) => ({ ...e, [empId]: { ...(e[empId] ?? {}), [k]: val } }));

  return (
    <div>
      <h2>Paie — Variables, calcul, comptabilisation & exports</h2>
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}

      <form className="toolbar card" onSubmit={openMonth}>
        <Field label="Année"><input type="number" value={year} onChange={(e) => setYear(Number(e.target.value))} style={{ width: 85 }} /></Field>
        <Field label="Mois"><select value={month} onChange={(e) => setMonth(Number(e.target.value))}>
          {[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12].map((m) => <option key={m} value={m}>{String(m).padStart(2, "0")}</option>)}
        </select></Field>
        <button className="primary" data-testid="period-open">Ouvrir / créer le mois</button>
      </form>

      <table className="grid" data-testid="periods-table">
        <thead><tr><th>Période</th><th>Du</th><th>Au</th><th>Statut</th><th className="num">Bulletins</th><th>Écriture</th><th></th></tr></thead>
        <tbody>
          {(periods.data ?? []).map((p) => (
            <tr key={p.id} className={selId === p.id ? "selected" : ""}>
              <td><b>{p.label}</b></td><td>{p.start_date}</td><td>{p.end_date}</td>
              <td><span className="badge">{PERIOD_STATUS_LABEL[p.status] ?? p.status}</span></td>
              <td className="num">{p.payslips_count}</td>
              <td>{p.entry_id ? <Link to={`/compta/ecritures?open=${p.entry_id}`} data-testid="paie-entry-link">Voir l'écriture</Link> : "—"}</td>
              <td><button onClick={() => { setSelId(p.id); setExplain(null); }} data-testid={`open-p-${p.month}`}>Ouvrir</button></td>
            </tr>
          ))}
          {!periods.data?.length && <tr><td colSpan={7} className="muted">Aucune période créée pour {year}.</td></tr>}
        </tbody>
      </table>

      {cur && (
        <div style={{ marginTop: 14 }}>
          <div className="toolbar">
            <h3 style={{ margin: 0 }}>Période {cur.label} ({PERIOD_STATUS_LABEL[cur.status]})</h3>
            {!locked && <button className="primary" onClick={calculate} data-testid="paie-calc">Calculer la paie</button>}
            {cur.status === "CALCULATED" && <button className="primary" onClick={validate} data-testid="paie-validate">Valider la période</button>}
            {cur.status === "VALIDATED" && <button className="primary" onClick={postEntry} data-testid="paie-post">Comptabiliser (journal PAI)</button>}
            {cur.entry_id && <Link className="btn" to={`/compta/ecritures?open=${cur.entry_id}`}>Écriture comptable</Link>}
          </div>

          <h4>1. Variables du mois</h4>
          <table className="grid" data-testid="vars-table">
            <thead><tr><th>Salarié</th><th>Abs. NP (j)</th><th>HS 25%</th><th>HS 50%</th><th>HS 100%</th><th>Prime imp.</th><th>Ind. exo</th><th>Avance (auto)</th><th></th></tr></thead>
            <tbody>
              {(vars.data ?? []).map((v) => (
                <tr key={v.employee_id}>
                  <td>{v.matricule} — {v.employee_name}</td>
                  <td><input size={4} disabled={locked} value={rowVal(v, "unpaid_absence_days")} onChange={(e) => setVal(v.employee_id, "unpaid_absence_days", e.target.value)} /></td>
                  <td><input size={4} disabled={locked} value={rowVal(v, "overtime_25_hours")} onChange={(e) => setVal(v.employee_id, "overtime_25_hours", e.target.value)} /></td>
                  <td><input size={4} disabled={locked} value={rowVal(v, "overtime_50_hours")} onChange={(e) => setVal(v.employee_id, "overtime_50_hours", e.target.value)} /></td>
                  <td><input size={4} disabled={locked} value={rowVal(v, "overtime_100_hours")} onChange={(e) => setVal(v.employee_id, "overtime_100_hours", e.target.value)} /></td>
                  <td><input size={6} disabled={locked} value={rowVal(v, "bonus_taxable")} onChange={(e) => setVal(v.employee_id, "bonus_taxable", e.target.value)} /></td>
                  <td><input size={6} disabled={locked} value={rowVal(v, "bonus_exempt")} onChange={(e) => setVal(v.employee_id, "bonus_exempt", e.target.value)} /></td>
                  <td><input size={6} disabled={locked} placeholder={v.scheduled_advance} value={rowVal(v, "advance_deduction")} onChange={(e) => setVal(v.employee_id, "advance_deduction", e.target.value)} /></td>
                  <td>{!locked && <button onClick={() => saveVar(v)}>Enregistrer</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>

          <h4 style={{ marginTop: 14 }}>2. Aperçu des bulletins calculés</h4>
          <table className="grid" data-testid="slips-table">
            <thead><tr><th>Salarié</th><th className="num">Brut</th><th className="num">CNSS</th><th className="num">AMO</th><th className="num">Frais pro</th><th className="num">Net imp.</th><th className="num">IR net</th><th className="num">Avances</th><th className="num">Net à payer</th><th className="num">Coût emp.</th><th></th></tr></thead>
            <tbody>
              {(slips.data ?? []).map((s) => (
                <tr key={s.id}>
                  <td>{s.matricule} — {s.employee_name}</td>
                  <td className="num">{fm(s.gross_salary)}</td><td className="num">{fm(s.cnss_employee)}</td>
                  <td className="num">{fm(s.amo_employee)}</td><td className="num">{fm(s.frais_pro)}</td>
                  <td className="num">{fm(s.net_taxable)}</td><td className="num">{fm(s.ir_net)}</td>
                  <td className="num">{fm(s.advances_deducted)}</td>
                  <td className="num"><b>{fm(s.net_to_pay)}</b></td><td className="num">{fm(s.employer_cost)}</td>
                  <td className="actions">
                    <button onClick={() => setExplain(s)}>Détail</button>
                    <a className="btn" href={`/api${base}/payslips/${s.id}/pdf/`}>PDF</a>
                  </td>
                </tr>
              ))}
              {!slips.data?.length && <tr><td colSpan={11} className="muted">Cliquez sur « Calculer la paie ».</td></tr>}
            </tbody>
            {(slips.data?.length ?? 0) > 0 && (
              <tfoot>
                <tr><th>Total ({slips.data!.length})</th><th className="num">{formatCents(tots.gross)}</th><th colSpan={4}></th>
                  <th className="num">{formatCents(tots.ir)}</th><th></th><th className="num">{formatCents(tots.net)}</th><th className="num">{formatCents(tots.cost)}</th><th></th></tr>
              </tfoot>
            )}
          </table>

          {explain && (
            <div className="card" style={{ marginTop: 10 }} data-testid="slip-explain">
              <div className="card-title"><h3>Explication du calcul — {explain.employee_name}</h3><button onClick={() => setExplain(null)}>Fermer</button></div>
              <p className="small">
                Jours : <b>{explain.breakdown.days_ratio}</b> · Ancienneté : <b>{explain.breakdown.years_service} an(s) ({explain.breakdown.anciennete_rate}%)</b> ·
                Base CNSS plafonnée : <b>{fm(explain.cnss_base)}</b> · Frais pro ({explain.breakdown.fp_rate}%, plafond {fm(String(explain.breakdown.fp_monthly_cap ?? "0.00"))}) : <b>{fm(explain.frais_pro)}</b> ·
                IR tranche {explain.breakdown.ir_bracket_rate}% ({explain.breakdown.ir_method}) : brut {fm(explain.ir_gross)} − déduction famille ({explain.breakdown.family_persons} pers.) {fm(explain.family_deduction)} = <b>{fm(explain.ir_net)}</b>.
              </p>
            </div>
          )}

          <h4 style={{ marginTop: 14 }}>3. Exports & déclarations</h4>
          <div className="toolbar">
            <a className="btn" href={`/api${base}/periods/${cur.id}/reports/journal/?format=pdf`}>Journal de paie (PDF)</a>
            <a className="btn" href={`/api${base}/periods/${cur.id}/reports/journal/?format=xlsx`}>Journal (Excel)</a>
            <a className="btn" href={`/api${base}/periods/${cur.id}/reports/recap/?format=pdf`}>État récapitulatif (PDF)</a>
            <a className="btn" href={`/api${base}/periods/${cur.id}/reports/virement/?format=csv`}>Ordre de virement (CSV)</a>
            <a className="btn" href={`/api${base}/periods/${cur.id}/reports/virement/?format=pdf`}>Ordre de virement (PDF)</a>
            <a className="btn" href={`/api${base}/periods/${cur.id}/reports/ir/?format=pdf`}>État mensuel IR (PDF)</a>
            <button onClick={() => stubExport("cnss")} data-testid="stub-cnss">Export CNSS Damancom (BDS)</button>
            <button onClick={() => stubExport("ir")} data-testid="stub-ir">Export Simpl-IR (9421)</button>
          </div>
        </div>
      )}
    </div>
  );
}
