import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, qs } from "../api";
import { useApp } from "../AppContext";
import { useFetch } from "../lib/useFetch";

interface CabinetCompanyRow {
  id: string;
  name: string;
  ice: string;
  cabinet_name: string;
  tva_regime: string;
  tva_periodicity: string;
  tva_only: boolean;
  pending_docs: { received: number; in_treatment: number; total: number };
  drafts: number;
  tva: {
    period_label: string;
    period_start: string;
    period_end: string;
    due_date: string;
    days_remaining: number;
    status: string;
    urgency: "OK" | "OVERDUE" | "SOON" | "UPCOMING";
    tva_due: string | null;
  };
  payroll: {
    restricted: boolean;
    active_employees: number | null;
    period_label: string;
    status: string;
    latest_period_label?: string;
    latest_period_status?: string;
  };
  needs_attention: boolean;
}

interface CabinetDashboardData {
  as_of: string;
  summary: {
    companies_count: number;
    total_pending_docs: number;
    total_drafts: number;
    tva_overdue: number;
    tva_due_soon: number;
    tva_pending: number;
    payroll_pending: number;
  };
  companies: CabinetCompanyRow[];
}

const TVA_STATUS_LABELS: Record<string, string> = {
  NOT_STARTED: "Non démarrée",
  DRAFT: "Brouillon",
  VALIDATED: "Validée (à déposer)",
  FILED: "Déposée",
};

const PAYROLL_STATUS_LABELS: Record<string, string> = {
  NOT_STARTED: "Non démarrée",
  OPEN: "Ouverte",
  CALCULATED: "Calculée",
  VALIDATED: "Validée",
  POSTED: "Comptabilisée",
  NO_EMPLOYEES: "Aucun salarié",
  RESTRICTED: "Restreint",
};

function fmtDate(iso: string) {
  return iso ? iso.split("-").reverse().join("/") : "—";
}

