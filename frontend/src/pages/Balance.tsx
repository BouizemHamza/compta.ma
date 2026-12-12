import { useState } from "react";
import { Link } from "react-router-dom";
import { api, qs } from "../api";
import { useApp } from "../AppContext";
import { apiToCents, formatCents } from "../lib/money";
import { useFetch } from "../lib/useFetch";
import type { TrialBalance } from "../types";

const fm = (v: string) => (apiToCents(v) === 0 ? "" : formatCents(apiToCents(v)));

export default function Balance() {
  const { company, fiscalYear, t } = useApp();
  const [cls, setCls] = useState("");
  const { data, error, loading } = useFetch(
    () => (company && fiscalYear ? api<TrialBalance>(`/companies/${company.id}/trial-balance/` + qs({ fiscal_year: fiscalYear.id })) : Promise.resolve(null)),
    [company?.id, fiscalYear?.id]);
  const rows = (data?.rows ?? []).filter((r) => !cls || r.code.startsWith(cls));

  function exportCsv() {
    const head = ["Compte", "Intitulé", "Débit", "Crédit", "Solde débiteur", "Solde créditeur"];
    const esc = (s: string) => `"${s.replace(/"/g, '""')}"`;
    const lines = [head.join(";")].concat(rows.map((r) =>
      [r.code, esc(r.label), r.debit.replace(".", ","), r.credit.replace(".", ","), r.solde_debiteur.replace(".", ","), r.solde_crediteur.replace(".", ",")].join(";")));
    const blob = new Blob(["﻿" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `balance_${fiscalYear?.start_date.slice(0, 4) ?? ""}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  return (
    <div>
      <h2>{t("Balance générale")}</h2>
      <div className="toolbar">
        <label>{t("Classe")}
          <select value={cls} onChange={(e) => setCls(e.target.value)}>
            <option value="">{t("Toutes")}</option>
            {[1, 2, 3, 4, 5, 6, 7, 8, 9].map((c) => <option key={c} value={c}>{t("Classe")} {c}</option>)}
          </select>
        </label>
        <button onClick={exportCsv} disabled={!rows.length}>{t("Exporter CSV")}</button>
      </div>
      {error && <div className="error" role="alert">{error}</div>}
      {loading && !data && <p className="muted">{t("Chargement…")}</p>}
      {data && (
        <table className="grid" data-testid="balance">
          <thead><tr><th>{t("Compte")}</th><th>{t("Intitulé")}</th><th className="num">{t("Débit")}</th><th className="num">{t("Crédit")}</th><th className="num">{t("Solde débiteur")}</th><th className="num">{t("Solde créditeur")}</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.code}><td><Link to={`/compta/grand-livre?account=${r.code}`} title="Voir le grand livre">{r.code}</Link></td><td>{r.label}</td><td className="num">{fm(r.debit)}</td><td className="num">{fm(r.credit)}</td><td className="num">{fm(r.solde_debiteur)}</td><td className="num">{fm(r.solde_crediteur)}</td></tr>
            ))}
            {!rows.length && <tr><td colSpan={6} className="muted">Aucune écriture validée.</td></tr>}
          </tbody>
          {!cls && (
            <tfoot><tr><th colSpan={2}>{t("Total")}</th><th className="num">{formatCents(apiToCents(data.totals.debit))}</th><th className="num">{formatCents(apiToCents(data.totals.credit))}</th><th className="num">{formatCents(apiToCents(data.totals.solde_debiteur))}</th><th className="num">{formatCents(apiToCents(data.totals.solde_crediteur))}</th></tr></tfoot>
          )}
        </table>
      )}
    </div>
  );
}
