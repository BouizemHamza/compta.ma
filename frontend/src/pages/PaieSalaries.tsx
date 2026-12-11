import { FormEvent, useState } from "react";
import { api } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field } from "../components/common";
import { apiToCents, formatCents } from "../lib/money";
import { useFetch } from "../lib/useFetch";

interface Elem { id: string; code: string; label: string; kind: string; amount: string; formula: string; is_taxable: boolean; is_cnss_subject: boolean }
interface Emp {
  id: string; matricule: string; first_name: string; last_name: string; full_name: string; cin: string; cnss_number: string;
  hire_date: string; termination_date: string | null; contract_type: string; family_status: string; dependents_count: number;
  bank_name: string; rib: string; base_salary: string; cimr_rate_employee: string; cimr_rate_employer: string; is_active: boolean;
  elements: Elem[];
}
interface Adv { id: string; employee_id: string; employee_name: string; kind: string; label: string; grant_date: string; total_amount: string; monthly_installment: string; remaining_amount: string; start_year: number; start_month: number; is_active: boolean }
interface SimRes { target_net: string; base_salary: string; achieved_net: string; diff: string; within_tolerance: boolean; gross_salary: string; cnss_employee: string; amo_employee: string; ir_net: string; employer_cost: string; parameter_set_status: string }

const fm = (v: string) => formatCents(apiToCents(v));

