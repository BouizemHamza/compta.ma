import { FormEvent, useState } from "react";
import { api } from "../api";
import { useApp } from "../AppContext";
import { Banner, Field } from "../components/common";
import ReportView from "../components/ReportView";
import { useFetch } from "../lib/useFetch";
import type { AnalyticAxisDto, VentilationKeyDto } from "../types";

export default function Analytique() {
  const { company, can } = useApp();
  const manage = can("manage_master_data");
  const base = `/companies/${company?.id}/analytic`;
  const [tab, setTab] = useState<"balance" | "ledger" | "setup">("balance");
  const [axis, setAxis] = useState("");
  const [section, setSection] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  const axes = useFetch(() => (company ? api<AnalyticAxisDto[]>(`${base}/axes/`) : Promise.resolve([])), [company?.id]);
  const keys = useFetch(() => (company ? api<VentilationKeyDto[]>(`${base}/keys/`) : Promise.resolve([])), [company?.id]);

  // setup forms
  const [axForm, setAxForm] = useState({ code: "", label: "" });
  const [secForm, setSecForm] = useState({ axis: "", code: "", label: "" });
  const [keyForm, setKeyForm] = useState({ axis: "", code: "", label: "", lines: [{ section: "", percentage: "50" }, { section: "", percentage: "50" }] });

  const allSections = (axes.data ?? []).flatMap((a) => a.sections);
  const filteredSections = axis ? allSections.filter((s) => s.axis_id === axis) : allSections;
  const fail = (e: unknown) => setMsg({ kind: "error", text: (e as Error).message });

  async function addAxis(e: FormEvent) {
    e.preventDefault(); setMsg(null);
    try { await api(`${base}/axes/`, { method: "POST", body: axForm }); setAxForm({ code: "", label: "" }); setMsg({ kind: "ok", text: "Axe analytique créé." }); axes.reload(); }
    catch (err) { fail(err); }
  }
  async function addSection(e: FormEvent) {
    e.preventDefault(); setMsg(null);
    try { await api(`${base}/sections/`, { method: "POST", body: secForm }); setSecForm({ ...secForm, code: "", label: "" }); setMsg({ kind: "ok", text: "Section analytique créée." }); axes.reload(); }
    catch (err) { fail(err); }
  }
  async function addKey(e: FormEvent) {
    e.preventDefault(); setMsg(null);
    try {
      await api(`${base}/keys/`, { method: "POST", body: { axis: keyForm.axis, code: keyForm.code, label: keyForm.label, lines: keyForm.lines.filter((l) => l.section) } });
      setKeyForm({ axis: keyForm.axis, code: "", label: "", lines: [{ section: "", percentage: "50" }, { section: "", percentage: "50" }] });
      setMsg({ kind: "ok", text: "Clé de ventilation créée." }); keys.reload();
    } catch (err) { fail(err); }
  }
  async function delKey(id: string) {
    try { await api(`${base}/keys/${id}/`, { method: "DELETE" }); keys.reload(); } catch (err) { fail(err); }
  }

  return (
    <div>
      <h2>Comptabilité analytique</h2>
      <div className="tabs">
        <button className={tab === "balance" ? "active" : ""} onClick={() => setTab("balance")} data-testid="tab-an-bal">Balance analytique</button>
        <button className={tab === "ledger" ? "active" : ""} onClick={() => setTab("ledger")} data-testid="tab-an-gl">Grand livre analytique</button>
        <button className={tab === "setup" ? "active" : ""} onClick={() => setTab("setup")} data-testid="tab-an-setup">Axes, sections & clés</button>
      </div>
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}

      {tab === "balance" && (
        <ReportView path="analytic-balance" params={{ axis, date_from: from, date_to: to }}>
          <label>Axe<select value={axis} onChange={(e) => { setAxis(e.target.value); setSection(""); }} data-testid="an-axis">
            <option value="">Tous les axes</option>
            {axes.data?.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.label}</option>)}
          </select></label>
          <label>Du<input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
          <label>Au<input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>
        </ReportView>
      )}

      {tab === "ledger" && (
        <ReportView path="analytic-ledger" params={{ axis, section, date_from: from, date_to: to }}>
          <label>Axe<select value={axis} onChange={(e) => { setAxis(e.target.value); setSection(""); }}>
            <option value="">Tous</option>
            {axes.data?.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.label}</option>)}
          </select></label>
          <label>Section<select value={section} onChange={(e) => setSection(e.target.value)}>
            <option value="">Toutes</option>
            {filteredSections.map((s) => <option key={s.id} value={s.id}>{s.axis_code} / {s.code} — {s.label}</option>)}
          </select></label>
          <label>Du<input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
          <label>Au<input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>
        </ReportView>
      )}

      {tab === "setup" && (
        <div>
          <h3>Axes et sections</h3>
          <table className="grid" data-testid="an-axes-table">
            <thead><tr><th>Axe</th><th>Intitulé</th><th>Sections</th></tr></thead>
            <tbody>
              {(axes.data ?? []).map((a) => (
                <tr key={a.id}>
                  <td><b>{a.code}</b></td><td>{a.label}</td>
                  <td>{a.sections.map((s) => `${s.code} (${s.label})`).join(" · ") || <span className="muted">Aucune section</span>}</td>
                </tr>
              ))}
              {!axes.data?.length && <tr><td colSpan={3} className="muted">Aucun axe analytique configuré.</td></tr>}
            </tbody>
          </table>
          {manage && (
            <div className="two-cols" style={{ marginTop: 12 }}>
              <form className="card" onSubmit={addAxis}>
                <h3>Nouvel axe analytique</h3>
                <div className="toolbar">
                  <Field label="Code"><input value={axForm.code} onChange={(e) => setAxForm({ ...axForm, code: e.target.value })} required data-testid="ax-code" /></Field>
                  <Field label="Intitulé"><input value={axForm.label} onChange={(e) => setAxForm({ ...axForm, label: e.target.value })} required data-testid="ax-label" /></Field>
                  <button className="primary" data-testid="ax-add">Ajouter</button>
                </div>
              </form>
              <form className="card" onSubmit={addSection}>
                <h3>Nouvelle section</h3>
                <div className="toolbar">
                  <Field label="Axe"><select value={secForm.axis} onChange={(e) => setSecForm({ ...secForm, axis: e.target.value })} required data-testid="sec-axis">
                    <option value="">—</option>{axes.data?.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.label}</option>)}
                  </select></Field>
                  <Field label="Code"><input value={secForm.code} onChange={(e) => setSecForm({ ...secForm, code: e.target.value })} required data-testid="sec-code" /></Field>
                  <Field label="Intitulé"><input value={secForm.label} onChange={(e) => setSecForm({ ...secForm, label: e.target.value })} required data-testid="sec-label" /></Field>
                  <button className="primary" data-testid="sec-add">Ajouter</button>
                </div>
              </form>
            </div>
          )}

          <h3 style={{ marginTop: 16 }}>Clés de ventilation (modèles en pourcentage)</h3>
          <table className="grid" data-testid="an-keys-table">
            <thead><tr><th>Code</th><th>Intitulé</th><th>Axe</th><th>Répartition</th><th></th></tr></thead>
            <tbody>
              {(keys.data ?? []).map((k) => (
                <tr key={k.id}>
                  <td><b>{k.code}</b></td><td>{k.label}</td><td>{k.axis_code}</td>
                  <td>{k.lines.map((l) => `${l.section_code} : ${l.percentage}%`).join(" · ")}</td>
                  <td>{manage && <button onClick={() => delKey(k.id)}>Supprimer</button>}</td>
                </tr>
              ))}
              {!keys.data?.length && <tr><td colSpan={5} className="muted">Aucune clé de ventilation.</td></tr>}
            </tbody>
          </table>
          {manage && (
            <form className="card" style={{ marginTop: 12 }} onSubmit={addKey}>
              <h3>Nouvelle clé de ventilation (somme = 100%)</h3>
              <div className="toolbar">
                <Field label="Axe"><select value={keyForm.axis} onChange={(e) => setKeyForm({ ...keyForm, axis: e.target.value })} required data-testid="vk-axis">
                  <option value="">—</option>{axes.data?.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.label}</option>)}
                </select></Field>
                <Field label="Code"><input value={keyForm.code} onChange={(e) => setKeyForm({ ...keyForm, code: e.target.value })} required data-testid="vk-code" /></Field>
                <Field label="Intitulé"><input value={keyForm.label} onChange={(e) => setKeyForm({ ...keyForm, label: e.target.value })} required data-testid="vk-label" /></Field>
              </div>
              {keyForm.lines.map((ln, idx) => (
                <div className="toolbar" key={idx}>
                  <Field label={`Section ${idx + 1}`}>
                    <select value={ln.section} onChange={(e) => setKeyForm({ ...keyForm, lines: keyForm.lines.map((x, j) => (j === idx ? { ...x, section: e.target.value } : x)) })} required>
                      <option value="">—</option>
                      {allSections.filter((s) => !keyForm.axis || s.axis_id === keyForm.axis).map((s) => <option key={s.id} value={s.id}>{s.code} — {s.label}</option>)}
                    </select>
                  </Field>
                  <Field label="%"><input value={ln.percentage} size={6} onChange={(e) => setKeyForm({ ...keyForm, lines: keyForm.lines.map((x, j) => (j === idx ? { ...x, percentage: e.target.value } : x)) })} required /></Field>
                </div>
              ))}
              <div className="toolbar">
                <button type="button" onClick={() => setKeyForm({ ...keyForm, lines: [...keyForm.lines, { section: "", percentage: "" }] })}>+ Ligne</button>
                <button className="primary" data-testid="vk-add">Enregistrer la clé</button>
              </div>
            </form>
          )}
        </div>
      )}
    </div>
  );
}
