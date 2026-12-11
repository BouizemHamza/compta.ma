import { useState } from "react";
import { api } from "../api";
import { useApp } from "../AppContext";
import { Banner } from "../components/common";
import { apiToCents, formatCents } from "../lib/money";
import { type PayslipSummary } from "../lib/payroll";
import { useFetch } from "../lib/useFetch";

interface Period { id: string; year: number; month: number; label: string; status: string }
interface SlipDetail extends PayslipSummary {
  ytd: Record<string, string>;
  lines: { id: string; code: string; label: string; category: string; base: string | null; rate: string | null; employee_amount: string; employer_amount: string }[];
}

const fm = (v: string) => formatCents(apiToCents(v));

export default function PaieBulletins() {
  const { company, can } = useApp();
  const base = `/companies/${company?.id}/payroll`;
  const [periodId, setPeriodId] = useState("");
  const [detail, setDetail] = useState<SlipDetail | null>(null);
  const [err, setErr] = useState("");

  const periods = useFetch(() => (company && can("payroll") ? api<Period[]>(`${base}/periods/`) : Promise.resolve([])), [company?.id]);
  const slips = useFetch(() => (company && periodId ? api<PayslipSummary[]>(`${base}/periods/${periodId}/payslips/`) : Promise.resolve([])), [company?.id, periodId]);

  if (!can("payroll")) return <Banner kind="error">Accès refusé : le droit « payroll » (paie) est requis.</Banner>;

  async function openSlip(id: string) {
    setErr("");
    try { setDetail(await api<SlipDetail>(`${base}/payslips/${id}/`)); } catch (e) { setErr((e as Error).message); }
  }

  return (
    <div>
      <h2>Paie — Bulletins de paie</h2>
      <p className="muted small">Chaque consultation ou téléchargement PDF d'un bulletin est journalisé dans la piste d'audit.</p>
      {err && <Banner kind="error">{err}</Banner>}
      <div className="toolbar">
        <label>Période
          <select value={periodId} onChange={(e) => { setPeriodId(e.target.value); setDetail(null); }} data-testid="bul-period">
            <option value="">— Choisir une période —</option>
            {periods.data?.map((p) => <option key={p.id} value={p.id}>{p.label} ({p.status})</option>)}
          </select>
        </label>
      </div>
      {periodId && (
        <table className="grid" data-testid="bul-list">
          <thead><tr><th>Matricule</th><th>Salarié</th><th>Statut</th><th className="num">Brut</th><th className="num">IR</th><th className="num">Net à payer</th><th></th></tr></thead>
          <tbody>
            {(slips.data ?? []).map((s) => (
              <tr key={s.id}>
                <td>{s.matricule}</td><td>{s.employee_name}</td><td>{s.status === "VALIDATED" ? "Validé" : "Brouillon"}</td>
                <td className="num">{fm(s.gross_salary)}</td><td className="num">{fm(s.ir_net)}</td><td className="num"><b>{fm(s.net_to_pay)}</b></td>
                <td className="actions">
                  <button onClick={() => openSlip(s.id)} data-testid={`bul-open-${s.matricule}`}>Consulter</button>
                  <a className="btn" href={`/api${base}/payslips/${s.id}/pdf/`}>Bulletin PDF</a>
                </td>
              </tr>
            ))}
            {!slips.data?.length && <tr><td colSpan={7} className="muted">Aucun bulletin sur cette période.</td></tr>}
          </tbody>
        </table>
      )}

      {detail && (
        <div className="card" style={{ marginTop: 14 }} data-testid="bul-detail">
          <div className="card-title">
            <h3>Bulletin {detail.period_label} — {detail.employee_name} ({detail.matricule})</h3>
            <a className="btn primary" href={`/api${base}/payslips/${detail.id}/pdf/`}>Télécharger PDF</a>
          </div>
          <table className="grid">
            <thead><tr><th>Code</th><th>Libellé</th><th className="num">Base</th><th className="num">Taux %</th><th className="num">Part salariale</th><th className="num">Part patronale</th></tr></thead>
            <tbody>
              {detail.lines.map((l) => (
                <tr key={l.id}>
                  <td>{l.code}</td><td>{l.label}</td>
                  <td className="num">{l.base ? fm(l.base) : ""}</td><td className="num">{l.rate ?? ""}</td>
                  <td className="num">{apiToCents(l.employee_amount) ? fm(l.employee_amount) : ""}</td>
                  <td className="num">{apiToCents(l.employer_amount) ? fm(l.employer_amount) : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="tiles" style={{ marginTop: 10 }}>
            <div className="tile"><span>Brut imposable</span><b>{fm(detail.gross_taxable)}</b></div>
            <div className="tile"><span>Frais professionnels</span><b>{fm(detail.frais_pro)}</b></div>
            <div className="tile"><span>Net imposable</span><b>{fm(detail.net_taxable)}</b></div>
            <div className="tile"><span>IR net</span><b>{fm(detail.ir_net)}</b></div>
            <div className="tile"><span>Net à payer</span><b className="ok">{fm(detail.net_to_pay)}</b></div>
            <div className="tile"><span>Cumul Net à payer (YTD)</span><b>{fm(detail.ytd.net_to_pay)}</b></div>
          </div>
        </div>
      )}
    </div>
  );
}