export default function PaieSalaries() {
  const { company, can } = useApp();
  const base = `/companies/${company?.id}/payroll`;
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const emps = useFetch(() => (company && can("payroll") ? api<Emp[]>(`${base}/employees/`) : Promise.resolve([])), [company?.id]);
  const advs = useFetch(() => (company && can("payroll") ? api<Adv[]>(`${base}/advances/`) : Promise.resolve([])), [company?.id]);

  const blank = { matricule: "", first_name: "", last_name: "", cin: "", cnss_number: "", hire_date: new Date().toISOString().slice(0, 10), contract_type: "CDI", family_status: "CELIBATAIRE", dependents_count: "0", bank_name: "", rib: "", base_salary: "5000.00", cimr_rate_employee: "0.00", cimr_rate_employer: "0.00" };
  const [form, setForm] = useState(blank);
  const [selEmp, setSelEmp] = useState<string>("");
  const [elForm, setElForm] = useState({ code: "", label: "", kind: "PRIME", amount: "0.00", formula: "", is_taxable: true, is_cnss_subject: true });
  const [advForm, setAdvForm] = useState({ employee: "", kind: "AVANCE", label: "Avance sur salaire", grant_date: new Date().toISOString().slice(0, 10), total_amount: "", monthly_installment: "" });
  const [simIn, setSimIn] = useState({ target_net: "8000.00", dependents_count: "0", cimr_rate_employee: "0" });
  const [simOut, setSimOut] = useState<SimRes | null>(null);

  if (!can("payroll")) return <Banner kind="error">Accès refusé : le droit « payroll » (paie) est requis.</Banner>;
  const fail = (e: unknown) => setMsg({ kind: "error", text: (e as Error).message });

  async function addEmp(e: FormEvent) {
    e.preventDefault(); setMsg(null);
    try { await api(`${base}/employees/`, { method: "POST", body: form }); setForm(blank); setMsg({ kind: "ok", text: "Salarié enregistré." }); emps.reload(); }
    catch (err) { fail(err); }
  }
  async function addElement(e: FormEvent) {
    e.preventDefault(); setMsg(null);
    try { await api(`${base}/employees/${selEmp}/elements/`, { method: "POST", body: elForm }); setElForm({ code: "", label: "", kind: "PRIME", amount: "0.00", formula: "", is_taxable: true, is_cnss_subject: true }); setMsg({ kind: "ok", text: "Rubrique ajoutée." }); emps.reload(); }
    catch (err) { fail(err); }
  }
  async function delElement(id: string) {
    try { await api(`${base}/elements/${id}/`, { method: "DELETE" }); emps.reload(); } catch (err) { fail(err); }
  }
  async function addAdv(e: FormEvent) {
    e.preventDefault(); setMsg(null);
    try { await api(`${base}/advances/`, { method: "POST", body: advForm }); setAdvForm({ ...advForm, total_amount: "", monthly_installment: "" }); setMsg({ kind: "ok", text: "Avance / prêt enregistré." }); advs.reload(); }
    catch (err) { fail(err); }
  }
  async function runSim(e: FormEvent) {
    e.preventDefault(); setMsg(null);
    try { setSimOut(await api<SimRes>(`${base}/simulate/net-to-gross/`, { method: "POST", body: simIn })); }
    catch (err) { fail(err); }
  }

  const chosen = emps.data?.find((x) => x.id === selEmp) ?? null;

  return (
    <div>
      <h2>Paie — Salariés & contrats</h2>
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}

      <table className="grid" data-testid="emp-table">
        <thead><tr><th>Matricule</th><th>Nom & prénom</th><th>CIN</th><th>CNSS</th><th>Embauche</th><th>Contrat</th><th>Pers. charge</th><th className="num">Base (MAD)</th><th>CIMR</th><th></th></tr></thead>
        <tbody>
          {(emps.data ?? []).map((e) => (
            <tr key={e.id} className={selEmp === e.id ? "selected" : ""}>
              <td><b>{e.matricule}</b></td><td>{e.full_name}</td><td>{e.cin}</td><td>{e.cnss_number}</td>
              <td>{e.hire_date}</td><td>{e.contract_type}</td><td className="num">{e.dependents_count}</td>
              <td className="num">{fm(e.base_salary)}</td><td>{e.cimr_rate_employee}% / {e.cimr_rate_employer}%</td>
              <td><button onClick={() => setSelEmp(selEmp === e.id ? "" : e.id)}>Rubriques ({e.elements.length})</button></td>
            </tr>
          ))}
          {!emps.data?.length && <tr><td colSpan={10} className="muted">Aucun salarié.</td></tr>}
        </tbody>
      </table>

      {chosen && (
        <div className="card" style={{ marginTop: 12 }}>
          <h3>Rubriques récurrentes — {chosen.full_name}</h3>
          <table className="grid">
            <thead><tr><th>Code</th><th>Libellé</th><th>Nature</th><th className="num">Montant / Formule</th><th>IR</th><th>CNSS</th><th></th></tr></thead>
            <tbody>
              {chosen.elements.map((el) => (
                <tr key={el.id}><td>{el.code}</td><td>{el.label}</td><td>{el.kind}</td><td className="num">{el.formula || fm(el.amount)}</td>
                  <td>{el.is_taxable ? "Oui" : "Non"}</td><td>{el.is_cnss_subject ? "Oui" : "Non"}</td>
                  <td><button onClick={() => delElement(el.id)}>✕</button></td></tr>
              ))}
              {!chosen.elements.length && <tr><td colSpan={7} className="muted">Aucune rubrique complémentaire.</td></tr>}
            </tbody>
          </table>
          <form className="toolbar" onSubmit={addElement}>
            <Field label="Code"><input value={elForm.code} size={8} onChange={(e) => setElForm({ ...elForm, code: e.target.value.toUpperCase() })} required /></Field>
            <Field label="Libellé"><input value={elForm.label} onChange={(e) => setElForm({ ...elForm, label: e.target.value })} required /></Field>
            <Field label="Nature"><select value={elForm.kind} onChange={(e) => setElForm({ ...elForm, kind: e.target.value })}>
              <option value="PRIME">Prime</option><option value="INDEMNITE">Indemnité</option><option value="AVANTAGE">Avantage</option><option value="RETENUE">Retenue</option>
            </select></Field>
            <Field label="Montant"><input value={elForm.amount} size={8} onChange={(e) => setElForm({ ...elForm, amount: e.target.value })} /></Field>
            <Field label="Formule (optionnel, ex. BASE * 0.1)"><input value={elForm.formula} size={18} onChange={(e) => setElForm({ ...elForm, formula: e.target.value })} /></Field>
            <label className="check"><input type="checkbox" checked={elForm.is_taxable} onChange={(e) => setElForm({ ...elForm, is_taxable: e.target.checked })} /> IR</label>
            <label className="check"><input type="checkbox" checked={elForm.is_cnss_subject} onChange={(e) => setElForm({ ...elForm, is_cnss_subject: e.target.checked })} /> CNSS</label>
            <button className="primary">Ajouter</button>
          </form>
        </div>
      )}

      <form className="card form-grid" style={{ marginTop: 12 }} onSubmit={addEmp}>
        <h3 style={{ gridColumn: "1/-1" }}>Nouveau salarié</h3>
        <Field label="Matricule"><input value={form.matricule} onChange={(e) => setForm({ ...form, matricule: e.target.value })} required data-testid="emp-mat" /></Field>
        <Field label="Nom"><input value={form.last_name} onChange={(e) => setForm({ ...form, last_name: e.target.value })} required data-testid="emp-last" /></Field>
        <Field label="Prénom"><input value={form.first_name} onChange={(e) => setForm({ ...form, first_name: e.target.value })} required data-testid="emp-first" /></Field>
        <Field label="CIN"><input value={form.cin} onChange={(e) => setForm({ ...form, cin: e.target.value })} /></Field>
        <Field label="N° CNSS"><input value={form.cnss_number} onChange={(e) => setForm({ ...form, cnss_number: e.target.value })} /></Field>
        <Field label="Date d'embauche"><input type="date" value={form.hire_date} onChange={(e) => setForm({ ...form, hire_date: e.target.value })} required /></Field>
        <Field label="Contrat"><select value={form.contract_type} onChange={(e) => setForm({ ...form, contract_type: e.target.value })}><option>CDI</option><option>CDD</option><option>ANAPEC</option><option>STAGE</option></select></Field>
        <Field label="Pers. à charge"><input type="number" min={0} max={10} value={form.dependents_count} onChange={(e) => setForm({ ...form, dependents_count: e.target.value })} /></Field>
        <Field label="Salaire de base (MAD)"><input value={form.base_salary} onChange={(e) => setForm({ ...form, base_salary: e.target.value })} required data-testid="emp-base" /></Field>
        <Field label="CIMR sal. %"><input value={form.cimr_rate_employee} onChange={(e) => setForm({ ...form, cimr_rate_employee: e.target.value })} /></Field>
        <Field label="CIMR pat. %"><input value={form.cimr_rate_employer} onChange={(e) => setForm({ ...form, cimr_rate_employer: e.target.value })} /></Field>
        <Field label="Banque"><input value={form.bank_name} onChange={(e) => setForm({ ...form, bank_name: e.target.value })} /></Field>
        <Field label="RIB"><input value={form.rib} onChange={(e) => setForm({ ...form, rib: e.target.value })} /></Field>
        <div className="toolbar"><button className="primary" data-testid="emp-add">Enregistrer le salarié</button></div>
      </form>

      <div className="two-cols" style={{ marginTop: 12 }}>
        <div className="card">
          <h3>Avances & prêts en cours</h3>
          <table className="grid">
            <thead><tr><th>Salarié</th><th>Libellé</th><th className="num">Total</th><th className="num">Mensualité</th><th className="num">Reste</th></tr></thead>
            <tbody>
              {(advs.data ?? []).map((a) => (
                <tr key={a.id}><td>{a.employee_name}</td><td>{a.label}</td><td className="num">{fm(a.total_amount)}</td><td className="num">{fm(a.monthly_installment)}</td><td className="num">{fm(a.remaining_amount)}</td></tr>
              ))}
              {!advs.data?.length && <tr><td colSpan={5} className="muted">Aucune avance ou prêt.</td></tr>}
            </tbody>
          </table>
          <form className="toolbar" onSubmit={addAdv}>
            <Field label="Salarié"><select value={advForm.employee} onChange={(e) => setAdvForm({ ...advForm, employee: e.target.value })} required>
              <option value="">—</option>{emps.data?.map((e) => <option key={e.id} value={e.id}>{e.full_name}</option>)}
            </select></Field>
            <Field label="Total"><input value={advForm.total_amount} size={8} onChange={(e) => setAdvForm({ ...advForm, total_amount: e.target.value })} required /></Field>
            <Field label="Mensualité"><input value={advForm.monthly_installment} size={8} onChange={(e) => setAdvForm({ ...advForm, monthly_installment: e.target.value })} required /></Field>
            <button className="primary">Ajouter</button>
          </form>
        </div>

        <div className="card">
          <h3>Simulateur inversé Net → Brut</h3>
          <form className="toolbar" onSubmit={runSim}>
            <Field label="Net cible (MAD)"><input value={simIn.target_net} size={10} onChange={(e) => setSimIn({ ...simIn, target_net: e.target.value })} data-testid="sim-net" /></Field>
            <Field label="Pers. à charge"><input type="number" min={0} max={6} value={simIn.dependents_count} onChange={(e) => setSimIn({ ...simIn, dependents_count: e.target.value })} /></Field>
            <button className="primary" data-testid="sim-run">Simuler</button>
          </form>
          {simOut && (
            <div data-testid="sim-result" className="small">
              <p><b>Salaire brut estimé : {fm(simOut.base_salary)} MAD</b> → Net obtenu : {fm(simOut.achieved_net)} MAD (écart {simOut.diff})</p>
              <p className="muted">CNSS sal. {fm(simOut.cnss_employee)} · AMO sal. {fm(simOut.amo_employee)} · IR {fm(simOut.ir_net)} · Coût employeur {fm(simOut.employer_cost)}</p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