export default function CabinetDashboard() {
  const { setCompanyId, t } = useApp();
  const navigate = useNavigate();
  const [asOf, setAsOf] = useState("");
  const [search, setSearch] = useState("");
  const [onlyAttention, setOnlyAttention] = useState(false);
  const [tvaFilter, setTvaFilter] = useState<"ALL" | "OVERDUE" | "SOON" | "PENDING">("ALL");

  const { data, error, loading, reload } = useFetch(
    () => api<CabinetDashboardData>("/cabinet/dashboard/" + qs(asOf ? { as_of: asOf } : {})),
    [asOf]
  );

  function jumpTo(companyId: string, path: string) {
    setCompanyId(companyId);
    navigate(path);
  }

  const rows = (data?.companies ?? []).filter((c) => {
    if (search.trim()) {
      const q = search.trim().toLowerCase();
      if (!c.name.toLowerCase().includes(q) && !c.ice.toLowerCase().includes(q)) return false;
    }
    if (onlyAttention && !c.needs_attention) return false;
    if (tvaFilter === "OVERDUE" && c.tva.urgency !== "OVERDUE") return false;
    if (tvaFilter === "SOON" && c.tva.urgency !== "SOON" && c.tva.urgency !== "OVERDUE") return false;
    if (tvaFilter === "PENDING" && c.tva.status === "FILED") return false;
    return true;
  });

  return (
    <div data-testid="cabinet-dashboard">
      <div className="dash-head">
        <div>
          <h1>{t("Tableau de bord cabinet")}</h1>
          <p className="muted">
            {t("Date de référence")} : <strong>{data ? fmtDate(data.as_of) : "…"}</strong>
          </p>
        </div>
        <div className="toolbar">
          <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            {t("Date de référence")}
            <input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} data-testid="cab-as-of" />
          </label>
          <button type="button" onClick={reload}>{t("Actualiser")}</button>
        </div>
      </div>

      {error && <div className="error" role="alert">{error}</div>}
      {loading && !data && <p className="muted">{t("Chargement…")}</p>}

      {data && (
        <>
          <div className="kpis" data-testid="cab-kpis" style={{ marginBottom: 16 }}>
            <div className="kpi">
              <span className="kpi-label">{t("Dossiers suivis")}</span>
              <b className="kpi-value">{data.summary.companies_count}</b>
            </div>
            <div className="kpi">
              <span className="kpi-label">{t("Pièces INEO en attente")}</span>
              <b className={"kpi-value" + (data.summary.total_pending_docs > 0 ? " bad" : "")} data-testid="kpi-pending-docs">
                {data.summary.total_pending_docs}
              </b>
            </div>
            <div className="kpi">
              <span className="kpi-label">{t("Écritures en brouillon")}</span>
              <b className={"kpi-value" + (data.summary.total_drafts > 0 ? " bad" : "")} data-testid="kpi-drafts">
                {data.summary.total_drafts}
              </b>
            </div>
            <div className="kpi">
              <span className="kpi-label">{t("Échéances TVA à traiter")}</span>
              <b className={"kpi-value" + (data.summary.tva_overdue > 0 ? " bad" : "")} data-testid="kpi-tva-pending">
                {data.summary.tva_pending}
              </b>
              <span className="kpi-sub">
                {data.summary.tva_overdue} en retard · {data.summary.tva_due_soon} sous 7 j
              </span>
            </div>
            <div className="kpi">
              <span className="kpi-label">{t("Paies du mois en cours")}</span>
              <b className="kpi-value" data-testid="kpi-payroll-pending">{data.summary.payroll_pending}</b>
            </div>
          </div>

          <div className="toolbar" style={{ marginBottom: 12 }}>
            <input
              placeholder="Filtrer par société ou ICE…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              data-testid="cab-search"
              style={{ minWidth: 240 }}
            />
            <select value={tvaFilter} onChange={(e) => setTvaFilter(e.target.value as typeof tvaFilter)} data-testid="cab-tva-filter">
              <option value="ALL">TVA : toutes</option>
              <option value="OVERDUE">TVA en retard</option>
              <option value="SOON">TVA en retard ou sous 7 j</option>
              <option value="PENDING">TVA non déposées</option>
            </select>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
              <input
                type="checkbox"
                checked={onlyAttention}
                onChange={(e) => setOnlyAttention(e.target.checked)}
                data-testid="cab-only-attention"
              />
              Dossiers à traiter uniquement
            </label>
          </div>

          <table className="table" data-testid="cab-table">
            <thead>
              <tr>
                <th>{t("Société")}</th>
                <th>{t("Pièces INEO")}</th>
                <th>{t("Brouillons")}</th>
                <th>{t("Échéance TVA")}</th>
                <th>{t("Paie du mois")}</th>
                <th>{t("Accès rapide")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 ? (
                <tr><td colSpan={6} className="muted">Aucun dossier ne correspond aux filtres.</td></tr>
              ) : rows.map((c) => (
                <tr key={c.id} data-testid={`cab-row-${c.ice}`}>
                  <td>
                    <button type="button" className="link" onClick={() => jumpTo(c.id, "/")} style={{ fontWeight: 600 }}>
                      {c.name}
                    </button>
                    <div className="muted" style={{ fontSize: 12 }}>
                      ICE {c.ice}{c.cabinet_name ? ` · ${c.cabinet_name}` : ""}
                      {c.tva_only && " · TVA seule"}
                    </div>
                  </td>
                  <td>
                    <button type="button" className="link" onClick={() => jumpTo(c.id, "/ineo/boite")} data-testid={`cab-docs-${c.ice}`}>
                      {c.pending_docs.total > 0 ? (
                        <span className="badge danger">{c.pending_docs.total} en attente</span>
                      ) : (
                        <span className="badge ok">0</span>
                      )}
                    </button>
                    {c.pending_docs.total > 0 && (
                      <div className="muted" style={{ fontSize: 12 }}>
                        {c.pending_docs.received} reçue(s), {c.pending_docs.in_treatment} en cours
                      </div>
                    )}
                  </td>
                  <td>
                    <button type="button" className="link" onClick={() => jumpTo(c.id, "/compta/ecritures")} data-testid={`cab-drafts-${c.ice}`}>
                      {c.drafts > 0 ? <span className="badge">{c.drafts} brouillon(s)</span> : <span className="muted">0</span>}
                    </button>
                  </td>
                  <td>
                    <button type="button" className="link" onClick={() => jumpTo(c.id, "/tva/declarations")} data-testid={`cab-tva-${c.ice}`}>
                      <strong>{c.tva.period_label}</strong>{" "}
                      <span className={
                        "badge " + (c.tva.urgency === "OVERDUE" ? "danger" : c.tva.urgency === "OK" ? "ok" : "")
                      }>
                        {TVA_STATUS_LABELS[c.tva.status] ?? c.tva.status}
                      </span>
                    </button>
                    <div className="muted" style={{ fontSize: 12 }}>
                      Échéance {fmtDate(c.tva.due_date)} (
                      {c.tva.urgency === "OK"
                        ? "déposée"
                        : c.tva.days_remaining < 0
                          ? `${Math.abs(c.tva.days_remaining)} j de retard`
                          : `J-${c.tva.days_remaining}`}
                      )
                    </div>
                  </td>
                  <td data-testid={`cab-payroll-${c.ice}`}>
                    {c.payroll.restricted ? (
                      <span className="muted">Restreint</span>
                    ) : (
                      <>
                        <button type="button" className="link" onClick={() => jumpTo(c.id, "/paie/calcul")}>
                          <span className={"badge " + (c.payroll.status === "POSTED" ? "ok" : "")}>
                            {PAYROLL_STATUS_LABELS[c.payroll.status] ?? c.payroll.status}
                          </span>
                        </button>
                        <div className="muted" style={{ fontSize: 12 }}>
                          {c.payroll.active_employees} salarié(s){c.payroll.period_label ? ` · ${c.payroll.period_label}` : ""}
                        </div>
                      </>
                    )}
                  </td>
                  <td>
                    <div className="toolbar">
                      <button type="button" onClick={() => jumpTo(c.id, "/")} data-testid={`cab-open-${c.ice}`}>Ouvrir</button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </div>
  );
}
